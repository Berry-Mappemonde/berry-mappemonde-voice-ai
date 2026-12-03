# Python 3.12 image for the FastAPI voice service and the snapshot worker.
# The process runs as uid 10001 (voice). Render injects PORT; this image does not set it.
# Only the installable package is copied. A local .env file is not part of the image.

FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

RUN useradd --create-home --uid 10001 --user-group voice \
    && mkdir -p /var/snapshots \
    && chown voice:voice /var/snapshots

WORKDIR /app

COPY pyproject.toml README.md ./
COPY voice_ai ./voice_ai
COPY vendor ./vendor

RUN pip install --no-cache-dir .

USER voice

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn voice_ai.orchestrator.app:create_captain_app --factory --host 0.0.0.0 --port ${PORT:-8000} --no-access-log"]
