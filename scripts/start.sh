#!/bin/sh
# Start the snapshot worker and the Captain. The container starts as root so
# a Render disk mounted at /var/data can be chowned, then this script drops
# to uid 10001 before any Python process runs.
set -eu

CAPTAIN_UID=10001
CAPTAIN_GID=10001
SNAPSHOT_DIR="${SNAPSHOT_DIR:-/var/data/snapshots}"

if [ "$(id -u)" -eq 0 ]; then
  mkdir -p "$SNAPSHOT_DIR"
  chown -R "${CAPTAIN_UID}:${CAPTAIN_GID}" /var/data
  if command -v setpriv >/dev/null 2>&1; then
    exec setpriv --reuid="$CAPTAIN_UID" --regid="$CAPTAIN_GID" --init-groups -- "$0" "$@"
  fi
  if command -v runuser >/dev/null 2>&1; then
    exec runuser -u captain -g captain -- "$0" "$@"
  fi
  echo "start.sh: need setpriv or runuser to drop from root to uid ${CAPTAIN_UID}" >&2
  exit 1
fi

mkdir -p "$SNAPSHOT_DIR"

(
  while true; do
    python -m voice_ai.worker || true
    python -c "import time; now=time.gmtime(); secs=now.tm_hour*3600+now.tm_min*60+now.tm_sec; step=21600; wait=step-(secs%step); time.sleep(wait or step)"
  done
) &

exec uvicorn voice_ai.orchestrator.app:create_captain_app --factory --host 0.0.0.0 --port "${PORT:-8000}" --no-access-log --no-proxy-headers
