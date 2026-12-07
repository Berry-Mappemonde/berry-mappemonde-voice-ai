#!/usr/bin/env bash
# Run the Captain on this Mac against the staging Twilio account, through a
# free Cloudflare quick tunnel. Production stays on Render with its own account.
#
#   cp .env.staging.example .env.staging   # fill it in; it is git-ignored
#   scripts/staging.sh
#
# Secrets stay in .env.staging. This script never prints a value, only names.
set -euo pipefail

cd "$(dirname "$0")/.."
ENV_FILE="${STAGING_ENV_FILE:-.env.staging}"
STATE_DIR=".staging"
PORT="${STAGING_PORT:-8000}"

fail() { echo "staging: $*" >&2; exit 1; }

[ -f "$ENV_FILE" ] || fail "no $ENV_FILE. Copy .env.staging.example to $ENV_FILE and fill it in."
command -v cloudflared >/dev/null 2>&1 || fail "cloudflared is missing. Install it with: brew install cloudflared"
[ -x .venv/bin/python ] || fail "no .venv. Run: python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'"

set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a

# Never let a local run look like the Render deploy.
unset RENDER APP_ENV 2>/dev/null || true

missing=()
for name in TWILIO_ACCOUNT_SID TWILIO_AUTH_TOKEN TWILIO_PHONE_NUMBER GEMINI_API_KEY \
            ELEVENLABS_VOICE_ID_EN ELEVENLABS_VOICE_ID_FR; do
  value="${!name:-}"
  if [ -z "$value" ] || [[ "$value" == "<"* ]]; then
    missing+=("$name")
  fi
done
if [ "${WEBRTC_ENABLED:-false}" = "true" ]; then
  for name in TWILIO_TWIML_APP_SID TWILIO_API_KEY_SID TWILIO_API_KEY_SECRET; do
    value="${!name:-}"
    if [ -z "$value" ] || [[ "$value" == "<"* ]]; then
      missing+=("$name")
    fi
  done
fi
[ "${#missing[@]}" -eq 0 ] || fail "fill in ${missing[*]} in $ENV_FILE"
[[ "$TWILIO_ACCOUNT_SID" == AC* ]] || fail "TWILIO_ACCOUNT_SID must start with AC"

mkdir -p "$STATE_DIR/snapshots" "$STATE_DIR/memory"
export SNAPSHOT_DIR="${SNAPSHOT_DIR:-$PWD/$STATE_DIR/snapshots}"
export VOICE_AI_MEMORY_DIR="${VOICE_AI_MEMORY_DIR:-$PWD/$STATE_DIR/memory}"
export VOICE_AI_COST_GUARD_STATE_PATH="${VOICE_AI_COST_GUARD_STATE_PATH:-$PWD/$STATE_DIR/cost_guard_state.json}"
export TWILIO_VALIDATE_SIGNATURES=true

TUNNEL_LOG="$STATE_DIR/tunnel.log"
: > "$TUNNEL_LOG"
pids=()
cleanup() {
  for pid in ${pids[@]+"${pids[@]}"}; do kill "$pid" 2>/dev/null || true; done
}
trap cleanup EXIT
# Ctrl-C at any step stops the whole run, not just the step.
trap 'exit 130' INT
trap 'exit 143' TERM

cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:${PORT}" >"$TUNNEL_LOG" 2>&1 &
pids+=("$!")

url=""
for _ in $(seq 1 60); do
  url="$(grep -Eo 'https://[a-z0-9-]+\.trycloudflare\.com' "$TUNNEL_LOG" | head -n 1 || true)"
  [ -n "$url" ] && break
  sleep 0.5
done
[ -n "$url" ] || fail "the tunnel gave no address in 30 s. See $TUNNEL_LOG"
export PUBLIC_BASE_URL="$url"

if [ "${WEBRTC_ENABLED:-false}" = "true" ]; then
  export WEBRTC_ALLOWED_ORIGINS="${WEBRTC_ALLOWED_ORIGINS:-$url}"
  # cloudflared reaches the app from this machine and appends the caller's address.
  export WEBRTC_TRUSTED_PROXY_CIDRS="${WEBRTC_TRUSTED_PROXY_CIDRS:-127.0.0.1/32,::1/128}"
fi

if [ "${STAGING_UPDATE_TWIML_APP:-0}" = "1" ]; then
  [ -n "${TWILIO_TWIML_APP_SID:-}" ] || fail "STAGING_UPDATE_TWIML_APP=1 needs TWILIO_TWIML_APP_SID"
  # The credentials go to curl on standard input, not on its command line.
  if printf 'user = "%s:%s"\n' "$TWILIO_ACCOUNT_SID" "$TWILIO_AUTH_TOKEN" | curl -fsS --config - \
      -X POST "https://api.twilio.com/2010-04-01/Accounts/${TWILIO_ACCOUNT_SID}/Applications/${TWILIO_TWIML_APP_SID}.json" \
      --data-urlencode "VoiceUrl=${url}/twiml" --data-urlencode "VoiceMethod=POST" >/dev/null; then
    echo "staging: TwiML App now points at ${url}/twiml"
  else
    fail "could not update the TwiML App. Paste the URL below by hand."
  fi
fi

# The log keeps every run, so barge-ins from several sessions add up.
echo "=== staging run $(date -u +%Y-%m-%dT%H:%M:%SZ) ===" >> "$STATE_DIR/captain.log"

echo "staging: fetching the film and weather once"
.venv/bin/python -m voice_ai.worker || echo "staging: the worker failed; /healthz will show warming_up" >&2

cat <<INFO

  Staging Captain at ${url}
  Twilio Console (staging account) -> TwiML Apps -> your app:
    Voice Request URL: ${url}/twiml   (HTTP POST)
  Phone number -> A call comes in: that TwiML App
  Browser calls: ${url}/call   (needs WEBRTC_ENABLED=true and the API key in ${ENV_FILE})
  Speaking-rate report afterwards:
    .venv/bin/python -m voice_ai.speech_timing ${STATE_DIR}/captain.log

  The address changes every run. Ctrl-C stops everything.

INFO

.venv/bin/uvicorn voice_ai.orchestrator.app:create_captain_app --factory \
  --host 127.0.0.1 --port "$PORT" --no-access-log --no-proxy-headers \
  --log-config scripts/staging-logging.json \
  2>&1 | ( trap '' INT; exec tee -a "$STATE_DIR/captain.log" )
