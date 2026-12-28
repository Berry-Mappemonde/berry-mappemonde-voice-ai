"""Validate Twilio webhook signatures with the standard library.

Twilio signs ``application/x-www-form-urlencoded`` webhooks with HMAC-SHA1 over
the public URL plus the sorted form fields, using ``TWILIO_AUTH_TOKEN`` as the
key. This module never logs the token, the signature, or the form body.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
from collections.abc import Mapping, Sequence
from typing import Any

from starlette.requests import Request

logger = logging.getLogger(__name__)

_TOKEN_QUERY = re.compile(r"([?&]token=)[^&\s\"']+")
# The whole query of a call socket, however the token's name is written.
_SOCKET_QUERY = re.compile(r"(^/ws/?\?).+", re.DOTALL)
# 13 to 19 digits, spaces or hyphens allowed. A card-like run is not a secret
# we store, and it must not reach a log line.
_CARD_RUN = re.compile(r"(?<!\d)(?:\d[ \t\u00a0\u202f-]?){13,19}(?!\d)")


def mask_card_runs(text: str) -> str:
    """Replace card-like digit runs. Non-strings are returned unchanged."""
    if not isinstance(text, str) or not text:
        return text
    return _CARD_RUN.sub("[redacted]", text)


def redact_secrets(text: str) -> str:
    """Remove per-call tokens and card-like digit runs before a string is logged."""
    text = _SOCKET_QUERY.sub(r"\1redacted", text)
    return mask_card_runs(_TOKEN_QUERY.sub(r"\1redacted", text))


class SecretRedactionFilter(logging.Filter):
    """Redact per-call tokens that reach a ``voice_ai`` or uvicorn logger."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if isinstance(record.args, tuple):
            if record.args and str(record.args[0]).lower() == "x-twilio-signature":
                record.args = (record.args[0], *("redacted" for _ in record.args[1:]))
            record.args = tuple(
                redact_secrets(arg) if isinstance(arg, str) else arg for arg in record.args
            )
        return True


def install_secret_redaction(target: logging.Logger) -> None:
    if any(isinstance(item, SecretRedactionFilter) for item in target.filters):
        return
    target.addFilter(SecretRedactionFilter())


install_secret_redaction(logger)


def signed_url_for_request(request: Request) -> str:
    """Return the public URL Twilio signed.

    ``PUBLIC_BASE_URL`` wins over the socket URL so a proxy hop cannot change
    the string that is compared. A trailing slash on the base is ignored.
    """
    configured = os.environ.get("PUBLIC_BASE_URL", "").strip()
    if not configured:
        return str(request.url)
    base = configured.rstrip("/")
    if "://" not in base:
        base = f"https://{base}"
    path = request.url.path or "/"
    url = f"{base}{path}"
    if request.url.query:
        url = f"{url}?{request.url.query}"
    return url


def _param_pairs(name: str, value: str | Sequence[Any]) -> list[tuple[str, str]]:
    if isinstance(value, str):
        return [(name, value)]
    return [(name, str(item)) for item in sorted(str(item) for item in value)]


def compute_signature(
    auth_token: str,
    url: str,
    params: Mapping[str, str | Sequence[Any]] | None = None,
) -> str:
    """Return the base64 HMAC-SHA1 signature Twilio would send for this request."""
    payload = url
    if params:
        for name in sorted(str(key) for key in params):
            for key, value in _param_pairs(name, params[name]):
                payload += key + value
    digest = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def signature_is_valid(
    auth_token: str,
    url: str,
    params: Mapping[str, str | Sequence[Any]] | None,
    signature: str | None,
) -> bool:
    """Compare ``signature`` with the expected HMAC without leaking which check failed."""
    if not auth_token or not signature:
        return False
    expected = compute_signature(auth_token, url, params)
    return hmac.compare_digest(expected, signature)
