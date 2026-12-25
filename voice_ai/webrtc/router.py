"""Serve the browser phone and guard access to its Twilio tokens."""

from __future__ import annotations

import html
import logging
import os
from collections import deque
from collections.abc import Callable
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network, ip_address, ip_network
from math import ceil
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from voice_ai.app.twiml import call_parameters, call_seconds
from voice_ai.webrtc.membership import MEMBERSHIP_URL
from voice_ai.webrtc.token import sign_voice_token, voice_token_ttl

logger = logging.getLogger(__name__)

_PAGE_PATH = Path(__file__).with_name("page.html")
_NO_STORE = {"Cache-Control": "no-store"}
_REQUEST_LIMIT = 5
_WINDOW_SECONDS = 60
_MAX_ACTIVE_IPS = 4096
_SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
_TURNSTILE_ACTION = "webrtc-call"
# Distinct untrusted peers that sent X-Forwarded-For and were logged, so the log stays short.
_MAX_LOGGED_PEERS = 8


def create_webrtc_router(
    admission_block_reason: Callable[[], str | None], *, max_call_seconds: float
) -> APIRouter:
    router = APIRouter()
    if _setting("WEBRTC_ENABLED").casefold() not in {"1", "true", "yes"}:
        return router

    page = _PAGE_PATH.read_text(encoding="utf-8").replace(
        "__MEMBERSHIP_URL__", html.escape(MEMBERSHIP_URL, quote=True)
    )
    allowed_origins = {
        origin
        for value in _setting("WEBRTC_ALLOWED_ORIGINS").split(",")
        if (origin := value.strip()) and _origin_of(origin) == origin
    }
    turnstile_secret = _setting("TURNSTILE_SECRET_KEY")
    site_key = _setting("TURNSTILE_SITE_KEY")
    deployed = _setting("RENDER") == "true" or _setting("APP_ENV").casefold() == "production"
    allow_unverified = not deployed and _setting("WEBRTC_ALLOW_UNVERIFIED_TURNSTILE") == "1"
    trusted_proxies = _trusted_proxies()
    if deployed and not trusted_proxies:
        logger.warning(
            "WEBRTC_TRUSTED_PROXY_CIDRS is empty: browser callers behind the platform ingress "
            "share one limit of %s token requests a minute",
            _REQUEST_LIMIT,
        )
    # Only behind the platform ingress is the socket peer a proxy, not a caller.
    logged_peers: set[str] | None = set() if deployed and not trusted_proxies else None
    ttl = voice_token_ttl(max_call_seconds)
    attempts: dict[str, deque[float]] = {}
    next_cleanup = 0.0

    @router.get("/call", response_class=HTMLResponse)
    async def call_page() -> HTMLResponse:
        if (turnstile_secret and not site_key) or (not turnstile_secret and not allow_unverified):
            raise HTTPException(503, "Browser calling is unavailable", headers=_NO_STORE)
        widget_key = html.escape(site_key, quote=True) if turnstile_secret else ""
        return HTMLResponse(
            page.replace("__TURNSTILE_SITE_KEY__", widget_key),
            headers=_NO_STORE,
        )

    @router.get("/webrtc/token")
    async def browser_token(request: Request) -> JSONResponse:
        nonlocal next_cleanup
        if admission_block_reason() is not None:
            raise HTTPException(503, "Calls are temporarily unavailable", headers=_NO_STORE)
        if not turnstile_secret and not allow_unverified:
            raise HTTPException(503, "Browser calling is unavailable", headers=_NO_STORE)

        origin = request.headers.get("origin")
        # Same-origin GET fetches commonly omit Origin. The page sends its referrer.
        if origin is None and request.headers.get("sec-fetch-site") == "same-origin":
            origin = _origin_of(request.headers.get("referer", ""))
        if origin is None or origin not in allowed_origins:
            raise HTTPException(403, "Origin is not allowed", headers=_NO_STORE)

        client_ip = _client_ip(request, trusted_proxies, logged_peers)
        now = monotonic()
        cutoff = now - _WINDOW_SECONDS
        if now >= next_cleanup:
            for expired_ip in [ip for ip, times in attempts.items() if times[-1] <= cutoff]:
                del attempts[expired_ip]
            next_cleanup = now + _WINDOW_SECONDS
        if client_ip not in attempts and len(attempts) >= _MAX_ACTIVE_IPS:
            headers = {**_NO_STORE, "Retry-After": str(ceil(next_cleanup - now))}
            raise HTTPException(429, "Too many call requests", headers=headers)
        times = attempts.setdefault(client_ip, deque())
        while times and times[0] <= cutoff:
            times.popleft()
        if len(times) >= _REQUEST_LIMIT:
            headers = {**_NO_STORE, "Retry-After": str(ceil(times[0] - cutoff))}
            raise HTTPException(429, "Too many call requests", headers=headers)
        times.append(now)

        if turnstile_secret:
            await _verify_turnstile(request, turnstile_secret, client_ip, origin)
            if admission_block_reason() is not None:
                raise HTTPException(503, "Calls are temporarily unavailable", headers=_NO_STORE)

        try:
            token = sign_voice_token(
                account_sid=_setting("TWILIO_ACCOUNT_SID"),
                key_sid=_setting("TWILIO_API_KEY_SID"),
                secret=_setting("TWILIO_API_KEY_SECRET"),
                app_sid=_setting("TWILIO_TWIML_APP_SID"),
                ttl_seconds=ttl,
            )
        except ValueError as exc:
            logger.warning("Browser token unavailable: %s", exc)
            raise HTTPException(503, "Browser calling is unavailable", headers=_NO_STORE) from None
        # The page counts down from this, so it must be the limit /ws enforces.
        preferences = call_parameters(request.query_params)
        body = {
            "token": token,
            "max_call_seconds": call_seconds(preferences, max_call_seconds),
        }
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


