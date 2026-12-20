package net.goodsleep.recorder;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.BatteryManager;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;

import java.io.BufferedWriter;
import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** Foreground service that records 16 kHz mono PCM16 in 10-minute WAV segments. */
public class RecorderService extends Service {
    static final String ACTION_START = "net.goodsleep.recorder.START";
    static final String ACTION_STOP = "net.goodsleep.recorder.STOP";

    private static final String CHANNEL_ID = "recording";
    private static final int NOTIF_ID = 41;
    static final int SAMPLE_RATE = 16000;

    /** Which AudioSource actually opened; shown in the UI and written to meta. */
    static volatile String sourceName = "";

    /**
     * Delay before the mic opens. The activity starts the service immediately,
     * so locking the screen right after tapping cannot freeze the countdown;
     * placement noise stays outside the session.
     */
    private static final long START_DELAY_MS = 10_000;
    static volatile int startInSec = 0;

    private static final int[] MIC_SOURCES = {
            MediaRecorder.AudioSource.UNPROCESSED,
            MediaRecorder.AudioSource.VOICE_RECOGNITION,
            MediaRecorder.AudioSource.MIC,
    };
    private static final String[] MIC_SOURCE_NAMES = {
            "UNPROCESSED", "VOICE_RECOGNITION", "MIC"};

    static volatile boolean running = false;
    static volatile long startedAtMs = 0;
    static volatile int lastRmsDb = -120;
    static volatile String sessionPath = "";
    static volatile long bytesWritten = 0;
    static volatile String lastError = "";
    static volatile String uploadStatus = "";
    static volatile boolean uploading = false;

    private volatile boolean stopRequested = false;
    private Thread worker;
    private PowerManager.WakeLock wakeLock;
    private Uploader uploader;
    private volatile boolean prefsDeleteAfter = true;

    @Override
    public void onCreate() {
        super.onCreate();
        createChannel();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent != null ? intent.getAction() : null;
        if (ACTION_STOP.equals(action)) {
            stopRequested = true;
            return START_NOT_STICKY;
        }

        if (running) {
            return START_STICKY;
        }

        startedAtMs = System.currentTimeMillis();
        lastError = "";
        bytesWritten = 0;
        sessionPath = "";
        startInSec = 0;
        stopRequested = false;
        running = true;
        startForeground(NOTIF_ID, buildNotification("准备录音", "正在打开麦克风…"));

        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "SleepRecorder::rec");
        wakeLock.setReferenceCounted(false);
        wakeLock.acquire();

