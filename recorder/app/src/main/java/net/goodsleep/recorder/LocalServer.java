package net.goodsleep.recorder;

import android.content.res.AssetManager;

import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Read-only HTTP server for the on-device report, bound to 127.0.0.1.
 *
 * The report links clips as relative files and the player needs byte ranges to
 * seek; WebView cannot play file:// audio reliably, so we serve the session
 * directory over loopback with Range support (mirroring the NAS server).
 */
public final class LocalServer {
    /** App-level JSON API, implemented on the Android side (Chaquopy app_local.py). */
    public interface ApiHandler {
        String handle(String method, String target, String ctype, String body);
    }

    private final File root;
    private final AssetManager assets;
    private final ApiHandler api;
    private ServerSocket socket;
    // WebView and the audio player keep idle connections open; a fixed pool
    // would starve behind them, so grow on demand and time idle sockets out.
    private final ExecutorService pool = Executors.newCachedThreadPool();
    private volatile boolean running;

    /** Legacy mode: serves one session directory (ReportActivity). */
    public LocalServer(File root) {
        this(root, null, null);
    }

    /** App mode: root = nights directory, static /app assets + /api handler. */
    public LocalServer(File root, AssetManager assets, ApiHandler api) {
        this.root = root.getAbsoluteFile();
        this.assets = assets;
        this.api = api;
    }

    public int start() throws IOException {
        socket = new ServerSocket(0, 32, InetAddress.getByName("127.0.0.1"));
        running = true;
        Thread t = new Thread(this::acceptLoop, "report-http");
        t.setDaemon(true);
        t.start();
        return socket.getLocalPort();
    }

    public void stop() {
        running = false;
        try {
            if (socket != null) socket.close();
        } catch (IOException ignored) {
        }
        pool.shutdownNow();
    }

    private void acceptLoop() {
        while (running) {
            try {
                Socket client = socket.accept();
                pool.submit(() -> handle(client));
            } catch (IOException e) {
                if (running) continue;
                break;
            }
        }
    }

