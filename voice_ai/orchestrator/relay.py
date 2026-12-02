"""Conversation Relay session backed by ``CaptainOrchestrator``.

``/twiml`` issues a one-time token. ``/ws`` accepts that token and turns
caller prompts into Captain replies. DTMF is ignored. No payment is taken.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping

from starlette.websockets import WebSocket, WebSocketDisconnect

from voice_ai.app.language import (
    directive_language,
    is_language_directive,
    language_message,
    prompt_language,
)
from voice_ai.app.relay import CallTokenStore
from voice_ai.app.signatures import install_secret_redaction
from voice_ai.orchestrator.captain import CaptainOrchestrator

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

_UNAUTHORIZED_CLOSE = 1008
_E164 = re.compile(r"\A\+[1-9]\d{7,14}\Z")


class CaptainRelaySession:
    """One authorised WebSocket call."""

    def __init__(self, orchestrator: CaptainOrchestrator) -> None:
        self.orchestrator = orchestrator
        self.call_id = "call"
        self.caller_id = "anonymous-caller"

    async def aclose(self) -> None:
        try:
            self.orchestrator.checkpoint(self.call_id)
        except ValueError:
            logger.info("session checkpoint skipped")

    async def on_message(self, websocket: WebSocket, raw: str) -> None:
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("ignored conversation relay message: invalid json")
            return
        if not isinstance(message, dict):
            logger.warning("ignored conversation relay message: not an object")
            return
        kind = message.get("type")
        if kind == "setup":
            self._on_setup(message)
            return
        if kind == "prompt":
            await self._on_prompt(websocket, message)
            return
        if kind == "interrupt":
            logger.info("conversation relay interrupt received")
            self._pause()
            return
        if is_language_directive(message):
            await self._on_directive(websocket, message)
            return
        if kind == "dtmf":
            logger.info("conversation relay dtmf received")
            return
        if kind == "error":
            logger.warning("conversation relay session reported an error")
            return
        logger.info("ignored conversation relay message type")

    def _on_setup(self, message: Mapping[str, object]) -> None:
        call_sid = message.get("callSid")
        if isinstance(call_sid, str) and call_sid.strip():
            self.call_id = call_sid.strip()
        self.caller_id = _caller_id(message)
        logger.info("conversation relay setup received")

    async def _on_directive(self, websocket: WebSocket, message: Mapping[str, object]) -> None:
        changed = self._apply_language(directive_language(message))
        if changed is not None:
            await _send(websocket, language_message(changed))

    async def _on_prompt(self, websocket: WebSocket, message: Mapping[str, object]) -> None:
        if message.get("last") is False:
            return
        voice = message.get("voicePrompt")
        if not isinstance(voice, str) or not voice.strip():
            return
        changed = self._apply_language(prompt_language(message, voice))
        if changed is not None:
            await _send(websocket, language_message(changed))
        turn = await self.orchestrator.handle_utterance(
            voice,
            caller_id=self.caller_id,
            call_id=self.call_id,
            sms_to=self.caller_id if _E164.fullmatch(self.caller_id) else None,
        )
        await _send(websocket, {"type": "text", "token": turn.text, "last": False})
        await _send(websocket, {"type": "text", "token": "", "last": True})

    def _apply_language(self, requested: str | None) -> str | None:
        if requested is None or requested == self.orchestrator.bcp47:
            return None
        self.orchestrator.switch_language(requested)
        return self.orchestrator.bcp47

    def _pause(self) -> None:
        narration = self.orchestrator.narration
        if narration is not None:
            narration.pause()


def _caller_id(message: Mapping[str, object]) -> str:
    for key in ("from", "From", "caller"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "anonymous-caller"


async def _send(websocket: WebSocket, payload: Mapping[str, object]) -> None:
    await websocket.send_json(dict(payload))


async def handle_captain_relay(
    websocket: WebSocket,
    *,
    orchestrator: CaptainOrchestrator,
    tokens: CallTokenStore,
) -> None:
    """Accept ``/ws`` only for a token ``/twiml`` just issued."""

    if not tokens.consume(websocket.query_params.get("token")):
        await websocket.close(code=_UNAUTHORIZED_CLOSE)
        return
    await websocket.accept()
    session = CaptainRelaySession(orchestrator)
    try:
        while True:
            raw = await websocket.receive_text()
            await session.on_message(websocket, raw)
    except WebSocketDisconnect:
        logger.info("conversation relay socket closed")
    finally:
        await session.aclose()
