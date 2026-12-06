FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PADDLE_PDX_CACHE_HOME=/opt/paddlex \
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True

WORKDIR /app

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
       ca-certificates \
       ffmpeg \
       libgl1 \
       libglib2.0-0 \
       libgomp1 \
       tesseract-ocr \
       tesseract-ocr-eng \
       tesseract-ocr-hin \
       tesseract-ocr-pan \
       tesseract-ocr-osd \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/backend/requirements.txt
RUN python -m pip install --upgrade pip \
    && python -m pip install -r /app/backend/requirements.txt

COPY . /app
RUN mkdir -p /var/data /opt/paddlex \
    && (python scripts/preload_paddle_ocr.py \
        || echo "PaddleOCR model preload was unavailable; Tesseract and configured Gemini OCR remain available.") \
    && python -m compileall -q backend/app \
    && TRUTHSCAN_DATABASE_PATH=/tmp/truthscan-build.db \
       python -c "from backend.app.main import app; assert app.title == 'TRUTHSCAN API'" \
    && rm -f /tmp/truthscan-build.db /tmp/truthscan-build.db-shm /tmp/truthscan-build.db-wal

EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn backend.app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*' --timeout-keep-alive 30"]
