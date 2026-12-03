"""Conversation Relay WebSocket session.

``/twiml`` issues a short-lived token and puts it on the socket URL. ``/ws``
accepts the socket only when that token matches a call this process just
authorised. Inbound messages follow Twilio's Conversation Relay types
(``setup``, ``prompt``, ``interrupt``, ``dtmf``, ``error``). LLM text is sent
token by token.

Each socket keeps an ordered ``user`` / ``assistant`` history and the active
``en-US`` or ``fr-FR`` language. An ``interrupt`` cancels the in-flight stream,
drops any token yielded after that cancel, and stores only
``utteranceUntilInterrupt``. A real language change emits Twilio's ``language``
message once.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from collections.abc import Mapping
from typing import Literal, TypedDict

from starlette.websockets import WebSocket, WebSocketDisconnect

from voice_ai.app.language import (
    DEFAULT_LANGUAGE,
    canonical_language,
    directive_language,
    is_language_directive,
    language_message,
    prompt_language,
)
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


class ConversationTurn(TypedDict):
    """One stored turn. ``role`` is ``user`` or ``assistant``."""

    role: Literal["user", "assistant"]
    content: str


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
    """One WebSocket call. History, language, and the active stream belong to it."""

    def __init__(self, llm: LLMProvider) -> None:
        self._llm = llm
        self.history: list[ConversationTurn] = []
        self.language = DEFAULT_LANGUAGE
        self.call_sid: str | None = None
        self._stream_task: asyncio.Task[None] | None = None
        self._generation = 0
        self._reply_unsettled = False
        self._send_lock = asyncio.Lock()

    async def aclose(self) -> None:
        await self._cancel_stream()

    async def switch_language(self, websocket: WebSocket, language: str) -> bool:
        """Switch TTS and transcription. Emit Twilio's language message at most once.

        Returns True when the session language changed. A request for the
        language already in use, or for any other tag, emits nothing.
        """
        code = canonical_language(language)
        if code is None or code == self.language:
            return False
        self.language = code
        await self._send_json(websocket, language_message(code))
        logger.info("conversation relay language updated")
        return True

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
            await self._on_interrupt(message)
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

    async def _on_directive(self, websocket: WebSocket, message: Mapping[str, object]) -> None:
        requested = directive_language(message)
        if requested is None:
            logger.warning("ignored conversation relay language directive")
            return
        await self.switch_language(websocket, requested)

    async def _on_prompt(self, websocket: WebSocket, message: Mapping[str, object]) -> None:
        if message.get("last") is False:
            return
        voice = message.get("voicePrompt")
        if not isinstance(voice, str) or not voice.strip():
            return
        await self._cancel_stream()
        # The previous reply was not interrupted. Keep its stored text, if any.
        self._reply_unsettled = False
        requested = prompt_language(message, voice)
        if requested is not None:
            await self.switch_language(websocket, requested)
        prior = [
            {"role": turn["role"], "content": turn["content"]} for turn in self.history
        ]
        self.history.append({"role": "user", "content": voice})
        self._reply_unsettled = True
        generation = self._generation
        self._stream_task = asyncio.create_task(self._speak(websocket, voice, prior, generation))

    async def _on_interrupt(self, message: Mapping[str, object]) -> None:
        await self._cancel_stream()
        self._trim_interrupted_reply(_spoken_until_interrupt(message))

    async def _speak(
        self,
        websocket: WebSocket,
        user: str,
        history: list[ConversationTurn],
        generation: int,
    ) -> None:
        if generation != self._generation:
            raise asyncio.CancelledError
        parts: list[str] = []
        stream = self._llm.stream(
            system=CAPTAIN_SYSTEM_PROMPT,
            user=user,
            history=history,
            language=self.language,
        )
        try:
            async for token in stream:
                # A provider can yield again after it swallows CancelledError.
                # The generation counter was bumped before cancel, so that late
                # token must not be written to the socket.
                self._ensure_current(generation)
                text = token if isinstance(token, str) else str(token)
                if text == "":
                    continue
                payload = {"type": "text", "token": text, "last": False}
                if not await self._send_text(websocket, payload, generation):
                    raise asyncio.CancelledError
                parts.append(text)
            self._ensure_current(generation)
            closing = {"type": "text", "token": "", "last": True}
            if not await self._send_text(websocket, closing, generation):
                raise asyncio.CancelledError
            content = "".join(parts)
            if content.strip() and self._reply_unsettled:
                self.history.append({"role": "assistant", "content": content})
        except (LLMConfigurationError, LLMResponseError):
            logger.warning("llm stream failed")
            if generation != self._generation:
                raise asyncio.CancelledError
            await self._send_fallback(websocket, generation)
        finally:
            await _close_stream(stream)

    def _ensure_current(self, generation: int) -> None:
        if generation != self._generation:
            raise asyncio.CancelledError

    def _trim_interrupted_reply(self, spoken: str) -> None:
        """Store only the text Twilio had spoken, or drop the assistant turn."""
        if not self._reply_unsettled:
            return
        if self.history and self.history[-1].get("role") == "assistant":
            self.history.pop()
        if spoken:
            self.history.append({"role": "assistant", "content": spoken})
        self._reply_unsettled = False

    async def _cancel_stream(self) -> None:
        """Invalidate this turn, cancel the stream task, and wait until it stops."""
        self._generation += 1
        task = self._stream_task
        self._stream_task = None
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            return

    async def _send_text(
        self,
        websocket: WebSocket,
        payload: Mapping[str, object],
        generation: int,
    ) -> bool:
        """Send one token if this turn is still current. False means it was cancelled."""
        async with self._send_lock:
            if generation != self._generation:
                return False
            await websocket.send_json(dict(payload))
            return True

    async def _send_json(self, websocket: WebSocket, payload: Mapping[str, object]) -> None:
        async with self._send_lock:
            await websocket.send_json(dict(payload))

    async def _send_fallback(self, websocket: WebSocket, generation: int) -> None:
        fallback = {
            "type": "text",
            "token": "I cannot answer that right now.",
            "last": True,
        }
        try:
            await self._send_text(websocket, fallback, generation)
        except (WebSocketDisconnect, RuntimeError, OSError):
            logger.warning("failed to send llm fallback")


def _spoken_until_interrupt(message: Mapping[str, object]) -> str:
    """Text Twilio actually played. Missing or blank means nothing was heard."""
    utterance = message.get("utteranceUntilInterrupt")
    if not isinstance(utterance, str):
        return ""
    return utterance.strip()


async def _close_stream(stream: object) -> None:
    """Close the provider iterator so an interrupt aborts an in-flight HTTP stream."""
    aclose = getattr(stream, "aclose", None)
    if aclose is None:
        return
    try:
        await aclose()
    except (LLMConfigurationError, LLMResponseError, RuntimeError, OSError):
        logger.warning("failed to close llm stream")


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