    private void handle(Socket client) {
        try (Socket c = client) {
            c.setSoTimeout(5000);
            InputStream in = new BufferedInputStream(c.getInputStream());
            OutputStream out = new BufferedOutputStream(c.getOutputStream());
            String requestLine = readLine(in);
            if (requestLine == null) return;
            String[] parts = requestLine.split(" ");
            if (parts.length < 2) return;
            String method = parts[0];
            String path = parts[1];
            long rangeStart = -1, rangeEnd = -1;
            long contentLength = 0;
            String contentType = "";
            String header;
            while ((header = readLine(in)) != null && !header.isEmpty()) {
                String lower = header.toLowerCase(Locale.US);
                if (lower.startsWith("range:")) {
                    String v = header.substring(6).trim();
                    int eq = v.indexOf('=');
                    int dash = v.indexOf('-');
                    if (eq >= 0 && dash > eq) {
                        try {
                            rangeStart = Long.parseLong(v.substring(eq + 1, dash).trim());
                            String tail = v.substring(dash + 1).trim();
                            if (!tail.isEmpty()) rangeEnd = Long.parseLong(tail);
                        } catch (NumberFormatException ignored) {
                        }
                    }
                } else if (lower.startsWith("content-length:")) {
                    try {
                        contentLength = Long.parseLong(header.substring(15).trim());
                    } catch (NumberFormatException ignored) {
                    }
                } else if (lower.startsWith("content-type:")) {
                    contentType = header.substring(13).trim();
                }
            }

            int q = path.indexOf('?');
            String pathOnly = q >= 0 ? path.substring(0, q) : path;

            // ---- App mode: static UI, JSON API, per-session gain streams ----
            if (pathOnly.equals("/app") || pathOnly.startsWith("/app/")) {
                serveAsset(out, pathOnly, method);
                out.flush();
                return;
            }
            if (pathOnly.startsWith("/api/")) {
                serveApi(out, method, path, contentType, in, contentLength);
                out.flush();
                return;
            }
            int li = pathOnly.indexOf("/listen/");
            if (li >= 0) {
                // Whole-night playback goes through a gain stage (same URL shape
                // as the NAS server) instead of exposing the raw part.
                File base = root;
                String name = pathOnly.substring("/listen/".length());
                if (li > 0) {
                    // /session-xxx/listen/part-000.wav (links inside report/listen.html)
                    base = new File(root, pathOnly.substring(1, li));
                    if (!insideRoot(base)) {
                        writeStatus(out, "404 Not Found", "text/plain", "not found".getBytes(StandardCharsets.UTF_8));
                        return;
                    }
                    name = pathOnly.substring(li + "/listen/".length());
                }
                serveGain(out, base, name,
                        q >= 0 ? path.substring(q + 1) : "", method,
                        rangeStart, rangeEnd);
                out.flush();
                return;
            }
            File file = resolve(path);
            if (file == null || !file.isFile()) {
                writeStatus(out, "404 Not Found", "text/plain", "not found".getBytes(StandardCharsets.UTF_8));
                return;
            }
            long total = file.length();
            String type = contentType(file.getName());

            if (rangeStart >= 0) {
                long start = rangeStart;
                long end = (rangeEnd >= 0) ? Math.min(rangeEnd, total - 1) : total - 1;
                if (start > end || start >= total) {
                    writeStatus(out, "416 Range Not Satisfiable", "text/plain", new byte[0]);
                    return;
                }
                long len = end - start + 1;
                StringBuilder h = new StringBuilder();
                h.append("HTTP/1.1 206 Partial Content\r\n");
                h.append("Content-Type: ").append(type).append("\r\n");
                h.append("Accept-Ranges: bytes\r\n");
                h.append("Content-Range: bytes ").append(start).append('-').append(end)
                        .append('/').append(total).append("\r\n");
                h.append("Content-Length: ").append(len).append("\r\n");
                h.append("Connection: close\r\n\r\n");
                out.write(h.toString().getBytes(StandardCharsets.US_ASCII));
                if (!"HEAD".equals(method)) {
                    copyRange(file, start, len, out);
                }
            } else {
                StringBuilder h = new StringBuilder();
                h.append("HTTP/1.1 200 OK\r\n");
                h.append("Content-Type: ").append(type).append("\r\n");
                h.append("Accept-Ranges: bytes\r\n");
                h.append("Content-Length: ").append(total).append("\r\n");
                h.append("Connection: close\r\n\r\n");
                out.write(h.toString().getBytes(StandardCharsets.US_ASCII));
                if (!"HEAD".equals(method)) {
                    copyRange(file, 0, total, out);
                }
            }
            out.flush();
        } catch (IOException ignored) {
        }
    }

    private boolean insideRoot(File f) {
        try {
            return f.getCanonicalPath().startsWith(root.getCanonicalPath());
        } catch (IOException e) {
            return false;
        }
    }

    /** Serve /app/* straight from the APK assets (index.html, app.js, mobile.css, ...). */
    private void serveAsset(OutputStream out, String pathOnly, String method) throws IOException {
        String rel = (pathOnly.equals("/app") || pathOnly.equals("/app/"))
                ? "index.html" : pathOnly.substring("/app/".length());
        if (assets == null || rel.isEmpty() || rel.contains("..") || rel.startsWith("/")) {
            writeStatus(out, "404 Not Found", "text/plain; charset=utf-8", "not found".getBytes(StandardCharsets.UTF_8));
            return;
        }
        byte[] data;
        try (InputStream is = assets.open(rel)) {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[16 * 1024];
            int n;
            while ((n = is.read(buf)) > 0) bos.write(buf, 0, n);
            data = bos.toByteArray();
        } catch (IOException e) {
            writeStatus(out, "404 Not Found", "text/plain; charset=utf-8", "not found".getBytes(StandardCharsets.UTF_8));
            return;
        }
        StringBuilder h = new StringBuilder();
        h.append("HTTP/1.1 200 OK\r\n");
        h.append("Content-Type: ").append(contentType(rel)).append("\r\n");
        h.append("Cache-Control: no-store\r\n");
        h.append("Content-Length: ").append(data.length).append("\r\n");
        h.append("Connection: close\r\n\r\n");
        out.write(h.toString().getBytes(StandardCharsets.US_ASCII));
        if (!"HEAD".equals(method)) out.write(data);
    }

