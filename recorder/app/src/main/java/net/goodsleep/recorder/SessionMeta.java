package net.goodsleep.recorder;

import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** Minimal session metadata writer; no JSON library needed. */
final class SessionMeta {
    private final File dir;
    private final StringBuilder segments = new StringBuilder();
    private final long startEpochMs;
    private final int batteryStart;
    private String chosenSource = "unknown";
    private int actualRate;
    private int actualChannels;
    private long endEpochMs;
    private long frames;
    private long silentSeconds;
    private String error = "";

    SessionMeta(File dir, long startEpochMs, int batteryStart) {
        this.dir = dir;
        this.startEpochMs = startEpochMs;
        this.batteryStart = batteryStart;
        if (!dir.exists() && !dir.mkdirs()) {
            throw new IllegalStateException("cannot create " + dir);
        }
    }

    void setSource(String source, int rate, int channels) {
        this.chosenSource = source;
        this.actualRate = rate;
        this.actualChannels = channels;
    }

    synchronized void addSegment(String name, long segmentStartMs, long segmentFrames,
                                 boolean complete, int silentSeconds) {
        segments.append(String.format(Locale.US,
                "{\"file\":\"%s\",\"start_ms\":%d,\"frames\":%d,\"complete\":%b,\"silent_s\":%d}%n",
                name, segmentStartMs, segmentFrames, complete, silentSeconds));
        frames += segmentFrames;
        this.silentSeconds += silentSeconds;
    }

    synchronized void setEnd(long endEpochMs, int batteryEnd, String error) {
        this.endEpochMs = endEpochMs;
        if (error != null && !error.isEmpty()) {
            this.error = error;
        }
        writeFiles(batteryEnd);
    }

    /** Snapshot for the NAS side while the night is still running. */
    synchronized void writeProgress() {
        writeFiles(-1, true);
    }

    private void writeFiles(int batteryEnd) {
        writeFiles(batteryEnd, false);
    }

    private void writeFiles(int batteryEnd, boolean partial) {
        try {
            File seg = new File(dir, "segments.jsonl");
            try (PrintWriter out = new PrintWriter(new FileWriter(seg, true))) {
                out.print(segments);
                segments.setLength(0);
            }
            long end = endEpochMs > 0 ? endEpochMs : System.currentTimeMillis();
            long durMs = end - startEpochMs;
            String json = String.format(Locale.US,
                    "{\n" +
                    "  \"app\": \"SleepRecorder 0.1\",\n" +
                    "  \"device\": \"%s\",\n" +
                    "  \"android_sdk\": %d,\n" +
                    "  \"start_epoch_ms\": %d,\n" +
                    "  \"start_iso\": \"%s\",\n" +
                    "  \"partial\": %b,\n" +
                    "  \"end_epoch_ms\": %d,\n" +
                    "  \"duration_s\": %.1f,\n" +
                    "  \"sample_rate\": %d,\n" +
                    "  \"channels\": %d,\n" +
                    "  \"audio_source\": \"%s\",\n" +
                    "  \"battery_start\": %d,\n" +
                    "  \"battery_end\": %d,\n" +
                    "  \"frames\": %d,\n" +
                    "  \"silent_s\": %d,\n" +
                    "  \"error\": \"%s\"\n" +
                    "}\n",
                    escape(android.os.Build.MODEL), android.os.Build.VERSION.SDK_INT,
                    startEpochMs, iso(startEpochMs), partial,
                    end, durMs / 1000.0,
                    actualRate, actualChannels, escape(chosenSource),
                    batteryStart, batteryEnd, frames, silentSeconds, escape(error));
            Files.write(new File(dir, "meta.json").toPath(),
                    json.getBytes(StandardCharsets.UTF_8));
        } catch (IOException ignored) {
            // Nothing useful to do while the phone is asleep; segments stay valid.
        }
    }

    private static String iso(long epochMs) {
        return new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US)
                .format(new Date(epochMs));
    }

    private static String escape(String s) {
        if (s == null) return "";
        return s.replace("\\", "\\\\").replace("\"", "\\\"");
    }
}
