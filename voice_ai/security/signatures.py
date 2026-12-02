"""Validate Twilio webhooks with HMAC-SHA1.

Twilio signs the public URL, then the sorted form fields, with the auth token
as the HMAC-SHA1 key (RFC 2104) and base64-encodes the digest. A JSON webhook
puts the SHA-256 hex digest of the raw body in the ``bodySHA256`` query
parameter and signs that URL alone.

``TWILIO_VALIDATE_SIGNATURES`` turns the check on or off. When the variable is
unset, the check is on if ``APP_ENV`` is ``production`` and off otherwise.
An enabled check rejects HTTP 403 when the token is unset, the
``X-Twilio-Signature`` header is missing, or the digest does not match.
The token, the signature, and the body are not logged.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
from collections.abc import Mapping, Sequence

from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from voice_ai.security.pii import install_contact_scrubber

logger = logging.getLogger("voice_ai.security.signatures")
install_contact_scrubber(logger)

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})
_MAX_BODY = 1_048_576
_DEFAULT_PATHS = ("/twiml",)


def signatures_required() -> bool:
    """Return whether this process must validate ``X-Twilio-Signature``.

    An explicit ``TWILIO_VALIDATE_SIGNATURES`` value wins. Unrecognized values
    fail closed. When the variable is unset, ``APP_ENV=production`` fails closed
    and every other environment leaves the check off for local runs and tests.
    """
    raw = os.environ.get("TWILIO_VALIDATE_SIGNATURES")
    if raw is not None and raw.strip() != "":
        value = raw.strip().casefold()
        if value in _FALSE:
            return False
        if value in _TRUE:
            return True
        return True
    return os.environ.get("APP_ENV", "").strip().casefold() == "production"


def compute_signature(
    auth_token: str,
    url: str,
    params: Mapping[str, str | Sequence[object]] | None = None,
) -> str:
    """Return the base64 HMAC-SHA1 digest Twilio would send for this request."""
    payload = url
    if params:
        normalized = {str(key): value for key, value in params.items()}
        for name in sorted(normalized):
            for item in _param_values(normalized[name]):
                payload += name + item
    digest = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def signature_is_valid(
    auth_token: str,
    url: str,
    params: Mapping[str, str | Sequence[object]] | None,
    signature: str | None,
) -> bool:
    """Compare ``signature`` with the expected digest. Neither input is logged."""
    if not auth_token or not signature:
        return False
    expected = compute_signature(auth_token, url, params)
    return _same(expected, signature.strip())


def signed_webhook_url(request: Request) -> str:
    """Return the public URL Twilio signed.

    ``PUBLIC_BASE_URL`` replaces the socket URL so a proxy cannot change the
    signed string. Trailing slashes on the base are removed.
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


async def require_twilio_signature(request: Request) -> None:
    """FastAPI dependency. Does nothing when validation is off."""
    reason = await rejection_reason(request)
    if reason is None:
        return
    _log_rejection(reason)
    raise HTTPException(status_code=403, detail="Forbidden")


async def rejection_reason(request: Request) -> str | None:
    """Return a fixed reason code, or ``None`` when the request may proceed."""
    if not signatures_required():
        return None
    token = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    if not token:
        return "token_unset"
    header = request.headers.get("x-twilio-signature")
    if header is None or header.strip() == "":
        return "signature_missing"
    body = await request.body()
    if len(body) > _MAX_BODY:
        return "body_too_large"
    if _digest_matches(token, signed_webhook_url(request), body, request.headers.get("content-type", ""), header):
        return None
    return "signature_invalid"


