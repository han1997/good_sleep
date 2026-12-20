# 录音是 16 kHz PCM WAV，分析器原生解码，因此镜像里不需要 ffmpeg。
# numpy 以 wheel 形式随镜像打包，构建时不需要访问 PyPI。
FROM python:3.12-slim

WORKDIR /app
COPY wheels /tmp/wheels
RUN pip install --no-cache-dir --no-index --find-links /tmp/wheels numpy \
 && rm -rf /tmp/wheels

COPY sleepaudio /app/sleepaudio
# Files arrive from Windows/SFTP with 0700; the container runs as uid 1000.
RUN chmod -R a+rX /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai

EXPOSE 8099
CMD ["python", "-m", "sleepaudio", "watch", "--dir", "/data", "--interval", "20", "--serve", "8099"]
