# On-premise voice assistant — application image.
# Builds the Python app (core deps). Speech/RAG engines are optional
# extras; add them via build arg, e.g.
#   docker build --build-arg EXTRAS=all .
# Model weights are NOT baked in: they live on the customer's disk /
# named volumes (Ollama volume, app data volume) so the image stays
# small and no caller data or model licence is redistributed by default.
# First run with speech (needs the EXTRAS=all build + one-time egress):
#   docker compose exec app ./setup.sh --skip-install
# downloads whisper-small + Piper voices (pinned, sha256-verified) into
# the /app/data volume. Without it the dashboard runs but TTS has no
# voice files. Core operation is offline afterwards.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    VA_PIPER_VOICES_DIR=/app/data/models/piper \
    VA_WHISPER_MODEL_DIR=/app/data/models/whisper

WORKDIR /app

# Unprivileged runtime user, created before COPY so --chown can use it.
RUN useradd --create-home --uid 10001 va

# Install dependencies first (layer cache), then the package.
COPY pyproject.toml README.md ./
COPY voice_assistant ./voice_assistant
ARG EXTRAS=""
RUN if [ -n "$EXTRAS" ]; then pip install --no-cache-dir ".[$EXTRAS]"; \
    else pip install --no-cache-dir .; fi

# Sample/demo documents (synthetic only — never customer data in image)
# and the model setup script (see header). data/models is excluded via
# .dockerignore: weights belong on the volume, never in the image.
COPY --chown=va:va data/sample_docs ./data/sample_docs
COPY --chown=va:va data/sample_docs_es ./data/sample_docs_es
COPY --chown=va:va setup.sh ./setup.sh
RUN mkdir -p /app/data/models && chown -R va:va /app/data
USER va

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

# Dashboard/API entry point. Binds 0.0.0.0 inside the container only;
# compose publishes to 127.0.0.1 on the host by default (see
# docker-compose.yml). Config smoke check: python -m voice_assistant
CMD ["uvicorn", "voice_assistant.dashboard.app:app", \
     "--host", "0.0.0.0", "--port", "8000"]