class TwilioSignatureMiddleware:
    """ASGI middleware that applies :func:`rejection_reason` to selected paths.

    The body is buffered only when the check is on, then replayed to the
    application. Paths outside ``protected_paths`` are forwarded untouched,
    which keeps a health check available while webhooks fail closed.
    """

    def __init__(
        self,
        app: object,
        *,
        protected_paths: Sequence[str] = _DEFAULT_PATHS,
        methods: Sequence[str] = ("POST",),
    ) -> None:
        self.app = app
        self._paths = tuple(_normalize_path(path) for path in protected_paths)
        self._methods = frozenset(method.upper() for method in methods)

    async def __call__(self, scope: dict, receive: object, send: object) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)  # type: ignore[misc]
            return
        method = str(scope.get("method", "")).upper()
        path = str(scope.get("path", ""))
        if method not in self._methods or not _path_is_protected(path, self._paths):
            await self.app(scope, receive, send)  # type: ignore[misc]
            return
        if not signatures_required():
            await self.app(scope, receive, send)  # type: ignore[misc]
            return

        body, failed = await _read_body(receive)
        if failed:
            _log_rejection("unreadable_request")
            await _forbidden(scope, send)
            return
        request = Request(scope, _one_shot(body))
        try:
            reason = await rejection_reason(request)
        except Exception:  # noqa: BLE001 - a webhook we cannot validate fails closed
            _log_rejection("unreadable_request")
            await _forbidden(scope, send)
            return
        if reason is not None:
            _log_rejection(reason)
            await _forbidden(scope, send)
            return
        await self.app(scope, _replay(body, receive), send)  # type: ignore[misc]


def _param_values(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return sorted(str(item) for item in value)
    return [str(value)]


def _digest_matches(token: str, url: str, body: bytes, content_type: str, signature: str) -> bool:
    from urllib.parse import parse_qsl, urlsplit

    query = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
    body_hash = query.get("bodySHA256")
    media = content_type.split(";", 1)[0].strip().casefold()
    if body_hash is not None or media == "application/json":
        if not body_hash or not _sha256_matches(body, body_hash):
            return False
        return signature_is_valid(token, url, None, signature)
    if media not in {"", "application/x-www-form-urlencoded"}:
        return False
    try:
        text = body.decode("utf-8")
    except UnicodeError:
        return False
    return signature_is_valid(token, url, _form_params(text), signature)


def _form_params(text: str) -> dict[str, str | list[str]]:
    from urllib.parse import parse_qsl

    grouped: dict[str, list[str]] = {}
    for key, value in parse_qsl(text, keep_blank_values=True):
        grouped.setdefault(key, []).append(value)
    return {key: values[0] if len(values) == 1 else values for key, values in grouped.items()}


def _sha256_matches(body: bytes, presented: str) -> bool:
    if len(presented) != 64:
        return False
    try:
        bytes.fromhex(presented)
    except ValueError:
        return False
    digest = hashlib.sha256(body).hexdigest()
    return _same(digest, presented.lower())


def _same(left: str, right: str) -> bool:
    try:
        return hmac.compare_digest(left, right)
    except (TypeError, ValueError):
        return False


def _normalize_path(path: str) -> str:
    if not isinstance(path, str) or path.strip() == "":
        raise ValueError("protected path must be a non-empty string")
    candidate = path if path.startswith("/") else f"/{path}"
    if len(candidate) > 1:
        candidate = candidate.rstrip("/")
    return candidate


def _path_is_protected(path: str, protected: tuple[str, ...]) -> bool:
    try:
        candidate = _normalize_path(path or "/")
    except ValueError:
        return False
    return any(candidate == item or candidate.startswith(f"{item}/") for item in protected)


async def _read_body(receive: object) -> tuple[bytes, bool]:
    chunks = bytearray()
    while True:
        message = await receive()  # type: ignore[operator]
        if message["type"] == "http.disconnect":
            return b"", True
        if message["type"] != "http.request":
            return b"", True
        chunk = message.get("body", b"")
        if len(chunks) + len(chunk) > _MAX_BODY:
            return b"", True
        chunks.extend(chunk)
        if not message.get("more_body", False):
            return bytes(chunks), False


def _one_shot(body: bytes):
    sent = False

    async def receive() -> dict[str, object]:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return receive


def _replay(body: bytes, receive: object):
    sent = False

    async def replay() -> dict[str, object]:
        nonlocal sent
        if sent:
            return await receive()  # type: ignore[operator]
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return replay


def _log_rejection(reason: str) -> None:
    logger.warning("twilio signature rejected: %s", reason)


async def _forbidden(scope: dict, send: object) -> None:
    response = JSONResponse({"detail": "Forbidden"}, status_code=403)
    await response(scope, _one_shot(b""), send)
