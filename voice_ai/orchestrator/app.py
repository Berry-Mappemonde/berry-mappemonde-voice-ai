"""FastAPI voice plane for the unified Captain.

``GET /healthz`` reports snapshot freshness and no secrets.
``GET /events`` and ``WebSocket /events`` stream map-sync events.
``GET /events?once=true`` sends the events already published and then closes.
``POST /twiml`` and ``WebSocket /ws`` are Conversation Relay.

Run with ``uvicorn voice_ai.orchestrator.app:create_captain_app --factory
--host 0.0.0.0 --port ${PORT:-8000} --no-access-log --no-proxy-headers``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import os
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from urllib.parse import parse_qsl

from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.requests import Request
from starlette.websockets import WebSocketDisconnect, WebSocketDisconnected

from voice_ai.actions.callback_notes import CallbackNotes
from voice_ai.actions.sms import sms_sender_from_env
from voice_ai.app.llm import LLMProvider
from voice_ai.app.relay import CallTokenStore
from voice_ai.app.signatures import (
    install_secret_redaction,
    signature_is_valid,
    signed_url_for_request,
)
from voice_ai.app.twiml import (
    CREW_DIAL_RESULT_ACTION,
    CREW_TRANSFER_ACTION,
    build_captain_twiml,
    build_crew_dial_twiml,
    build_crew_hangup_twiml,
    call_parameters_from_request,
    captain_twiml_problems,
    conversation_relay_websocket_url,
)
from voice_ai.cost_guard import KillSwitchStore, build_router, unavailable_twiml
from voice_ai.cost_guard.config import DEFAULT_CALL_FLOOR_SECONDS, STATE_PATH_ENV
from voice_ai.cost_guard.errors import CostGuardConfigError, CostGuardStateError, TwiMLError
from voice_ai.cost_guard.twiml import CREW_DIAL_NUMBER_ENV, configured_crew_dial_number
from voice_ai.cost_guard.usage import CallUsage
from voice_ai.llm import build_llm_from_env
from voice_ai.narration import encode_sse, encode_websocket
from voice_ai.narration.bus import SessionEventBusManager
from voice_ai.offline_pack import OfflineKnowledgeRetriever
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.orchestrator.relay import (
    CREW_TRANSFER_REASON,
    CrewTransfer,
    RelayReconnect,
    finish_crew_transfer,
    handle_captain_relay,
)
from voice_ai.ui_assets import mount_ui_assets
from voice_ai.webrtc.router import create_webrtc_router

logger = logging.getLogger(__name__)
install_secret_redaction(logger)
# uvicorn logs the address of each /ws socket here, token included, and
# --no-access-log does not stop it.
install_secret_redaction(logging.getLogger("uvicorn.error"))

_DEFAULT_MAX_CALL_SECONDS = DEFAULT_CALL_FLOOR_SECONDS
_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes"})
# A deletion waits up to 3 seconds for a text being sent, then up to 3 seconds
# for a callback note. Twilio gives up on a webhook after 15 seconds.
_FORGET_REPLY_WAIT_S = 8.0


def create_captain_app(
    *,
    orchestrator: CaptainOrchestrator | None = None,
    llm: LLMProvider | None = None,
    snapshot_dir: str | Path | None = None,
    tokens: CallTokenStore | None = None,
    enable_demo_ui: bool | None = None,
    cost_guard: KillSwitchStore | None = None,
    call_usage: CallUsage | None = None,
) -> FastAPI:
    """Build the Captain app. Tests pass an orchestrator and never open the network.

    ``enable_demo_ui`` mounts ``/demo`` on a separate fake-model captain.
    ``None`` reads ``VOICE_AI_ENABLE_DEMO_UI`` (default off). The phone routes
    keep the captain built here, including its provider and caller salt.
    Free questions on that captain are grounded with the local BM25 pack.
    """

    max_call_seconds = _max_call_seconds()
    if cost_guard is None:
        cost_guard = _configured_cost_guard()
    if call_usage is None:
        try:
            call_usage = CallUsage.from_env()
        except CostGuardConfigError as exc:
            logger.warning("call usage configuration is unusable (%s)", exc)
    call_block_reason = partial(_call_block_reason, cost_guard)

    def admission_block_reason() -> str | None:
        reason = call_block_reason()
        if reason is not None:
            return reason
        if call_usage is None:
            return "call usage is unconfigured"
        return call_usage.admission_block_reason()

    _log_twiml_problems()
    crew_dial_enabled = configured_crew_dial_number() is not None
    if not crew_dial_enabled and os.environ.get(CREW_DIAL_NUMBER_ENV):
        logger.warning("%s must be E.164; crew calls will not be transferred", CREW_DIAL_NUMBER_ENV)

    if orchestrator is None:
        provider = llm if llm is not None else build_llm_from_env()
        orchestrator = CaptainOrchestrator(
            snapshot_dir=snapshot_dir,
            llm=provider,
            sms=sms_sender_from_env(),
            notes=CallbackNotes.from_env(),
            retriever=OfflineKnowledgeRetriever(),
            ground_prompts=True,
        )
    captain = orchestrator
    crew_transfers: dict[str, CrewTransfer] = {}
    finish_transfer = partial(finish_crew_transfer, crew_transfers)
    session_buses = SessionEventBusManager()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if cost_guard is not None:
            cost_guard.start_watching()
        yield
        if cost_guard is not None:
            cost_guard.stop_watching()
        for call_sid in list(crew_transfers):
            finish_transfer(call_sid)
        for call in list(application.state.calls):
            await call.aclose()
        await captain.notes.wait()
        demo = getattr(application.state, "demo_orchestrator", None)
        if demo is not None:
            await demo.aclose()
        await application.state.orchestrator.aclose()
        session_buses.close()

    application = FastAPI(title="Berry-Mappemonde Voice AI", lifespan=lifespan)
    application.state.orchestrator = captain
    application.state.calls = []  # list of forked CaptainOrchestrator only (no main captain)
    application.state._calls_by_session = {}  # session_id -> CaptainOrchestrator
    application.state.tokens = tokens if tokens is not None else CallTokenStore()
    application.state.demo_orchestrator = None
    application.state.session_buses = session_buses
    reconnects: dict[str, RelayReconnect] = {}
    application.include_router(build_router(cost_guard))
    application.include_router(
        create_webrtc_router(admission_block_reason, max_call_seconds=max_call_seconds)
    )
    mount_ui_assets(application)
    if demo_ui_requested(enable_demo_ui):
        _mount_isolated_demo(application)

    @application.get("/healthz")
    def healthz() -> JSONResponse:
        report = captain.health()
        return JSONResponse(report, status_code=200 if report["status"] == "ok" else 503)

    @application.get("/events")
    async def events(session_id: str | None = None, once: bool = False) -> StreamingResponse:
        """Stream narration events for a specific session.

        If ``session_id`` is provided, stream from that session's bus.
        If omitted, stream from the main captain's bus (backward compatibility).
        The special value "demo" streams from the demo orchestrator's bus.
        """
        # Resolve the target bus
        if session_id == "demo":
            demo = getattr(application.state, "demo_orchestrator", None)
            if demo is None:
                raise HTTPException(status_code=404, detail="demo orchestrator not mounted")
            target_bus = demo.bus
            recent_events = demo.recent_events
        elif session_id is not None:
            call = application.state._calls_by_session.get(session_id)
            if call is None:
                raise HTTPException(status_code=404, detail="session not found")
            target_bus = call.bus
            recent_events = call.recent_events
        else:
            # Backward compatibility: main captain's bus
            target_bus = captain.bus
            recent_events = captain.recent_events

        async def frames() -> AsyncIterator[str]:
            for event in recent_events:
                yield encode_sse(event)
            if once:
                return
            try:
                queue = target_bus.subscribe()
            except RuntimeError:
                # The call has already ended: what it published was sent above.
                return
            try:
                while True:
                    event = await queue.get()
                    if event is None:
                        return
                    yield encode_sse(event)
            finally:
                target_bus.unsubscribe(queue)

        return StreamingResponse(
            frames(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @application.websocket("/events")
    async def events_ws(websocket: WebSocket, session_id: str | None = None) -> None:
        await websocket.accept()
        # Resolve the target bus (same logic as SSE endpoint)
        if session_id == "demo":
            demo = getattr(application.state, "demo_orchestrator", None)
            if demo is None:
                await _close_events_socket(websocket, code=1008)
                return
            target_bus = demo.bus
            recent_events = demo.recent_events
        elif session_id is not None:
            call = application.state._calls_by_session.get(session_id)
            if call is None:
                await _close_events_socket(websocket, code=1008)
                return
            target_bus = call.bus
            recent_events = call.recent_events
        else:
            target_bus = captain.bus
            recent_events = captain.recent_events

        try:
            for event in recent_events:
                await websocket.send_text(encode_websocket(event))
        except (WebSocketDisconnect, RuntimeError):
            return
        try:
            queue = target_bus.subscribe()
        except RuntimeError:
            # The call has already ended: what it published was sent above.
            await _close_events_socket(websocket)
            return
        try:
            await _pump_events(websocket, queue)
        finally:
            target_bus.unsubscribe(queue)
        # The bus ended (the call hung up) or the viewer left. Say goodbye either way.
        await _close_events_socket(websocket)

    @application.api_route("/twiml", methods=["GET", "POST"])
    async def twiml_endpoint(request: Request) -> Response:
        form = await _require_twilio_signature(request)
        reason = admission_block_reason()
        if reason is not None:
            logger.warning("inbound call refused: %s", reason)
            return Response(content=unavailable_twiml(), media_type="text/xml")
        preferences = await call_parameters_from_request(request)
        token = application.state.tokens.issue()
        try:
            websocket_url = conversation_relay_websocket_url(request, token)
            caller = form.get("From", request.query_params.get("From", ""))
            called = form.get("To", request.query_params.get("To", ""))
            xml = build_captain_twiml(
                websocket_url=websocket_url,
                crew_transfer=(
                    crew_dial_enabled
                    and isinstance(caller, str)
                    and not caller.startswith("client:")
                ),
                called=called if isinstance(called, str) else None,
                caller=caller if isinstance(caller, str) else None,
                **preferences,
            )
        except Exception as exc:  # noqa: BLE001 - any failure must reach Twilio as TwiML, not a 500
            application.state.tokens.consume(token)
            logger.error(
                "inbound call refused: captain twiml could not be built (%s: %s)",
                type(exc).__name__,
                exc,
            )
            return Response(content=unavailable_twiml(), media_type="text/xml")
        return Response(content=xml, media_type="text/xml")

    def find_crew_transfer(form: Mapping[str, object]) -> tuple[str, CrewTransfer] | None:
        call_sid = form.get("CallSid")
        if not isinstance(call_sid, str):
            return None
        transfer = crew_transfers.get(call_sid)
        if transfer is None:
            return None
        if transfer.expires_at <= asyncio.get_running_loop().time():
            finish_transfer(call_sid)
            return None
        if form.get("To") != transfer.called_number:
            return None
        if transfer.caller is not None and form.get("From") != transfer.caller:
            return None
        return call_sid, transfer

    async def forgotten_goodbye(transfer: CrewTransfer) -> Response:
        """Say whether the deletion worked, once it has ended, and hang up.

        ``goodbye`` is empty when the caller asked in another call and heard the answer there.
        """
        if transfer.deletion_ended is not None:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(transfer.deletion_ended.wait(), _FORGET_REPLY_WAIT_S)
        xml = build_crew_hangup_twiml(goodbye=transfer.goodbye, language=transfer.language)
        return Response(content=xml, media_type="text/xml")

    @application.post(CREW_TRANSFER_ACTION)
    async def crew_transfer_endpoint(request: Request) -> Response:
        form = await _require_twilio_signature(request)
        match = find_crew_transfer(form)
        if call_block_reason() is not None:
            if match is not None and not match[1].dial_started:
                finish_transfer(match[0])
            return Response(content=unavailable_twiml(), media_type="text/xml")
        if match is None or match[1].dial_started:
            return Response(content=build_crew_hangup_twiml(), media_type="text/xml")
        call_sid, transfer = match
        if transfer.caller is None:
            # Forgotten before the crew was called. The deletion may still be running.
            response = await forgotten_goodbye(transfer)
            finish_transfer(call_sid)
            return response
        if form.get("SessionStatus") != "ended" or not _is_crew_handoff(form.get("HandoffData")):
            finish_transfer(call_sid)
            return Response(content=build_crew_hangup_twiml(), media_type="text/xml")
        if transfer.call_usage.minute_block_reason() is not None:
            finish_transfer(call_sid)
            return Response(content=unavailable_twiml(), media_type="text/xml")
        remaining = math.floor(transfer.deadline_at - asyncio.get_running_loop().time())
        try:
            xml = build_crew_dial_twiml(caller_id=transfer.called_number, remaining_seconds=remaining)
        except TwiMLError:
            logger.error("crew transfer TwiML failed validation")
            xml = None
        if xml is None:
            finish_transfer(call_sid)
            return Response(
                content=build_crew_hangup_twiml(unavailable=True), media_type="text/xml"
            )
        transfer.dial_started = True
        return Response(content=xml, media_type="text/xml")

    @application.post(CREW_DIAL_RESULT_ACTION)
    async def crew_dial_result_endpoint(request: Request) -> Response:
        form = await _require_twilio_signature(request)
        match = find_crew_transfer(form)
        if match is not None and match[1].dial_started:
            finish_transfer(match[0])
            if form.get("DialCallStatus") in ("no-answer", "busy", "failed", "canceled"):
                if match[1].deletion_ended is not None:
                    # The caller asked to be forgotten while the crew's phone rang.
                    return await forgotten_goodbye(match[1])
                # The Captain is gone, so nobody can ask for a yes: leave no note.
                xml = build_crew_hangup_twiml(unavailable=True)
                return Response(content=xml, media_type="text/xml")
        return Response(content=build_crew_hangup_twiml(), media_type="text/xml")

    @application.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await handle_captain_relay(
            websocket,
            orchestrator=captain,
            tokens=application.state.tokens,
            max_call_seconds=max_call_seconds,
            call_block_reason=call_block_reason,
            call_usage=call_usage,
            reconnects=reconnects,
            crew_transfers=crew_transfers if crew_dial_enabled else None,
            app_state=application.state,
        )

    return application


def _max_call_seconds() -> float:
    raw = os.environ.get("MAX_CALL_SECONDS")
    if raw is None:
        return _DEFAULT_MAX_CALL_SECONDS
    try:
        seconds = float(int(raw))
        if seconds > 0:
            return seconds
    except (ValueError, OverflowError):
        pass
    logger.warning("MAX_CALL_SECONDS must be a positive integer, using %s", _DEFAULT_MAX_CALL_SECONDS)
    return _DEFAULT_MAX_CALL_SECONDS


def _configured_cost_guard() -> KillSwitchStore | None:
    try:
        store = KillSwitchStore.from_env()
    except CostGuardConfigError as exc:
        logger.warning("cost guard configuration is unusable (%s)", exc)
        return None
    if not os.environ.get(STATE_PATH_ENV, "").strip():
        logger.warning("cost guard is in memory and a tripped switch will not survive a restart")
    return store


def _call_block_reason(cost_guard: KillSwitchStore | None) -> str | None:
    if os.environ.get("KILL_SWITCH", "").strip().casefold() in _TRUTHY_ENV_VALUES:
        return "KILL_SWITCH is enabled"
    if cost_guard is None:
        return "cost guard is unconfigured"
    try:
        state = cost_guard.status()
        if state.active:
            return "cost guard is latched"
        if state.cap_usd == 0:
            return "cost guard cap is zero"
    except CostGuardStateError:
        return "cost guard state is unreadable"
    return None


def demo_ui_requested(enable_demo_ui: bool | None) -> bool:
    """True when ``/demo`` should be mounted beside the live Captain.

    An explicit bool wins. Otherwise ``VOICE_AI_ENABLE_DEMO_UI`` must be
    ``1``, ``true``, or ``yes``. Unset, ``false``, and every other value stay off.
    """

    if enable_demo_ui is not None:
        return bool(enable_demo_ui)
    raw = os.environ.get("VOICE_AI_ENABLE_DEMO_UI", "")
    return raw.strip().casefold() in _TRUTHY_ENV_VALUES


def _log_twiml_problems() -> None:
    """Log one error naming every bad voice, ``PUBLIC_BASE_URL`` or menu number setting."""

    problems = captain_twiml_problems()
    if problems:
        logger.error(
            "captain twiml is misconfigured; fix before taking calls: %s",
            "; ".join(problems),
        )


def _mount_isolated_demo(application: FastAPI) -> None:
    """Mount ``/demo`` on its own fake-model captain.

    The live orchestrator on ``application.state`` is not replaced. Phone
    routes keep that captain's provider and ``VOICE_AI_CALLER_SALT``.
    """

    from voice_ai.demo_ui.app import isolated_demo_captain
    from voice_ai.demo_ui.router import create_demo_router

    demo = isolated_demo_captain()
    application.state.demo_orchestrator = demo
    application.include_router(create_demo_router(orchestrator=demo))


def _form_params(body: bytes) -> dict[str, str | list[str]]:
    grouped: dict[str, list[str]] = {}
    for key, value in parse_qsl(body.decode("utf-8"), keep_blank_values=True):
        grouped.setdefault(key, []).append(value)
    return {key: values[0] if len(values) == 1 else values for key, values in grouped.items()}


def _is_crew_handoff(data: object) -> bool:
    if not isinstance(data, str):
        return False
    try:
        payload = json.loads(data)
    except (ValueError, RecursionError):
        return False
    return isinstance(payload, dict) and payload.get("reasonCode") == CREW_TRANSFER_REASON


async def _require_twilio_signature(request: Request) -> dict[str, str | list[str]]:
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    if not auth_token:
        logger.warning("rejected twiml webhook: TWILIO_AUTH_TOKEN is unset")
        raise HTTPException(status_code=403, detail="Forbidden")
    signature = request.headers.get("x-twilio-signature")
    try:
        params = _form_params(await request.body())
    except UnicodeError:
        logger.warning("rejected twiml webhook: unreadable form body")
        raise HTTPException(status_code=403, detail="Forbidden") from None
    if not signature_is_valid(auth_token, signed_url_for_request(request), params, signature):
        logger.warning("rejected twiml webhook: missing or invalid signature")
        raise HTTPException(status_code=403, detail="Forbidden")
    return params


def _socket_closed(task: asyncio.Task[object]) -> bool:
    """True when a websocket receive task observed a disconnect."""

    if task.cancelled():
        return True
    error = task.exception()
    if isinstance(error, (WebSocketDisconnect, WebSocketDisconnected)):
        return True
    if error is not None:
        raise error
    message = task.result()
    return isinstance(message, dict) and message.get("type") == "websocket.disconnect"


async def _close_events_socket(websocket: WebSocket, code: int = 1000) -> None:
    """Close an /events socket. A socket the viewer already closed is left alone."""

    with contextlib.suppress(RuntimeError, WebSocketDisconnect, WebSocketDisconnected):
        await websocket.close(code=code)


async def _pump_events(websocket: WebSocket, queue: asyncio.Queue[object]) -> None:
    """Forward live events until the socket closes or the bus closes."""

    pending: set[asyncio.Task[object]] = set()
    try:
        while True:
            incoming: asyncio.Task[object] = asyncio.create_task(websocket.receive())
            queued: asyncio.Task[object] = asyncio.create_task(queue.get())
            pending = {incoming, queued}
            done, _waiting = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            if incoming not in done:
                incoming.cancel()
            if queued not in done:
                queued.cancel()
            if incoming in done and _socket_closed(incoming):
                return
            if incoming in done and queued not in done:
                continue
            if queued in done:
                event = queued.result()
                if event is None:
                    return
                await websocket.send_text(encode_websocket(event))
    finally:
        for task in pending:
            if not task.done():
                task.cancel()
            with contextlib.suppress(
                asyncio.CancelledError,
                WebSocketDisconnect,
                WebSocketDisconnected,
            ):
                await task