    /** Forward /api/* to the Chaquopy API (app_local.py) and return its JSON body. */
    private void serveApi(OutputStream out, String method, String target, String contentType,
                          InputStream in, long contentLength) throws IOException {
        if (contentLength > 16384) {
            writeJson(out, 413, "{\"ok\":false,\"error\":\"body too large\"}");
            return;
        }
        String body = "";
        if (contentLength > 0) {
            byte[] buf = new byte[(int) contentLength];
            int off = 0;
            while (off < buf.length) {
                int n = in.read(buf, off, buf.length - off);
                if (n < 0) break;
                off += n;
            }
            body = new String(buf, 0, off, StandardCharsets.UTF_8);
        }
        String res = "";
        try {
            res = api != null ? api.handle(method, target, contentType, body) : "";
        } catch (Throwable ignored) {
        }
        int status = 500;
        String json = "{\"ok\":false,\"error\":\"api unavailable\"}";
        try {
            JSONObject o = new JSONObject(res);
            status = o.optInt("status", 200);
            JSONObject b = o.optJSONObject("body");
            if (b != null) json = b.toString();
        } catch (Exception ignored) {
        }
        writeJson(out, status, json);
    }

    private static void writeJson(OutputStream out, int status, String json) throws IOException {
        byte[] data = json.getBytes(StandardCharsets.UTF_8);
        String reason = status == 200 ? "OK" : status == 400 ? "Bad Request"
                : status == 404 ? "Not Found" : status == 405 ? "Method Not Allowed"
                : status == 413 ? "Payload Too Large"
                : status == 415 ? "Unsupported Media Type" : "Error";
        String h = "HTTP/1.1 " + status + " " + reason + "\r\n"
                + "Content-Type: application/json; charset=utf-8\r\n"
                + "Cache-Control: no-store\r\n"
                + "Content-Length: " + data.length + "\r\n"
                + "Connection: close\r\n\r\n";
        out.write(h.getBytes(StandardCharsets.US_ASCII));
        out.write(data);
    }

    /**
     * Raw 16 kHz PCM16 part with the requested gain applied on the fly.
     *
     * Mirrors analyze/sleepaudio/watch.py: default 24 dB, clamp 0-30 dB, and
     * widen ranges to sample boundaries so a seek never splits a sample.
     */
    private void serveGain(OutputStream out, File base, String name, String query, String method,
                           long rangeStart, long rangeEnd) throws IOException {
        File part;
        try {
            part = new File(base, URLDecoder.decode(name, "UTF-8"));
        } catch (Exception e) {
            part = new File(base, name);
        }
        try {
            if (!part.getCanonicalPath().startsWith(base.getCanonicalPath()) || !part.isFile()) {
                writeStatus(out, "404 Not Found", "text/plain",
                        "not found".getBytes(StandardCharsets.UTF_8));
                return;
            }
        } catch (IOException e) {
            writeStatus(out, "404 Not Found", "text/plain",
                    "not found".getBytes(StandardCharsets.UTF_8));
            return;
        }

        float gain = 24f;
        int gi = query.indexOf("gain=");
        if (gi >= 0) {
            String v = query.substring(gi + 5);
            int amp = v.indexOf('&');
            if (amp >= 0) v = v.substring(0, amp);
            try {
                gain = Float.parseFloat(v.trim());
            } catch (NumberFormatException ignored) {
            }
        }
        if (!Float.isFinite(gain)) gain = 24f;
        gain = Math.max(0f, Math.min(30f, gain));

        long total = part.length();
        if (total <= 0) {
            writeStatus(out, "416 Range Not Satisfiable", "text/plain", new byte[0]);
            return;
        }
        long[] chunk = pcm16Mono(part) ? dataChunk(part, total) : null;
        double factor = chunk != null && gain > 0.01f ? Math.pow(10.0, gain / 20.0) : 0;

        long start = 0;
        long end = total - 1;
        int status = 200;
        if (rangeStart >= 0) {
            start = rangeStart;
            end = rangeEnd >= 0 ? Math.min(rangeEnd, total - 1) : total - 1;
            if (start > end || start >= total) {
                writeStatus(out, "416 Range Not Satisfiable", "text/plain", new byte[0]);
                return;
            }
            status = 206;
        }
        if (chunk != null) {
            long dataOff = chunk[0];
            if (start >= dataOff) start -= (start - dataOff) & 1;
            if (end >= dataOff && ((end - dataOff) & 1) == 0) end -= 1;
            if (end < start) end = start;
        }
        long len = end - start + 1;

        StringBuilder h = new StringBuilder();
        h.append(status == 206 ? "HTTP/1.1 206 Partial Content\r\n" : "HTTP/1.1 200 OK\r\n");
        h.append("Content-Type: audio/wav\r\n");
        h.append("Accept-Ranges: bytes\r\n");
        h.append("Cache-Control: no-store\r\n");
        h.append("Content-Length: ").append(len).append("\r\n");
        if (status == 206) {
            h.append("Content-Range: bytes ").append(start).append('-').append(end)
                    .append('/').append(total).append("\r\n");
        }
        h.append("Connection: close\r\n\r\n");
        out.write(h.toString().getBytes(StandardCharsets.US_ASCII));
        if ("HEAD".equals(method)) return;

        try (java.io.RandomAccessFile raf = new java.io.RandomAccessFile(part, "r")) {
            raf.seek(start);
            byte[] buf = new byte[64 * 1024];
            long pos = start;
            long remaining = len;
            while (remaining > 0) {
                int n = raf.read(buf, 0, (int) Math.min(buf.length, remaining));
                if (n < 0) break;
                if (factor > 0) amplify(buf, n, pos, chunk[0], chunk[1], factor);
                out.write(buf, 0, n);
                pos += n;
                remaining -= n;
            }
        }
    }

