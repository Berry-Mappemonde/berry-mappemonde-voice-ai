"""Sign outgoing-only Twilio Voice SDK tokens locally."""

from __future__ import annotations

import base64
import hmac
import json
import re
import time
from uuid import uuid4

from voice_ai.app.twiml import call_seconds

_MAX_TOKEN_TTL_SECONDS = 1200
_CONNECTION_MARGIN_SECONDS = 120


def voice_token_ttl(baseline: float) -> int:
    # One outgoing grant can start any supported story, regardless of the
    # selection on the token request. Cover the longest call plus setup time.
    longest = call_seconds({"duration": "integral"}, baseline)
    return min(_MAX_TOKEN_TTL_SECONDS, longest + _CONNECTION_MARGIN_SECONDS)


def sign_voice_token(
    *, account_sid: str, key_sid: str, secret: str, app_sid: str, ttl_seconds: int
) -> str:
    """Return a Twilio Access Token for one random browser identity."""
    for sid, prefix in ((account_sid, "AC"), (key_sid, "SK"), (app_sid, "AP")):
        if not re.fullmatch(prefix + r"[0-9a-fA-F]{32}", sid):
            raise ValueError(f"Invalid Twilio {prefix} SID")
    if not secret:
        raise ValueError("Twilio API key secret is required")

    identity = f"web_{uuid4().hex}"
    now = int(time.time())
    header = {"typ": "JWT", "alg": "HS256", "cty": "twilio-fpa;v=1"}
    payload = {
        "jti": f"{key_sid}-{identity}",
        "iss": key_sid,
        "sub": account_sid,
        "iat": now,
        "exp": now + ttl_seconds,
        "grants": {
            "identity": identity,
            "voice": {"outgoing": {"application_sid": app_sid}},
        },
    }
    unsigned = b".".join(
        _base64url(json.dumps(part, separators=(",", ":")).encode()) for part in (header, payload)
    )
    signature = hmac.digest(secret.encode(), unsigned, "sha256")
    return (unsigned + b"." + _base64url(signature)).decode("ascii")


def _base64url(value: bytes) -> bytes:
    return base64.urlsafe_b64encode(value).rstrip(b"=")
