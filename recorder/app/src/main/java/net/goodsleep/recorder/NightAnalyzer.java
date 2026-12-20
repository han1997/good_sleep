package net.goodsleep.recorder;

import android.content.Context;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;

import org.json.JSONObject;

import java.io.File;

/**
 * Runs the shared `sleepaudio` analyzer on-device via Chaquopy.
 *
 * The Python entrypoint is analyze/app_analyze.py, which is bundled straight
 * from the repo (see chaquopy.sourceSets), so the phone and the NAS execute the
 * same code and thresholds. Everything here is synchronous; callers use a
 * background thread and post the result back to the UI.
 */
public final class NightAnalyzer {
    public static final class Result {
        public boolean ok;
        public String error = "";
        public double snoreMinutes;
        public int snoreCount;
        public int talkCount;
        public int coughCount;
        public int gaps;
        public double noiseFloorDb;
        public int segments;
        public String reportPath = "";
        public long elapsedMs;
    }

    private NightAnalyzer() {
    }

    /** Run the on-device App JSON API (analyze/app_local.py) for LocalServer. */
    public static synchronized String localApi(Context context, File root, String method,
                                               String target, String ctype, String body) {
        try {
            if (!Python.isStarted()) {
                Python.start(new com.chaquo.python.android.AndroidPlatform(context));
            }
            PyObject module = Python.getInstance().getModule("app_local");
            return module.callAttr("handle", root.getAbsolutePath(), method, target,
                    ctype == null ? "" : ctype, body == null ? "" : body).toString();
        } catch (Throwable e) {
            try {
                JSONObject out = new JSONObject();
                out.put("status", 500);
                JSONObject b = new JSONObject();
                b.put("ok", false);
                b.put("error", "bridge " + e.getClass().getSimpleName() + ": " + e.getMessage());
                out.put("body", b);
                return out.toString();
            } catch (Exception ignored) {
                return "{\"status\":500,\"body\":{\"ok\":false,\"error\":\"bridge failed\"}}";
            }
        }
    }

    public static Result analyze(Context context, File sessionDir) {
        long t0 = System.currentTimeMillis();
        Result r = new Result();
        try {
            if (!Python.isStarted()) {
                Python.start(new com.chaquo.python.android.AndroidPlatform(context));
            }
            File reportDir = new File(sessionDir, "report");
            PyObject module = Python.getInstance().getModule("app_analyze");
            String json = module.callAttr("run", sessionDir.getAbsolutePath(),
                    reportDir.getAbsolutePath()).toString();
            JSONObject o = new JSONObject(json);
            r.ok = o.optBoolean("ok", false);
            if (!r.ok) {
                r.error = o.optString("error", "分析失败");
            } else {
                r.snoreMinutes = o.optDouble("snore_s", 0) / 60.0;
                JSONObject counts = o.optJSONObject("counts");
                if (counts != null) {
                    r.snoreCount = counts.optInt("snore", 0);
                    r.talkCount = counts.optInt("talk", 0);
                    r.coughCount = counts.optInt("cough", 0);
                }
                r.gaps = o.optInt("gaps", 0);
                r.noiseFloorDb = o.optDouble("noise_floor_db", 0);
                r.segments = o.optInt("segments", 0);
                r.reportPath = o.optString("report", "");
            }
        } catch (Throwable e) {
            r.ok = false;
            r.error = e.getClass().getSimpleName() + ": " + e.getMessage();
        }
        r.elapsedMs = System.currentTimeMillis() - t0;
        return r;
    }
}