    /** Multiply the PCM16 samples inside [dataOff, dataOff+dataLen) by factor, in place. */
    private static void amplify(byte[] buf, int n, long pos, long dataOff, long dataLen,
                                double factor) {
        long i0 = Math.max(0, dataOff - pos);
        long i1 = Math.min(n, dataOff + dataLen - pos);
        if (i1 - i0 < 2) return;
        int from = (int) i0;
        int to = from + (((int) (i1 - i0)) & ~1);
        for (int i = from; i < to; i += 2) {
            int v = (int) ((short) ((buf[i] & 0xff) | (buf[i + 1] << 8)) * factor);
            if (v > 32767) v = 32767;
            else if (v < -32768) v = -32768;
            buf[i] = (byte) v;
            buf[i + 1] = (byte) (v >> 8);
        }
    }

    private static boolean pcm16Mono(File f) {
        try (java.io.RandomAccessFile raf = new java.io.RandomAccessFile(f, "r")) {
            long total = raf.length();
            if (total < 44) return false;
            byte[] head = new byte[12];
            raf.readFully(head);
            if (!(head[0] == 'R' && head[1] == 'I' && head[2] == 'F' && head[3] == 'F'
                    && head[8] == 'W' && head[9] == 'A' && head[10] == 'V' && head[11] == 'E')) {
                return false;
            }
            long pos = 12;
            while (pos + 8 <= total) {
                raf.seek(pos);
                byte[] id = new byte[4];
                raf.readFully(id);
                long size = readU32(raf);
                if (id[0] == 'f' && id[1] == 'm' && id[2] == 't' && id[3] == ' ') {
                    if (size < 16) return false;
                    byte[] fmt = new byte[16];
                    raf.readFully(fmt);
                    int format = (fmt[0] & 0xff) | ((fmt[1] & 0xff) << 8);
                    int channels = (fmt[2] & 0xff) | ((fmt[3] & 0xff) << 8);
                    int bits = (fmt[14] & 0xff) | ((fmt[15] & 0xff) << 8);
                    return format == 1 && channels == 1 && bits == 16;
                }
                pos += 8 + size + (size & 1);
            }
        } catch (IOException ignored) {
        }
        return false;
    }

