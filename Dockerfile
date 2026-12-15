# On-premise voice assistant — application image.
# Config-only scaffold: builds the Python app (core deps). Speech/RAG
# engines are optional extras; add them via build arg, e.g.
#   docker build --build-arg EXTRAS=all .
# Model weights are NOT baked in: they live on the customer's disk /
# named volumes (Ollama volume, app data volume) so the image stays
# small and no caller data or model licence is redistributed by default.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install dependencies first (layer cache), then the package.
COPY pyproject.toml README.md ./
COPY voice_assistant ./voice_assistant
ARG EXTRAS=""
RUN if [ -n "$EXTRAS" ]; then pip install ".[$EXTRAS]"; else pip install .; fi

# Sample/demo documents (synthetic only — never customer data in image).
COPY data/sample_docs ./data/sample_docs
COPY data/sample_docs_es ./data/sample_docs_es

# Run unprivileged; data dir is a volume in compose.
RUN useradd --create-home --uid 10001 va \
    && mkdir -p /app/data \
    && chown -R va:va /app
USER va

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

# Dashboard/API entry point. Binds 0.0.0.0 inside the container only;
# compose publishes to 127.0.0.1 on the host by default (see
# docker-compose.yml). Config smoke check: python -m voice_assistant
CMD ["uvicorn", "voice_assistant.dashboard.app:app", \
     "--host", "0.0.0.0", "--port", "8000"]
