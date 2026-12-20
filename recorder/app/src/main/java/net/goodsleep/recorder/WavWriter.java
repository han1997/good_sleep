package net.goodsleep.recorder;

import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.SystemClock;

import java.io.File;
import java.io.IOException;

/** One contiguous 16-bit mono WAV segment. */
final class WavWriter implements AutoCloseable {
    private final File file;
    private final java.io.RandomAccessFile raf;
    private long dataBytes;
    private final int sampleRate;

    WavWriter(File file, int sampleRate) throws IOException {
        this.file = file;
        this.sampleRate = sampleRate;
        this.raf = new java.io.RandomAccessFile(file, "rw");
        raf.setLength(0);
        writeHeader(0);
    }

    private void writeHeader(long dataLen) throws IOException {
        int channels = 1;
        int bits = 16;
        long byteRate = (long) sampleRate * channels * bits / 8;
        int blockAlign = channels * bits / 8;

        raf.seek(0);
        raf.writeBytes("RIFF");
        writeLE32(36 + dataLen);
        raf.writeBytes("WAVE");
        raf.writeBytes("fmt ");
        writeLE32(16);
        writeLE16(1);                 // PCM
        writeLE16(channels);
        writeLE32(sampleRate);
        writeLE32(byteRate);
        writeLE16(blockAlign);
        writeLE16(bits);
        raf.writeBytes("data");
        writeLE32(dataLen);
    }

    void write(byte[] buffer, int length) throws IOException {
        raf.write(buffer, 0, length);
        dataBytes += length;
    }

    long dataBytes() {
        return dataBytes;
    }

    File file() {
        return file;
    }

    private void writeLE16(int v) throws IOException {
        raf.write(v & 0xff);
        raf.write((v >> 8) & 0xff);
    }

    private void writeLE32(long v) throws IOException {
        raf.write((int) (v & 0xff));
        raf.write((int) ((v >> 8) & 0xff));
        raf.write((int) ((v >> 16) & 0xff));
        raf.write((int) ((v >> 24) & 0xff));
    }

    @Override
    public void close() throws IOException {
        writeHeader(dataBytes);
        raf.close();
    }
}
