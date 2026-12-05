"""Serve the browser phone and guard access to its Twilio tokens."""

from __future__ import annotations

import html
import logging
import os
from collections.abc import Callable
from ipaddress import ip_address
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from voice_ai.webrtc.token import sign_voice_token

logger = logging.getLogger(__name__)

_PAGE_PATH = Path(__file__).with_name("page.html")
_NO_STORE = {"Cache-Control": "no-store"}
_REQUEST_LIMIT = 5
_WINDOW_SECONDS = 60
_MAX_ACTIVE_IPS = 4096
_SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
_TURNSTILE_ACTION = "webrtc-call"


def create_webrtc_router(
    call_block_reason: Callable[[], str | None], *, max_call_seconds: float
) -> APIRouter:
    router = APIRouter()
    if _setting("WEBRTC_ENABLED").casefold() not in {"1", "true", "yes"}:
        return router

    page = _PAGE_PATH.read_text(encoding="utf-8")
    allowed_origins = {
        origin
        for value in _setting("WEBRTC_ALLOWED_ORIGINS").split(",")
        if (origin := value.strip()) and _origin_of(origin) == origin
    }
    turnstile_secret = _setting("TURNSTILE_SECRET")
    site_key = _setting("TURNSTILE_SITE_KEY") if turnstile_secret else ""
    attempts: dict[str, int] = {}
    window = -1

    @router.get("/call", response_class=HTMLResponse)
    async def call_page() -> HTMLResponse:
        if turnstile_secret and not site_key:
            raise HTTPException(503, "Browser calling is unavailable", headers=_NO_STORE)
        return HTMLResponse(
            page.replace("__TURNSTILE_SITE_KEY__", html.escape(site_key, quote=True)),
            headers=_NO_STORE,
        )

    @router.get("/webrtc/token")
    async def browser_token(request: Request) -> JSONResponse:
        nonlocal window
        if call_block_reason() is not None:
            raise HTTPException(503, "Calls are temporarily unavailable", headers=_NO_STORE)

        origin = request.headers.get("origin")
        # Same-origin GET fetches commonly omit Origin. The page sends its referrer.
        if origin is None and request.headers.get("sec-fetch-site") == "same-origin":
            origin = _origin_of(request.headers.get("referer", ""))
        if origin is None or origin not in allowed_origins:
            raise HTTPException(403, "Origin is not allowed", headers=_NO_STORE)

        client_ip = _client_ip(request)
        now = int(monotonic())
        current_window, elapsed = divmod(now, _WINDOW_SECONDS)
        if current_window != window:
            attempts.clear()
            window = current_window
        count = attempts.get(client_ip, 0)
        if count >= _REQUEST_LIMIT or (not count and len(attempts) >= _MAX_ACTIVE_IPS):
            headers = {**_NO_STORE, "Retry-After": str(_WINDOW_SECONDS - elapsed)}
            raise HTTPException(429, "Too many call requests", headers=headers)
        attempts[client_ip] = count + 1

        if turnstile_secret:
            await _verify_turnstile(request, turnstile_secret, client_ip, origin)
            if call_block_reason() is not None:
                raise HTTPException(503, "Calls are temporarily unavailable", headers=_NO_STORE)

        try:
            token = sign_voice_token(
                account_sid=_setting("TWILIO_ACCOUNT_SID"),
                key_sid=_setting("TWILIO_API_KEY_SID"),
                secret=_setting("TWILIO_API_KEY_SECRET"),
                app_sid=_setting("TWILIO_TWIML_APP_SID"),
            )
        except ValueError as exc:
            logger.warning("Browser token unavailable: %s", exc)
            raise HTTPException(503, "Browser calling is unavailable", headers=_NO_STORE) from None
        # The page counts down from this, so it must be the limit /ws enforces.
        body = {"token": token, "max_call_seconds": int(max_call_seconds)}
        return JSONResponse(body, headers=_NO_STORE)

    return router


def _setting(name: str) -> str:
    return os.environ.get(name, "").strip()


def _origin_of(url: str) -> str | None:
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"https", "http"} and parsed.hostname and parsed.username is None:
            return f"{parsed.scheme}://{parsed.netloc}"
    except ValueError:
        pass
    return None


def _client_ip(request: Request) -> str:
    forwarded = request.headers.getlist("x-forwarded-for")
    if forwarded:
        # Render appends the client address at the public ingress. Earlier entries
        # can come from the caller and cannot be used as rate-limit keys.
        host = forwarded[-1].rsplit(",", 1)[-1].strip()
    else:
        host = request.client.host if request.client else ""
    try:
        return str(ip_address(host))
    except ValueError:
        raise HTTPException(400, "Client address is unavailable", headers=_NO_STORE) from None


async def _verify_turnstile(request: Request, secret: str, client_ip: str, origin: str) -> None:
    challenge = request.headers.get("x-turnstile-token", "")
    if not challenge or len(challenge) > 2048:
        raise HTTPException(403, "Turnstile verification is required", headers=_NO_STORE)
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(
                _SITEVERIFY_URL,
                data={"secret": secret, "response": challenge, "remoteip": client_ip},
            )
            response.raise_for_status()
            result = response.json()
    except (httpx.HTTPError, ValueError):
        logger.warning("Turnstile Siteverify is unavailable")
        raise HTTPException(
            503, "Turnstile verification is unavailable", headers=_NO_STORE
        ) from None

    if not (
        isinstance(result, dict)
        and result.get("success") is True
        and result.get("action") == _TURNSTILE_ACTION
        and result.get("hostname") == urlsplit(origin).hostname
    ):
        raise HTTPException(403, "Turnstile verification failed", headers=_NO_STORE)
