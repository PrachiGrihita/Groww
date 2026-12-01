# Docker image for the GrowwChatbot API + UI.
# Build bakes the vector index and the MiniLM model into the image for fast,
# offline-safe cold starts.

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    ALLOW_LIVE_FETCH=false \
    PORT=8000

WORKDIR /app

# System deps kept minimal; onnxruntime ships manylinux wheels.
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts
COPY web ./web
COPY data/sources ./data/sources
COPY .env.example ./.env.example

# Build the Chroma index from committed snapshots (no network crawl).
RUN python scripts/build_index.py --rebuild

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT}/api/health" || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
