package net.goodsleep.recorder;

import android.Manifest;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.webkit.JavascriptInterface;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.File;
import java.io.RandomAccessFile;
import java.util.Locale;

/**
 * JS bridge for the WebView App (window.GSApp).
 *
 * Recording and on-device analysis stay native: the bridge only exposes the
 * existing RecorderService / NightAnalyzer to the App UI and reports state.
 * Every method runs on the WebView's JavaBridge thread, so UI work is posted
 * back to the main looper.
 */
final class AppBridge {
    private static final int RATE = RecorderService.SAMPLE_RATE;

    private static final String STATE_PREFS = "app_state";

    private final MainActivity act;
    private final Handler main = new Handler(Looper.getMainLooper());

    private volatile String probeText = "";
    private volatile boolean wasRunning = false;
    private volatile String observedSession = "";
    private volatile int observedParts = 0;

    // Last stop snapshot, kept because RecorderService may delete the local
    // session right after a verified upload (deleteAfterUpload).
    private volatile long lastStopAt = 0;
    private volatile long lastStopSec = 0;
    private volatile int lastStopParts = 0;
    private volatile String lastStopSession = "";
    private volatile String lastStopUpload = "";
    private volatile boolean lastStopKept = true;

    // Analysis state polled by the UI.
    private volatile boolean analyzing = false;
    private volatile long analyzingSince = 0;
    private volatile String analyzeError = "";
    private volatile String analyzeResult = "";
    private volatile long analyzeElapsedMs = 0;

    AppBridge(MainActivity act) {
        this.act = act;
    }

    private static String ok(String extra) {
        return "{\"ok\":true" + (extra == null ? "" : "," + extra) + "}";
    }

    private static String err(String msg, boolean needPermission) {
        try {
            JSONObject o = new JSONObject();
            o.put("ok", false);
            if (msg != null && !msg.isEmpty()) o.put("error", msg);
            if (needPermission) o.put("needPermission", true);
            return o.toString();
        } catch (Exception e) {
            return "{\"ok\":false}";
        }
    }

    // ---- recording -------------------------------------------------------

    @JavascriptInterface
    public String start() {
        if (RecorderService.running) return err("已经在录音", false);
        if (act.checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            main.post(act::requestRecorderPermissions);
            return err("", true);
        }
        main.post(this::beginRecording);
        return ok(null);
    }

    /** Called on the main thread once mic permission is in place. */
    void beginRecording() {
        if (RecorderService.running) return;
        if (act.checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) return;
        probeText = "";
        lastStopAt = 0;
        lastStopSec = 0;
        lastStopParts = 0;
        lastStopSession = "";
        lastStopUpload = "";
        analyzeError = "";
        analyzeResult = "";
        analyzeElapsedMs = 0;
        probeMic();
        Intent i = new Intent(act, RecorderService.class);
        i.setAction(RecorderService.ACTION_START);
        act.startForegroundService(i);
    }

    @JavascriptInterface
    public String stop() {
        Intent i = new Intent(act, RecorderService.class);
        i.setAction(RecorderService.ACTION_STOP);
        act.startService(i);
        return ok(null);
    }

