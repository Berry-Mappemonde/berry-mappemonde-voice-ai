"""Conversation Relay WebSocket session.

``/twiml`` issues a short-lived token and puts it on the socket URL. ``/ws``
accepts the socket only when that token matches a call this process just
authorised. Inbound messages follow Twilio's Conversation Relay types
(``setup``, ``prompt``, ``interrupt``, ``dtmf``, ``error``). LLM text is sent
token by token. Cancelling the in-flight task closes the provider iterator,
which is how an interrupt stops a stream before it finishes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from collections.abc import Mapping

from starlette.websockets import WebSocket, WebSocketDisconnect

from voice_ai.app.llm import (
    CAPTAIN_SYSTEM_PROMPT,
    LLMConfigurationError,
    LLMProvider,
    LLMResponseError,
)
from voice_ai.app.signatures import install_secret_redaction

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

CALL_TOKEN_TTL_SECONDS = 120.0
_UNAUTHORIZED_CLOSE = 1008


class CallTokenStore:
    """In-memory, one-time tokens that expire after a short TTL."""

    def __init__(self, ttl_seconds: float = CALL_TOKEN_TTL_SECONDS) -> None:
        self.ttl_seconds = ttl_seconds
        self._expiry: dict[str, float] = {}

    def issue(self) -> str:
        self._purge()
        token = secrets.token_urlsafe(32)
        self._expiry[token] = time.monotonic() + self.ttl_seconds
        return token

    def consume(self, token: str | None) -> bool:
        """Return True once, when ``token`` was issued and has not expired."""
        self._purge()
        if not token:
            return False
        expires_at = self._expiry.pop(token, None)
        if expires_at is None:
            return False
        return expires_at >= time.monotonic()

    def _purge(self) -> None:
        now = time.monotonic()
        expired = [token for token, expires_at in self._expiry.items() if expires_at < now]
        for token in expired:
            del self._expiry[token]


class RelaySession:
    """One WebSocket call. The stream task is cancelled on interrupt and on close."""

    def __init__(self, llm: LLMProvider) -> None:
        self._llm = llm
        self.history: list[dict[str, str]] = []
        self.call_sid: str | None = None
        self._stream_task: asyncio.Task[None] | None = None

    async def aclose(self) -> None:
        await self._cancel_stream()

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
            call_sid = message.get("callSid")
            self.call_sid = call_sid if isinstance(call_sid, str) else None
            logger.info("conversation relay setup received")
            return
        if kind == "prompt":
            await self._on_prompt(websocket, message)
            return
        if kind == "interrupt":
            logger.info("conversation relay interrupt received")
            await self._cancel_stream()
            return
        if kind == "dtmf":
            logger.info("conversation relay dtmf received")
            return
        if kind == "error":
            logger.warning("conversation relay session reported an error")
            return
        logger.info("ignored conversation relay message type")

    async def _on_prompt(self, websocket: WebSocket, message: Mapping[str, object]) -> None:
        if message.get("last") is False:
            return
        voice = message.get("voicePrompt")
        if not isinstance(voice, str) or not voice.strip():
            return
        await self._cancel_stream()
        history = list(self.history)
        self.history.append({"role": "user", "text": voice})
        self._stream_task = asyncio.create_task(self._speak(websocket, voice, history))

    async def _speak(
        self,
        websocket: WebSocket,
        user: str,
        history: list[dict[str, str]],
    ) -> None:
        parts: list[str] = []
        stream = self._llm.stream(system=CAPTAIN_SYSTEM_PROMPT, user=user, history=history)
        try:
            async for token in stream:
                text = token if isinstance(token, str) else str(token)
                if text == "":
                    continue
                parts.append(text)
                await websocket.send_json({"type": "text", "token": text, "last": False})
            await websocket.send_json({"type": "text", "token": "", "last": True})
            if parts:
                self.history.append({"role": "model", "text": "".join(parts)})
        except asyncio.CancelledError:
            return
        except (LLMConfigurationError, LLMResponseError):
            logger.warning("llm stream failed")
            await _send_fallback(websocket)
        finally:
            await _close_stream(stream)

    async def _cancel_stream(self) -> None:
        task = self._stream_task
        self._stream_task = None
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            return


async def _close_stream(stream: object) -> None:
    """Close the provider iterator so an interrupt aborts an in-flight HTTP stream."""
    aclose = getattr(stream, "aclose", None)
    if aclose is None:
        return
    try:
        await aclose()
    except (LLMConfigurationError, LLMResponseError, RuntimeError, OSError):
        logger.warning("failed to close llm stream")


async def _send_fallback(websocket: WebSocket) -> None:
    try:
        await websocket.send_json(
            {"type": "text", "token": "I cannot answer that right now.", "last": True}
        )
    except (WebSocketDisconnect, RuntimeError, OSError):
        logger.warning("failed to send llm fallback")


async def handle_conversation_relay(
    websocket: WebSocket,
    *,
    llm: LLMProvider,
    tokens: CallTokenStore,
) -> None:
    """Accept ``/ws`` only for a token ``/twiml`` just issued, then run the session."""
    if not tokens.consume(websocket.query_params.get("token")):
        await websocket.close(code=_UNAUTHORIZED_CLOSE)
        return
    await websocket.accept()
    session = RelaySession(llm)
    try:
        while True:
            raw = await websocket.receive_text()
            await session.on_message(websocket, raw)
    except WebSocketDisconnect:
        logger.info("conversation relay socket closed")
    finally:
        await session.aclose()