    /** {offset, length} of the PCM payload, or null when the RIFF header is odd. */
    private static long[] dataChunk(File f, long total) {
        try (java.io.RandomAccessFile raf = new java.io.RandomAccessFile(f, "r")) {
            byte[] head = new byte[12];
            raf.readFully(head);
            if (!(head[0] == 'R' && head[1] == 'I' && head[2] == 'F' && head[3] == 'F'
                    && head[8] == 'W' && head[9] == 'A' && head[10] == 'V' && head[11] == 'E')) {
                return null;
            }
            long pos = 12;
            while (pos + 8 <= total) {
                raf.seek(pos);
                byte[] id = new byte[4];
                raf.readFully(id);
                long size = readU32(raf);
                if (id[0] == 'd' && id[1] == 'a' && id[2] == 't' && id[3] == 'a') {
                    long off = pos + 8;
                    return new long[]{off, Math.max(0, Math.min(size, total - off))};
                }
                pos += 8 + size + (size & 1);
            }
        } catch (IOException ignored) {
        }
        return null;
    }

    private static long readU32(java.io.RandomAccessFile raf) throws IOException {
        int b0 = raf.read(), b1 = raf.read(), b2 = raf.read(), b3 = raf.read();
        return (b0 & 0xffL) | ((b1 & 0xffL) << 8) | ((b2 & 0xffL) << 16) | ((b3 & 0xffL) << 24);
    }

    private File resolve(String rawPath) {
        String p = rawPath;
        int q = p.indexOf('?');
        if (q >= 0) p = p.substring(0, q);
        try {
            p = URLDecoder.decode(p, "UTF-8");
        } catch (Exception ignored) {
        }
        if (p.equals("/") || p.isEmpty()) p = "/report/report.html";
        File f = new File(root, p);
        try {
            String canonicalRoot = root.getCanonicalPath();
            String canonicalFile = f.getCanonicalPath();
            if (!canonicalFile.startsWith(canonicalRoot)) return null;
        } catch (IOException e) {
            return null;
        }
        return f;
    }

    private static void copyRange(File file, long start, long len, OutputStream out) throws IOException {
        try (FileInputStream fis = new FileInputStream(file)) {
            long skipped = 0;
            while (skipped < start) {
                long n = fis.skip(start - skipped);
                if (n <= 0) break;
                skipped += n;
            }
            byte[] buf = new byte[64 * 1024];
            long remaining = len;
            while (remaining > 0) {
                int r = fis.read(buf, 0, (int) Math.min(buf.length, remaining));
                if (r < 0) break;
                out.write(buf, 0, r);
                remaining -= r;
            }
        }
    }

    private static void writeStatus(OutputStream out, String status, String type, byte[] body)
            throws IOException {
        String h = "HTTP/1.1 " + status + "\r\nContent-Type: " + type
                + "\r\nContent-Length: " + body.length + "\r\nConnection: close\r\n\r\n";
        out.write(h.getBytes(StandardCharsets.US_ASCII));
        out.write(body);
        out.flush();
    }

    private static String contentType(String name) {
        String n = name.toLowerCase(Locale.US);
        if (n.endsWith(".html") || n.endsWith(".htm")) return "text/html; charset=utf-8";
        if (n.endsWith(".json")) return "application/json; charset=utf-8";
        if (n.endsWith(".md")) return "text/plain; charset=utf-8";
        if (n.endsWith(".csv")) return "text/csv; charset=utf-8";
        if (n.endsWith(".wav")) return "audio/wav";
        if (n.endsWith(".css")) return "text/css; charset=utf-8";
        if (n.endsWith(".js")) return "application/javascript; charset=utf-8";
        if (n.endsWith(".svg")) return "image/svg+xml";
        return "application/octet-stream";
    }

    private static String readLine(InputStream in) throws IOException {
        StringBuilder sb = new StringBuilder();
        int c;
        while ((c = in.read()) != -1) {
            if (c == '\n') break;
            if (c != '\r') sb.append((char) c);
            if (sb.length() > 8192) break;
        }
        if (c == -1 && sb.length() == 0) return null;
        return sb.toString();
    }
}
