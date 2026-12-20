package net.goodsleep.recorder;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.Uri;
import android.text.TextUtils;

/** User settings: WebDAV target, upload policy and the NAS App API. */
final class Prefs {
    private static final String FILE = "settings";
    /** watch.py's --serve port on the NAS (see analyze/compose.yaml). */
    static final int NAS_PORT = 8099;

    final String url;
    final String user;
    final String pass;
    final boolean upload;
    final boolean deleteAfterUpload;
    final int segmentSeconds;
    /** Optional explicit NAS App URL; empty = derive from the WebDAV host. */
    final String nasUrl;
    /** Read analyzed nights from the NAS inside the App. */
    final boolean readNas;

    private Prefs(SharedPreferences p) {
        url = p.getString("url", "");
        user = p.getString("user", "");
        pass = p.getString("pass", "");
        upload = p.getBoolean("upload", false);
        deleteAfterUpload = p.getBoolean("delete_after_upload", true);
        segmentSeconds = p.getInt("segment_seconds", 5);
        nasUrl = p.getString("nas_url", "");
        readNas = p.getBoolean("read_nas", true);
    }

    static Prefs load(Context ctx) {
        return new Prefs(ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE));
    }

    static void save(Context ctx, String url, String user, String pass,
                     boolean upload, boolean deleteAfterUpload,
                     String nasUrl, boolean readNas) {
        ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit()
                .putString("url", url.trim())
                .putString("user", user.trim())
                .putString("pass", pass)
                .putBoolean("upload", upload)
                .putBoolean("delete_after_upload", deleteAfterUpload)
                .putString("nas_url", nasUrl == null ? "" : nasUrl.trim())
                .putBoolean("read_nas", readNas)
                .apply();
    }

    boolean configured() {
        return upload && !TextUtils.isEmpty(url);
    }

    /**
     * Base URL of the NAS App API (watch.py on :8099), e.g. http://192.168.10.4:8099.
     * Empty when reading the NAS is switched off or no host is known.
     */
    String effectiveNasBase() {
        if (!readNas) return "";
        String explicit = normalizeBase(nasUrl);
        if (!TextUtils.isEmpty(explicit)) return explicit;
        String host = hostOf(url);
        return TextUtils.isEmpty(host) ? "" : "http://" + host + ":" + NAS_PORT;
    }

    static String normalizeBase(String raw) {
        String s = raw == null ? "" : raw.trim();
        if (s.isEmpty()) return "";
        if (!s.matches("(?i)^https?://.*")) s = "http://" + s;
        while (s.endsWith("/")) s = s.substring(0, s.length() - 1);
        Uri u = Uri.parse(s);
        return TextUtils.isEmpty(u.getHost()) ? "" : s;
    }

    /** Host of the WebDAV URL (IPv6 literals keep their brackets). */
    static String hostOf(String webdavUrl) {
        String s = webdavUrl == null ? "" : webdavUrl.trim();
        if (s.isEmpty()) return "";
        if (!s.matches("(?i)^https?://.*")) s = "http://" + s;
        Uri u = Uri.parse(s);
        String host = u.getHost();
        if (TextUtils.isEmpty(host)) return "";
        return host.indexOf(':') >= 0 && !host.startsWith("[") ? "[" + host + "]" : host;
    }
}
