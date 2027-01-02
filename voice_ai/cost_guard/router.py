"""FastAPI routes for the usage-trigger kill switch.

``POST /twilio/usage-trigger`` checks ``X-Twilio-Signature`` and may latch
the shut-off. ``GET /health/cost-guard`` reports the four public fields.
Neither route places a call or opens a socket.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import NoReturn
from urllib.parse import parse_qsl

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import JSONResponse, Response
from starlette.requests import Request

from voice_ai.app.signatures import (
    install_secret_redaction,
    signature_is_valid,
    signed_url_for_request,
)
from voice_ai.cost_guard.config import (
    AUTH_TOKEN_ENV,
    HEALTH_PATH,
    PUBLIC_BASE_URL_ENV,
    USAGE_TRIGGER_PATH,
)
from voice_ai.cost_guard.errors import CostGuardStateError, TwiMLError, UsagePayloadError
from voice_ai.cost_guard.store import KillSwitchStore
from voice_ai.cost_guard.twiml import render_active_twiml
from voice_ai.cost_guard.usage import apply_usage_trigger

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

_MAX_BODY_BYTES = 16_384
_MAX_FIELDS = 32
_MAX_FIELD_CHARS = 256
_NO_STORE = {"Cache-Control": "no-store"}


def build_router(store: KillSwitchStore | None) -> APIRouter:
    """Return the usage-trigger and health routes, with 503 if the cap is unset."""
    router = APIRouter()

    @router.post(USAGE_TRIGGER_PATH)
    async def usage_trigger(request: Request) -> Response:
        params = await _authorized_form(request)
        if store is None:
            raise HTTPException(status_code=503, detail="Unavailable")
        try:
            # In a thread: the record goes to disk, and calls share this event loop.
            state = await asyncio.to_thread(apply_usage_trigger, store, params)
        except UsagePayloadError:
            logger.warning("rejected usage trigger payload")
            raise HTTPException(status_code=400, detail="Bad Request") from None
        except CostGuardStateError:
            logger.warning("cost guard state is unreadable")
            raise HTTPException(status_code=503, detail="Unavailable") from None
        if not state.active:
            return JSONResponse(state.as_dict(), headers=_NO_STORE)
        try:
            xml = render_active_twiml(state)
        except TwiMLError:
            logger.warning("unavailable reply was refused")
            raise HTTPException(status_code=503, detail="Unavailable") from None
        return Response(content=xml, media_type="text/xml", headers=_NO_STORE)

    @router.get(HEALTH_PATH)
    def health_cost_guard() -> JSONResponse:
        if store is None:
            raise HTTPException(status_code=503, detail="Unavailable")
        try:
            payload = store.status().as_dict()
        except CostGuardStateError:
            logger.warning("cost guard state is unreadable")
            raise HTTPException(status_code=503, detail="Unavailable") from None
        return JSONResponse(payload, headers=_NO_STORE)

    return router


def create_cost_guard_app(store: KillSwitchStore | None = None) -> FastAPI:
    """Build a standalone app. Tests pass a store and do not open a socket."""
    bound = store if store is not None else KillSwitchStore.from_env()
    application = FastAPI(
        title="Berry-Mappemonde cost guard",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
    )
    application.state.kill_switch = bound
    application.include_router(build_router(bound))
    return application


async def _authorized_form(request: Request) -> dict[str, str]:
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > _MAX_BODY_BYTES:
        _reject()
    media = request.headers.get("content-type", "")
    mime = media.split(";", 1)[0].strip().lower()
    if mime != "application/x-www-form-urlencoded":
        _reject()
    body = await request.body()
    if not isinstance(body, bytes):
        _reject()
    try:
        params = _form_params(body)
    except ValueError:
        _reject()
    if not _signature_ok(request, params):
        _reject()
    return params


def _signature_ok(request: Request, params: dict[str, str]) -> bool:
    token = os.environ.get(AUTH_TOKEN_ENV, "").strip()
    if not os.environ.get(PUBLIC_BASE_URL_ENV, "").strip():
        return False
    url = signed_url_for_request(request)
    signature = request.headers.get("x-twilio-signature")
    try:
        return signature_is_valid(token, url, params, signature)
    except (TypeError, ValueError):
        return False


def _form_params(body: bytes) -> dict[str, str]:
    if len(body) > _MAX_BODY_BYTES:
        raise ValueError("body too large")
    text = body.decode("utf-8")
    grouped: dict[str, list[str]] = {}
    for key, value in parse_qsl(
        text,
        keep_blank_values=True,
        max_num_fields=_MAX_FIELDS,
    ):
        if len(key) > _MAX_FIELD_CHARS or len(value) > _MAX_FIELD_CHARS:
            raise ValueError("field too large")
        grouped.setdefault(key, []).append(value)
    params: dict[str, str] = {}
    for key, values in grouped.items():
        if len(values) != 1:
            raise ValueError("duplicate field")
        params[key] = values[0]
    return params


def _reject() -> NoReturn:
    logger.warning("rejected usage trigger")
    raise HTTPException(status_code=403, detail="Forbidden")
