package net.goodsleep.recorder;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * Tiny blocking HTTP client for the NAS App API (watch.py on :8099).
 *
 * The phone is on the same LAN as the NAS, so plain HTTP is enough. Calls are
 * made from the WebView's JavaBridge thread (or a worker thread in settings),
 * never from the UI thread.
 */
final class NasClient {
    private static final int CONNECT_MS = 4000;
    private static final int READ_MS = 25000;

    private NasClient() {
    }

    static final class Res {
        final int code;
        final String body;

        Res(int code, String body) {
            this.code = code;
            this.body = body;
        }
    }

    static Res request(String base, String method, String path, String jsonBody) throws IOException {
        String p = path == null ? "/" : path;
        String url = base + (p.startsWith("/") ? p : "/" + p);
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        try {
            c.setRequestMethod(method);
            c.setConnectTimeout(CONNECT_MS);
            c.setReadTimeout(READ_MS);
            c.setUseCaches(false);
            c.setInstanceFollowRedirects(false);
            c.setRequestProperty("Accept", "application/json");
            if (jsonBody != null) {
                byte[] out = jsonBody.getBytes(StandardCharsets.UTF_8);
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                c.setFixedLengthStreamingMode(out.length);
                try (OutputStream os = c.getOutputStream()) {
                    os.write(out);
                }
            }
            int code = c.getResponseCode();
            InputStream in = code >= 400 ? c.getErrorStream() : c.getInputStream();
            String text = in == null ? "" : readAll(in);
            return new Res(code, text);
        } finally {
            c.disconnect();
        }
    }

    private static String readAll(InputStream in) throws IOException {
        try (InputStream src = in) {
            ByteArrayOutputStream buf = new ByteArrayOutputStream();
            byte[] chunk = new byte[16384];
            int n;
            while ((n = src.read(chunk)) > 0) buf.write(chunk, 0, n);
            return new String(buf.toByteArray(), StandardCharsets.UTF_8);
        }
    }
}