def _trusted_proxies() -> tuple[IPv4Network | IPv6Network, ...]:
    try:
        return tuple(
            ip_network(entry.strip())
            for entry in _setting("WEBRTC_TRUSTED_PROXY_CIDRS").split(",")
            if entry.strip()
        )
    except ValueError:
        logger.warning("Invalid WEBRTC_TRUSTED_PROXY_CIDRS; using socket peers")
        return ()


def _client_ip(
    request: Request,
    trusted_proxies: tuple[IPv4Network | IPv6Network, ...],
    logged_peers: set[str] | None = None,
) -> str:
    try:
        peer = _normalized_ip(request.client.host if request.client else "")
    except ValueError:
        raise HTTPException(400, "Client address is unavailable", headers=_NO_STORE) from None
    forwarded = [
        entry.strip()
        for header in request.headers.getlist("x-forwarded-for")
        for entry in header.split(",")
    ]
    if not forwarded:
        return str(peer)
    if not _is_trusted(peer, trusted_proxies):
        if (
            logged_peers is not None
            and len(logged_peers) < _MAX_LOGGED_PEERS
            and str(peer) not in logged_peers
        ):
            logged_peers.add(str(peer))
            # The peer is the proxy in front of the app, not the caller.
            logger.warning(
                "browser token request with X-Forwarded-For from untrusted peer %s; "
                "if this is the platform ingress, add it to WEBRTC_TRUSTED_PROXY_CIDRS",
                peer,
            )
        return str(peer)
    # Each trusted hop appends the address it received from. Walk back from the
    # right past trusted hops; the first other address is the caller.
    for entry in reversed(forwarded):
        try:
            address = _normalized_ip(entry)
        except ValueError:
            return str(peer)
        if not _is_trusted(address, trusted_proxies):
            return str(address)
    return str(peer)


def _is_trusted(
    address: IPv4Address | IPv6Address,
    trusted_proxies: tuple[IPv4Network | IPv6Network, ...],
) -> bool:
    return any(address in network for network in trusted_proxies)


def _normalized_ip(value: str) -> IPv4Address | IPv6Address:
    address = ip_address(value)
    if isinstance(address, IPv6Address):
        if address.scope_id is not None:
            raise ValueError("Scoped client addresses are unsupported")
        return address.ipv4_mapped or address
    return address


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
