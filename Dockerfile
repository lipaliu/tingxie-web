FROM node:22-bookworm-slim AS js
FROM python:3.12-slim-bookworm
COPY --from=js /usr/local/bin/node /usr/local/bin/node
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1 HF_HUB_DISABLE_XET=1 HF_HUB_DISABLE_TELEMETRY=1 PORT=8080
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates libgomp1 libstdc++6 tini && rm -rf /var/lib/apt/lists/* && useradd -m -u 10001 team && mkdir /srv/desk && chown team /srv/desk
WORKDIR /srv/desk
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && python -m yt_dlp --version
USER team
ARG ASR_MODEL=base
RUN python -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-$ASR_MODEL',local_dir='models',allow_patterns=['config.json','model.bin','tokenizer.json','vocabulary.*','README.md'])" && python -c "from faster_whisper import WhisperModel; WhisperModel('models', device='cpu', compute_type='int8')"
ENV ASR_DIR=/srv/desk/models HF_HUB_OFFLINE=1
COPY app.py fetch.py worker.py scope.py studio.py report.py reading.py analysis_api.py ./
COPY static/ static/
EXPOSE 8080
ENTRYPOINT ["/usr/bin/tini","-g","--"]
CMD ["sh","-c","exec python -m uvicorn app:app --host 0.0.0.0 --port ${PORT:-8080} --no-access-log --workers 1"]
