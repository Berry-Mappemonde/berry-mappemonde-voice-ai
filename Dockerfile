# Python 3.12 image for the FastAPI voice service and the snapshot worker.
# The container starts as root so /app/start.sh can chown a Render disk at
# /var/data, then drops to uid 10001 (captain) before any Python process runs.
# Debian already has a system group named voice.
# Render injects PORT; this image does not set it.
# Only the installable package is copied, into /build, and /build is deleted after install.
# /app holds the start script and no application source, so uvicorn imports the installed package. No .env is in the image.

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

COPY scripts/start.sh /app/start.sh
RUN chmod 755 /app/start.sh

# No USER instruction: the entrypoint starts as root so a root-owned
# /var/data disk can be chowned. start.sh then drops to UID 10001
# before starting the worker or uvicorn.

EXPOSE 8000

CMD ["/app/start.sh"]
