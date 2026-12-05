# Python 3.12 image for the FastAPI voice service and the snapshot worker.
# The process runs as uid 10001 (captain). Debian already has a system group named voice.
# Render injects PORT; this image does not set it.
# Only the installable package is copied, into /build, and /build is deleted after install.
# /app holds no source, so uvicorn imports the installed package. No .env is in the image.

FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

RUN groupadd --gid 10001 captain \
    && useradd --create-home --uid 10001 --gid 10001 captain \
    && mkdir -p /var/data/snapshots \
    && chown -R captain:captain /var/data

COPY pyproject.toml README.md /build/
COPY voice_ai /build/voice_ai
COPY vendor /build/vendor

RUN pip install --no-cache-dir /build \
    && rm -rf /build

WORKDIR /app

USER captain

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn voice_ai.orchestrator.app:create_captain_app --factory --host 0.0.0.0 --port ${PORT:-8000} --no-access-log --no-proxy-headers"]
