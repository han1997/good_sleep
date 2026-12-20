package net.goodsleep.recorder;

import java.io.File;
import java.io.IOException;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

/**
 * Background uploader: queues finished segments and PUTs them to WebDAV.
 *
 * Uploading happens on the LAN while the phone records; a failed upload is
 * retried a few times, then left on disk so nothing is lost.
 */
final class Uploader implements Runnable {
    enum State { IDLE, RUNNING, DONE, FAILED }

    private static final int MAX_ATTEMPTS = 4;

    private final WebDavClient client;
    private final String sessionName;
    private final boolean deleteAfterUpload;
    private final LinkedBlockingQueue<File> queue = new LinkedBlockingQueue<>();
    private volatile boolean stopping = false;
    private Thread thread;

    volatile State state = State.IDLE;
    volatile String message = "";
    volatile long bytesSent = 0;
    volatile long bytesTotal = 0;
    volatile int uploaded = 0;
    volatile int failed = 0;

    Uploader(String base, String user, String pass, String sessionName,
             boolean deleteAfterUpload) {
        this.client = new WebDavClient(base, user, pass);
        this.sessionName = sessionName;
        this.deleteAfterUpload = deleteAfterUpload;
    }

    void start() {
        thread = new Thread(this, "webdav-upload");
        thread.start();
    }

    void enqueue(File file) {
        if (file != null && file.exists()) {
            bytesTotal += file.length();
            queue.add(file);
        }
    }

    void shutdown() {
        stopping = true;
        if (thread != null) {
            try {
                thread.join(TimeUnit.SECONDS.toMillis(120));
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
        }
    }

    @Override
    public void run() {
        state = State.RUNNING;
        try {
            client.ensureParents("/" + sessionName + "/x");
        } catch (IOException e) {
            message = "无法创建目录：" + e.getMessage();
            state = State.FAILED;
            return;
        }
        while (!stopping || !queue.isEmpty()) {
            File file;
            try {
                file = queue.poll(500, TimeUnit.MILLISECONDS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                break;
            }
            if (file == null) {
                continue;
            }
            String path = "/" + sessionName + "/" + file.getName();
            boolean ok = false;
            String lastError = "";
            for (int attempt = 1; attempt <= MAX_ATTEMPTS && !stopping; attempt++) {
                try {
                    WebDavClient.Response r = client.put(file, path, (sent, total) -> {
                        message = String.format(Locale.US, "上传 %s %d%%",
                                file.getName(), total > 0 ? sent * 100 / total : 0);
                    });
                    if (r.code >= 200 && r.code < 300) {
                        ok = true;
                        break;
                    }
                    lastError = "HTTP " + r.code;
                } catch (IOException e) {
                    lastError = e.getClass().getSimpleName() + " " + e.getMessage();
                }
                sleep(2000L * attempt);
            }
            if (ok) {
                bytesSent += file.length();
                uploaded++;
                if (deleteAfterUpload && verifyRemote(file, path)) {
                    //noinspection ResultOfMethodCallIgnored
                    file.delete();
                } else if (deleteAfterUpload) {
                    message = "已上传但未校验通过，保留本地：" + file.getName();
                }
                message = String.format(Locale.US, "已上传 %d 段", uploaded);
            } else {
                failed++;
                message = "上传失败（保留本地）：" + file.getName() + " " + lastError;
            }
        }
        state = failed > 0 ? State.FAILED : State.DONE;
        if (state == State.DONE) {
            message = String.format(Locale.US, "上传完成：%d 段", uploaded);
        }
    }

    /** Only delete local audio after the NAS reports the same byte count. */
    private boolean verifyRemote(File file, String path) {
        for (int attempt = 0; attempt < 3; attempt++) {
            try {
                long size = client.remoteSize(path);
                if (size == file.length()) {
                    return true;
                }
                if (size < 0) {
                    return false;
                }
            } catch (IOException ignored) {
            }
            sleep(1000);
        }
        return false;
    }

    private static void sleep(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    /** Session-level metadata and index, uploaded after the audio. */
    void uploadMeta(List<File> files) {
        for (File f : files) {
            if (!f.exists()) {
                continue;
            }
            try {
                byte[] data = java.nio.file.Files.readAllBytes(f.toPath());
                WebDavClient.Response r = client.putBytes(
                        data, "/" + sessionName + "/" + f.getName());
                if (r.code < 200 || r.code >= 300) {
                    message = "元数据上传失败：" + f.getName() + " HTTP " + r.code;
                }
            } catch (IOException e) {
                message = "元数据上传失败：" + f.getName();
            }
        }
    }

    /**
     * True when every file of the session exists remotely with the same size.
     * Only then is it safe to drop the local directory.
     */
    boolean verifySession(List<File> files) {
        if (failed > 0) {
            return false;
        }
        for (File f : files) {
            if (!f.exists()) {
                continue;
            }
            try {
                if (client.remoteSize("/" + sessionName + "/" + f.getName()) != f.length()) {
                    return false;
                }
            } catch (IOException e) {
                return false;
            }
        }
        return true;
    }
}