        worker = new Thread(this::recordLoop, "night-recorder");
        worker.start();
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        stopRequested = true;
        if (worker != null) {
            try {
                worker.join(5000);
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
        }
        if (wakeLock != null && wakeLock.isHeld()) {
            wakeLock.release();
        }
        running = false;
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private void createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel ch = new NotificationChannel(
                    CHANNEL_ID, "整夜录音", NotificationManager.IMPORTANCE_LOW);
            ch.setDescription("录音进行中的常驻通知");
            ch.setShowBadge(false);
            NotificationManager nm = getSystemService(NotificationManager.class);
            nm.createNotificationChannel(ch);
        }
    }

    private Notification buildNotification(String title, String text) {
        Intent open = new Intent(this, MainActivity.class);
        PendingIntent pi = PendingIntent.getActivity(
                this, 0, open, PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CHANNEL_ID)
                .setContentTitle(title)
                .setContentText(text)
                .setSmallIcon(android.R.drawable.ic_btn_speak_now)
                .setContentIntent(pi)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .build();
    }

    private void updateNotification(String title, String text) {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        nm.notify(NOTIF_ID, buildNotification(title, text));
    }

    private boolean waitForStart() {
        long until = SystemClock.elapsedRealtime() + START_DELAY_MS;
        while (!stopRequested) {
            long leftMs = until - SystemClock.elapsedRealtime();
            if (leftMs <= 0) break;
            startInSec = (int) ((leftMs + 999) / 1000);
            updateNotification("准备录音", startInSec + " 秒后开始，摆好手机别再动");
            SystemClock.sleep(200);
        }
        startInSec = 0;
        return !stopRequested;
    }

    private void recordLoop() {
        if (!waitForStart()) {
            running = false;
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf();
            return;
        }
        startedAtMs = System.currentTimeMillis();
        SessionMeta meta = null;
        BufferedWriter level = null;
        long startEpoch = System.currentTimeMillis();
        String stamp = new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US)
                .format(new Date(startEpoch));
        File base = new File(getExternalFilesDir(null), "nights");
        File dir = new File(base, "session-" + stamp);
        int batteryStart = batteryLevel();
        AudioRecord recorder = null;

        try {
            if (!dir.exists() && !dir.mkdirs()) {
                throw new IOException("cannot create " + dir);
            }
            sessionPath = dir.getAbsolutePath();
            meta = new SessionMeta(dir, startEpoch, batteryStart);
            Prefs prefs = Prefs.load(this);
            prefsDeleteAfter = prefs.deleteAfterUpload;
            int segmentSeconds = Math.max(30, prefs.segmentSeconds);
            if (prefs.configured()) {
                uploader = new Uploader(prefs.url, prefs.user, prefs.pass,
                        dir.getName(), prefs.deleteAfterUpload);
                uploader.start();
                uploading = true;
            }
            level = new BufferedWriter(new FileWriter(new File(dir, "level.csv")));
            level.write("t_s,rms_db,peak_db,silent\n");

            int minBuf = AudioRecord.getMinBufferSize(
                    SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
            if (minBuf <= 0) {
                throw new IOException("AudioRecord buffer size " + minBuf);
            }
            int bufSize = Math.max(minBuf * 2, SAMPLE_RATE / 2);

            recorder = openMic(bufSize);
            if (recorder == null) {
                throw new IOException("no usable audio source");
            }
            meta.setSource(sourceName, SAMPLE_RATE, 1);

            recorder.startRecording();
            if (recorder.getRecordingState() != AudioRecord.RECORDSTATE_RECORDING) {
                throw new IOException("AudioRecord did not start");
            }

            updateNotification("正在录音", "已开始，锁屏可继续");

            short[] buf = new short[bufSize / 2];
            byte[] bytes = new byte[buf.length * 2];
            WavWriter wav = null;
            long audioFrames = 0;      // frames since recording began
            long segmentStart = startEpoch;
            long segmentFrames = 0;
            int segmentSilent = 0;
            int segmentIndex = 0;
            long secondFrames = 0;
            double secondSumSq = 0;
            int secondPeak = 0;
            int silentSeconds = 0;
            long lastNotify = 0;
            long lastLevelLog = 0;
            boolean secondQuiet = false;

            wav = new WavWriter(new File(dir, segmentName(segmentIndex)), SAMPLE_RATE);

            while (!stopRequested) {
                int n = recorder.read(buf, 0, buf.length);
                if (n < 0) {
                    lastError = "read error " + n;
                    break;
                }
                if (n == 0) {
                    SystemClock.sleep(5);
                    continue;
                }

                for (int i = 0; i < n; i++) {
                    short s = buf[i];
                    bytes[2 * i] = (byte) (s & 0xff);
                    bytes[2 * i + 1] = (byte) ((s >> 8) & 0xff);
                }
                wav.write(bytes, n * 2);
                bytesWritten += n * 2;
                segmentFrames += n;
                audioFrames += n;

                boolean allZero = true;
                for (int i = 0; i < n; i++) {
                    int v = buf[i];
                    if (v != 0) {
                        allZero = false;
                    }
                    secondSumSq += (double) v * v;
                    int a = Math.abs(v);
                    if (a > secondPeak) secondPeak = a;
                }
                secondFrames += n;
                if (allZero) segmentSilent++;
                if (secondFrames >= SAMPLE_RATE) {
                    double rms = Math.sqrt(secondSumSq / secondFrames);
                    double db = 20 * Math.log10(rms / 32768.0 + 1e-12);
                    double peakDb = 20 * Math.log10(secondPeak / 32768.0 + 1e-12);
                    lastRmsDb = (int) Math.round(db);
                    boolean silent = secondPeak == 0;
                    // Quiet enough to cut: at least 12 dB under a typical snore.
                    secondQuiet = db < -55.0;
                    if (silent) silentSeconds++;
                    long t = (System.currentTimeMillis() - startEpoch) / 1000;
                    level.write(String.format(Locale.US, "%d,%.1f,%.1f,%b%n",
                            t, db, peakDb, silent));
                    level.flush();
                    secondSumSq = 0;
                    secondFrames = 0;
                    secondPeak = 0;
                    long now = System.currentTimeMillis();
                    if (now - lastNotify > 15000) {
                        long elapsed = (now - startEpoch) / 1000;
                        String up = uploader != null ? " · " + uploader.message : "";
                        updateNotification("正在录音",
                                String.format(Locale.US, "%02d:%02d:%02d · %d dBFS%s",
                                        elapsed / 3600, elapsed / 60 % 60, elapsed % 60,
                                        lastRmsDb, up));
                        lastNotify = now;
                    }
                    lastLevelLog = now;
                }

                long segMs = (segmentFrames * 1000L) / SAMPLE_RATE;
                // Roll over in a quiet moment so no snore straddles the cut;
                // wait at most 15 s for silence, then cut anyway.
                boolean due = segMs >= segmentSeconds * 1000L;
                boolean overdue = segMs >= (segmentSeconds + 15L) * 1000L;
                if (due && (overdue || secondQuiet)) {
                    wav.close();
                    meta.addSegment(segmentName(segmentIndex), segmentStart,
                            segmentFrames, true, segmentSilent);
                    if (uploader != null) {
                        uploader.enqueue(new File(dir, segmentName(segmentIndex)));
                    }
                    meta.writeProgress();
                    segmentIndex++;
                    segmentStart = startEpoch + (audioFrames * 1000L) / SAMPLE_RATE;
                    segmentFrames = 0;
                    segmentSilent = 0;
                    wav = new WavWriter(new File(dir, segmentName(segmentIndex)), SAMPLE_RATE);
                }
            }

            if (wav != null) {
                wav.close();
                meta.addSegment(segmentName(segmentIndex), segmentStart,
                        segmentFrames, true, segmentSilent);
                if (uploader != null) {
                    uploader.enqueue(new File(dir, segmentName(segmentIndex)));
                }
            }
        } catch (Throwable t) {
            lastError = t.getClass().getSimpleName() + ": " + t.getMessage();
        } finally {
            if (recorder != null) {
                try {
                    recorder.stop();
                } catch (Throwable ignored) {
                }
                recorder.release();
            }
            if (level != null) {
                try {
                    level.close();
                } catch (IOException ignored) {
                }
            }
            if (meta != null) {
                meta.setEnd(System.currentTimeMillis(), batteryLevel(), lastError);
            }
            if (uploader != null) {
                java.util.List<File> metaFiles = java.util.Arrays.asList(
                        new File(dir, "segments.jsonl"),
                        new File(dir, "meta.json"),
                        new File(dir, "level.csv"));
                uploader.uploadMeta(metaFiles);
                uploader.shutdown();
                uploadStatus = uploader.message;
                uploading = false;

                // Everything is on the NAS and byte-verified: drop the whole
                // local session so the phone keeps no night audio at all.
                if (prefsDeleteAfter && uploader.verifySession(metaFiles)) {
                    File[] left = dir.listFiles();
                    if (left != null) {
                        for (File f : left) {
                            //noinspection ResultOfMethodCallIgnored
                            f.delete();
                        }
                    }
                    //noinspection ResultOfMethodCallIgnored
                    dir.delete();
                    uploadStatus = uploader.message + "，本地已清空";
                    sessionPath = "";
                }
            }
            running = false;
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf();
        }
    }

    private static String segmentName(int index) {
        return String.format(Locale.US, "part-%03d.wav", index);
    }

    /** Open the least processed mic that works; records the choice in sourceName. */
    static AudioRecord openMic(int bufSize) {
        for (int i = 0; i < MIC_SOURCES.length; i++) {
            AudioRecord candidate = new AudioRecord(
                    MIC_SOURCES[i], SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT, bufSize);
            if (candidate.getState() == AudioRecord.STATE_INITIALIZED) {
                sourceName = MIC_SOURCE_NAMES[i];
                return candidate;
            }
            candidate.release();
        }
        return null;
    }

    private int batteryLevel() {
        BatteryManager bm = (BatteryManager) getSystemService(BATTERY_SERVICE);
        return bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);
    }
}
