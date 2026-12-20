package net.goodsleep.recorder;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.Locale;
import javax.net.ssl.SSLSocketFactory;

/**
 * Tiny WebDAV client over a raw socket.
 *
 * Android's HttpURLConnection rejects MKCOL/PROPFIND, so the request line is
 * written by hand. Every request uses "Connection: close" and reads to EOF,
 * which keeps response parsing trivial.
 */
final class WebDavClient {
    private final String scheme;
    private final String host;
    private final int port;
    private final String basePath;
    private final String auth;

    WebDavClient(String url, String user, String pass) {
        try {
            URL u = new URL(url.trim());
            scheme = u.getProtocol();
            host = u.getHost();
            port = u.getPort() > 0 ? u.getPort() : ("https".equals(scheme) ? 443 : 80);
            String p = u.getPath();
            if (p == null || p.isEmpty()) {
                p = "/";
            }
            while (p.endsWith("/")) {
                p = p.substring(0, p.length() - 1);
            }
            basePath = p;
        } catch (Exception e) {
            throw new IllegalArgumentException("bad URL: " + url);
        }
        String token = user + ":" + pass;
        auth = "Basic " + Base64.getEncoder()
                .encodeToString(token.getBytes(StandardCharsets.UTF_8));
    }

    interface Progress {
        void onBytes(long sent, long total);
    }

    static final class Response {
        final int code;
        final String body;

        Response(int code, String body) {
            this.code = code;
            this.body = body;
        }
    }

    /** Depth-0 PROPFIND: 207 means the path exists and speaks WebDAV. */
    Response propfind() throws IOException {
        return request("PROPFIND", "", "Depth: 0\r\nContent-Length: 0\r\n", null, null, null);
    }

    Response mkcol(String path) throws IOException {
        return request("MKCOL", path, "Content-Length: 0\r\n", null, null, null);
    }

    Response put(File file, String path, Progress progress) throws IOException {
        String head = String.format(Locale.US,
                "Content-Type: %s\r\nContent-Length: %d\r\n",
                contentType(path), file.length());
        return request("PUT", path, head, file, progress, null);
    }

    Response putBytes(byte[] data, String path) throws IOException {
        String head = String.format(Locale.US,
                "Content-Type: %s\r\nContent-Length: %d\r\n",
                contentType(path), data.length);
        return request("PUT", path, head, null, null, data);
    }

    /** Remote size via Depth-0 PROPFIND; -1 when unknown. */
    long remoteSize(String path) throws IOException {
        Response r = request("PROPFIND", path, "Depth: 0\r\nContent-Length: 0\r\n",
                null, null, null);
        if (r.code < 200 || r.code >= 300) {
            return -1;
        }
        int at = Math.max(r.body.indexOf("getcontentlength>"), r.body.indexOf("getcontentlength="));
        if (at < 0) {
            return -1;
        }
        int i = at;
        while (i < r.body.length() && !Character.isDigit(r.body.charAt(i))) {
            i++;
        }
        int start = i;
        while (i < r.body.length() && Character.isDigit(r.body.charAt(i))) {
            i++;
        }
        if (i == start) {
            return -1;
        }
        try {
            return Long.parseLong(r.body.substring(start, i));
        } catch (NumberFormatException e) {
            return -1;
        }
    }

    /** Create every collection in /a/b/c. Existing dirs answer 405/301. */
    void ensureParents(String path) throws IOException {
        int slash = path.lastIndexOf('/');
        if (slash <= 0) {
            return;
        }
        StringBuilder acc = new StringBuilder();
        for (String part : path.substring(0, slash).split("/")) {
            if (part.isEmpty()) {
                continue;
            }
            acc.append('/').append(part);
            Response r = mkcol(acc.toString());
            if (r.code != 201 && r.code != 405 && r.code != 301) {
                throw new IOException("MKCOL " + acc + " -> " + r.code);
            }
        }
    }