    /** Sample the mic for 2.5 s so a blocked port shows up before sleeping. */
    private void probeMic() {
        new Thread(() -> {
            String msg;
            try {
                int minBuf = AudioRecord.getMinBufferSize(RATE,
                        AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
                int bufSize = Math.max(minBuf * 2, RATE / 2);
                AudioRecord rec = RecorderService.openMic(bufSize);
                if (rec == null) {
                    msg = "麦克风打不开，检查权限或重启手机";
                } else {
                    short[] buf = new short[RATE / 4];
                    double sum = 0;
                    long frames = 0;
                    rec.startRecording();
                    long until = SystemClock.elapsedRealtime() + 2500;
                    while (SystemClock.elapsedRealtime() < until) {
                        int n = rec.read(buf, 0, buf.length);
                        if (n <= 0) break;
                        for (int i = 0; i < n; i++) sum += (double) buf[i] * buf[i];
                        frames += n;
                    }
                    rec.stop();
                    rec.release();
                    double db = frames > 0
                            ? 20 * Math.log10(Math.sqrt(sum / frames) / 32768.0 + 1e-12) : -120;
                    String tail = db < -78 ? "偏低：麦克风孔可能被挡或贴住床面"
                            : db > -40 ? "偏吵：风扇/电视/人在说话" : "正常";
                    msg = String.format(Locale.US, "环境电平 %.0f dBFS · %s", db, tail);
                }
            } catch (Throwable t) {
                msg = "测电平失败：" + t.getClass().getSimpleName();
            }
            probeText = msg;
        }, "mic-probe").start();
    }

    // ---- state -----------------------------------------------------------

    @JavascriptInterface
    public String state() {
        try {
            boolean running = RecorderService.running;
            long now = System.currentTimeMillis();
            if (running) {
                String sp = RecorderService.sessionPath;
                if (sp != null && !sp.isEmpty()) {
                    File dir = new File(sp);
                    if (!sp.equals(observedSession)) {
                        observedSession = sp;
                        observedParts = 0;
                    }
                    observedParts = Math.max(observedParts, countParts(dir));
                }
            }
            if (wasRunning && !running) {
                // Recorded in state() (polled every 500 ms) so the UI can show
                // "已保存" even if the service cleared the session after upload.
                lastStopAt = now;
                lastStopSec = Math.max(0, RecorderService.bytesWritten / (RATE * 2L));
                int seg = Math.max(30, Prefs.load(act).segmentSeconds);
                lastStopParts = observedParts > 0 ? observedParts
                        : (int) Math.max(1, Math.ceil(lastStopSec / (double) seg));
                lastStopSession = observedSession;
                lastStopUpload = RecorderService.uploadStatus == null ? "" : RecorderService.uploadStatus;
                String after = RecorderService.sessionPath;
                lastStopKept = after != null && !after.isEmpty() && new File(after).isDirectory();
            }
            wasRunning = running;
            if (!running) {
                observedSession = "";
                observedParts = 0;
            }
            Prefs p = Prefs.load(act);
            String sp = RecorderService.sessionPath;
            boolean prep = running && (RecorderService.startInSec > 0 || sp == null || sp.isEmpty());

            JSONObject o = new JSONObject();
            o.put("ok", true);
            o.put("running", running);
            o.put("prep", prep);
            o.put("startInSec", prep ? Math.max(0, RecorderService.startInSec) : 0);
            o.put("startedAtMs", running && !prep ? RecorderService.startedAtMs : 0);
            o.put("lastRmsDb", RecorderService.lastRmsDb);
            o.put("bytesWritten", RecorderService.bytesWritten);
            o.put("audioSeconds", RecorderService.bytesWritten / (RATE * 2.0));
            o.put("sourceName", RecorderService.sourceName == null ? "" : RecorderService.sourceName);
            o.put("lastError", RecorderService.lastError == null ? "" : RecorderService.lastError);
            o.put("uploadStatus", RecorderService.uploadStatus == null ? "" : RecorderService.uploadStatus);
            o.put("uploadConfigured", p.configured());
            o.put("segmentSeconds", Math.max(30, p.segmentSeconds));
            o.put("probeText", probeText);

            o.put("analyzing", analyzing);
            o.put("analyzingSec", analyzing ? (now - analyzingSince) / 1000.0 : 0);
            o.put("analyzeError", analyzeError == null ? "" : analyzeError);
            o.put("analyzeResult", analyzeResult == null ? "" : analyzeResult);
            o.put("analyzeElapsedMs", analyzeElapsedMs);

            JSONObject stop = new JSONObject();
            stop.put("at", lastStopAt);
            stop.put("sec", lastStopSec);
            stop.put("parts", lastStopParts);
            stop.put("session", lastStopSession);
            stop.put("uploadStatus", lastStopUpload);
            stop.put("kept", lastStopKept);
            o.put("lastStop", stop);

            JSONObject pend = pendingJson();
            if (pend != null) o.put("pending", pend);
            return o.toString();
        } catch (Exception e) {
            return err(e.getClass().getSimpleName() + ": " + e.getMessage(), false);
        }
    }

    // ---- analysis --------------------------------------------------------

    @JavascriptInterface
    public String analyzeLatest() {
        if (RecorderService.running) return err("正在录音，先点停止并保存", false);
        if (analyzing) return ok("\"already\":true");
        File dir = pendingDir();
        if (dir == null) {
            return err("没有等待分析的录音：可能已上传到 NAS 并在本机清空，请在 NAS 上分析", false);
        }
        return startAnalyze(dir);
    }

    /** Deep-link entry: analyze a session directory handed in by adb / notification. */
    void analyzePath(String path) {
        if (RecorderService.running || analyzing) return;
        File dir = new File(path);
        if (dir.isDirectory() && countParts(dir) > 0) startAnalyze(dir);
    }

    private String startAnalyze(File dir) {
        analyzing = true;
        analyzingSince = System.currentTimeMillis();
        analyzeError = "";
        analyzeResult = "";
        analyzeElapsedMs = 0;
        final String sid = dir.getName();
        new Thread(() -> {
            NightAnalyzer.Result r = NightAnalyzer.analyze(act.getApplicationContext(), dir);
            long ms = System.currentTimeMillis() - analyzingSince;
            if (!r.ok) {
                analyzeError = (r.error == null || r.error.isEmpty()) ? "分析失败" : r.error;
            }
            try {
                JSONObject o = new JSONObject();
                o.put("ok", r.ok);
                o.put("error", r.error == null ? "" : r.error);
                o.put("session", sid);
                o.put("snore_s", r.snoreMinutes * 60.0);
                o.put("snore_count", r.snoreCount);
                o.put("talk_count", r.talkCount);
                o.put("cough_count", r.coughCount);
                o.put("gaps", r.gaps);
                o.put("noise_floor_db", r.noiseFloorDb);
                o.put("segments", r.segments);
                o.put("elapsed_ms", ms);
                analyzeResult = o.toString();
            } catch (Exception ignored) {
            }
            analyzeElapsedMs = ms;
            analyzing = false;
        }, "night-analyze").start();
        return ok("\"started\":true");
    }

    // ---- NAS (read nights + write labels over LAN) -----------------------

    /** GET a NAS App API path, e.g. /api/nights?limit=12; returns the JSON body. */
    @JavascriptInterface
    public String nasGet(String path) {
        return nasRequest("GET", path, null);
    }

    @JavascriptInterface
    public String nasPost(String path, String body) {
        return nasRequest("POST", path, body == null ? "{}" : body);
    }

    @JavascriptInterface
    public String nasDelete(String path) {
        return nasRequest("DELETE", path, null);
    }

    private String nasRequest(String method, String path, String body) {
        String base = Prefs.load(act).effectiveNasBase();
        if (base.isEmpty()) return err("未配置 NAS 地址", false);
        try {
            NasClient.Res r = NasClient.request(base, method, path, body);
            String text = r.body == null ? "" : r.body.trim();
            if (r.code >= 200 && r.code < 300) {
                if (text.isEmpty()) return err("NAS 返回为空", false);
                return text;
            }
            // The API answers errors with JSON too; pass it through when present.
            if (text.startsWith("{")) return text;
            return err("NAS HTTP " + r.code, false);
        } catch (Exception e) {
            try {
                JSONObject o = new JSONObject();
                o.put("ok", false);
                o.put("offline", true);
                String msg = e.getMessage();
                o.put("error", e.getClass().getSimpleName() + (msg == null ? "" : ": " + msg));
                return o.toString();
            } catch (Exception ignore) {
                return "{\"ok\":false,\"offline\":true}";
            }
        }
    }

    // ---- settings --------------------------------------------------------

    @JavascriptInterface
    public String settings() {
        try {
            Prefs p = Prefs.load(act);
            JSONObject o = new JSONObject();
            o.put("ok", true);
            o.put("url", p.url);
            o.put("user", p.user);
            o.put("upload", p.upload);
            o.put("deleteAfterUpload", p.deleteAfterUpload);
            o.put("configured", p.configured());
            o.put("segmentSeconds", Math.max(30, p.segmentSeconds));
            o.put("readNas", p.readNas);
            o.put("nasUrl", p.effectiveNasBase());
            o.put("nasExplicit", p.nasUrl);
            return o.toString();
        } catch (Exception e) {
            return err("settings", false);
        }
    }

    @JavascriptInterface
    public void openSettings() {
        main.post(() -> act.startActivity(new Intent(act, RecorderSettingsActivity.class)));
    }

    /** Hide a stale unanalyzed session from "pending" without deleting its files. */
    @JavascriptInterface
    public void dismissPending(String session) {
        if (session == null || !session.startsWith("session-")) return;
        act.getSharedPreferences(STATE_PREFS, 0).edit()
                .putString("dismissed_pending", session).apply();
    }

    @JavascriptInterface
    public void toast(String msg) {
        final String text = msg == null ? "" : msg;
        main.post(() -> Toast.makeText(act, text, Toast.LENGTH_SHORT).show());
    }

    // ---- filesystem helpers ----------------------------------------------

    private static int countParts(File dir) {
        File[] files = dir.listFiles();
        if (files == null) return 0;
        int n = 0;
        for (File f : files) {
            if (f.isFile() && f.getName().startsWith("part-") && f.getName().endsWith(".wav")) n++;
        }
        return n;
    }

    /** Seconds of audio in a session dir, from WAV file sizes (44-byte header). */
    private static double partsSeconds(File dir) {
        File[] files = dir.listFiles();
        if (files == null) return 0;
        long bytes = 0;
        for (File f : files) {
            if (f.isFile() && f.getName().startsWith("part-") && f.getName().endsWith(".wav")) {
                bytes += wavDataBytes(f);
            }
        }
        return bytes / (RATE * 2.0);
    }

    private static long wavDataBytes(File f) {
        try (RandomAccessFile raf = new RandomAccessFile(f, "r")) {
            long len = raf.length();
            if (len < 44) return Math.max(0, len);
            raf.seek(40);
            int b0 = raf.read(), b1 = raf.read(), b2 = raf.read(), b3 = raf.read();
            long dataLen = (b0 & 0xffL) | ((b1 & 0xffL) << 8) | ((b2 & 0xffL) << 16) | ((b3 & 0xffL) << 24);
            if (dataLen <= 0 || dataLen > len) return len - 44;
            return dataLen;
        } catch (Exception e) {
            return 0;
        }
    }

    /** Latest finished-but-unanalyzed session (has parts, no report yet). */
    private File pendingDir() {
        if (RecorderService.running || analyzing) return null;
        File base = new File(act.getExternalFilesDir(null), "nights");
        File[] dirs = base.listFiles();
        if (dirs == null) return null;
        String dismissed = act.getSharedPreferences(STATE_PREFS, 0)
                .getString("dismissed_pending", "");
        File best = null;
        for (File d : dirs) {
            if (!d.isDirectory() || !d.getName().startsWith("session-")) continue;
            if (d.getName().equals(dismissed)) continue;
            if (new File(d, "report/summary.json").isFile()) continue;
            if (countParts(d) == 0) continue;
            if (best == null || d.lastModified() > best.lastModified()) best = d;
        }
        return best;
    }

    private JSONObject pendingJson() {
        try {
            File d = pendingDir();
            if (d == null) return null;
            JSONObject o = new JSONObject();
            o.put("session", d.getName());
            o.put("parts", countParts(d));
            o.put("sec", partsSeconds(d));
            o.put("at", d.lastModified());
            return o;
        } catch (Exception e) {
            return null;
        }
    }
}