    private Response request(String method, String path, String extraHeaders,
                             File bodyFile, Progress progress, byte[] bodyBytes)
            throws IOException {
        String target = basePath + path;
        if (target.isEmpty()) {
            target = "/";
        }

        Socket socket;
        if ("https".equals(scheme)) {
            socket = SSLSocketFactory.getDefault().createSocket();
        } else {
            socket = new Socket();
        }
        try {
            socket.connect(new InetSocketAddress(host, port), 15000);
            socket.setSoTimeout(120000);
            OutputStream out = socket.getOutputStream();
            InputStream in = new BufferedInputStream(socket.getInputStream());

            StringBuilder head = new StringBuilder();
            head.append(method).append(' ').append(target).append(" HTTP/1.1\r\n");
            head.append("Host: ").append(host);
            if ((scheme.equals("http") && port != 80)
                    || (scheme.equals("https") && port != 443)) {
                head.append(':').append(port);
            }
            head.append("\r\n");
            head.append("Authorization: ").append(auth).append("\r\n");
            head.append("User-Agent: GoodSleepRecorder/0.1\r\n");
            head.append("Connection: close\r\n");
            head.append(extraHeaders);
            head.append("\r\n");
            out.write(head.toString().getBytes(StandardCharsets.ISO_8859_1));
            out.flush();

            if (bodyFile != null) {
                byte[] buf = new byte[64 * 1024];
                long sent = 0;
                long total = bodyFile.length();
                try (FileInputStream fin = new FileInputStream(bodyFile)) {
                    int n;
                    while ((n = fin.read(buf)) > 0) {
                        out.write(buf, 0, n);
                        sent += n;
                        if (progress != null) {
                            progress.onBytes(sent, total);
                        }
                    }
                }
                out.flush();
            } else if (bodyBytes != null) {
                out.write(bodyBytes);
                out.flush();
            }

            return readResponse(in);
        } finally {
            try {
                socket.close();
            } catch (IOException ignored) {
            }
        }
    }

    private static Response readResponse(InputStream in) throws IOException {
        String status = readLine(in);
        if (status == null || status.isEmpty()) {
            throw new IOException("empty response");
        }
        int code = 0;
        String[] parts = status.split(" ");
        if (parts.length >= 2) {
            try {
                code = Integer.parseInt(parts[1]);
            } catch (NumberFormatException ignored) {
            }
        }
        String line;
        long length = -1;
        boolean chunked = false;
        while ((line = readLine(in)) != null && !line.isEmpty()) {
            int colon = line.indexOf(':');
            if (colon <= 0) {
                continue;
            }
            String name = line.substring(0, colon).trim().toLowerCase(Locale.US);
            String value = line.substring(colon + 1).trim();
            if ("content-length".equals(name)) {
                try {
                    length = Long.parseLong(value);
                } catch (NumberFormatException ignored) {
                }
            } else if ("transfer-encoding".equals(name)
                    && value.toLowerCase(Locale.US).contains("chunked")) {
                chunked = true;
            }
        }
        ByteArrayOutputStream body = new ByteArrayOutputStream();
        if (chunked) {
            readChunked(in, body);
        } else if (length >= 0) {
            copy(in, body, length);
        } else if (code != 204 && code != 304) {
            copyAll(in, body);
        }
        return new Response(code, body.toString("UTF-8"));
    }

    private static void readChunked(InputStream in, ByteArrayOutputStream out) throws IOException {
        while (true) {
            String sizeLine = readLine(in);
            if (sizeLine == null || sizeLine.isEmpty()) {
                return;
            }
            int semi = sizeLine.indexOf(';');
            if (semi >= 0) {
                sizeLine = sizeLine.substring(0, semi);
            }
            long size;
            try {
                size = Long.parseLong(sizeLine.trim(), 16);
            } catch (NumberFormatException e) {
                return;
            }
            if (size == 0) {
                readLine(in);
                return;
            }
            copy(in, out, size);
            readLine(in);
        }
    }

    private static void copy(InputStream in, ByteArrayOutputStream out, long count)
            throws IOException {
        byte[] buf = new byte[8192];
        long left = count;
        while (left > 0) {
            int n = in.read(buf, 0, (int) Math.min(buf.length, left));
            if (n < 0) {
                return;
            }
            out.write(buf, 0, n);
            left -= n;
        }
    }

    private static void copyAll(InputStream in, ByteArrayOutputStream out) throws IOException {
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) > 0) {
            out.write(buf, 0, n);
        }
    }

    private static String readLine(InputStream in) throws IOException {
        ByteArrayOutputStream line = new ByteArrayOutputStream();
        int c;
        while ((c = in.read()) >= 0) {
            if (c == '\n') {
                break;
            }
            if (c != '\r') {
                line.write(c);
            }
        }
        if (c < 0 && line.size() == 0) {
            return null;
        }
        return line.toString("UTF-8");
    }

    private static String contentType(String path) {
        if (path.endsWith(".wav")) return "audio/wav";
        if (path.endsWith(".json") || path.endsWith(".jsonl")) return "application/json";
        if (path.endsWith(".csv")) return "text/csv";
        return "application/octet-stream";
    }
}
