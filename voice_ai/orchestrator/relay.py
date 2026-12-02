"""Conversation Relay session backed by one ``CaptainOrchestrator`` per call.

``/twiml`` issues a one-time token. ``/ws`` accepts that token and turns
caller prompts into Captain replies. The socket keeps being read while a
reply or the film is generating. A generation counter is checked before
every ``send_json``. An ``interrupt`` cancels that generation, drops any
later token, and trims history to ``utteranceUntilInterrupt``.

DTMF is ignored. No payment is taken.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Callable, Mapping

from starlette.websockets import WebSocket, WebSocketDisconnect

from voice_ai.app.language import (
    canonical_language,
    directive_language,
    is_language_directive,
    language_message,
    prompt_language,
)
from voice_ai.app.relay import CallTokenStore
from voice_ai.app.signatures import install_secret_redaction
from voice_ai.narration import NarrationState
from voice_ai.naviguide_ext import NO_NUMBER_FILTER, guard_spoken_reply
from voice_ai.orchestrator.captain import CaptainOrchestrator, redact_stored_text
from voice_ai.persona.film import SpokenLine

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

_UNAUTHORIZED_CLOSE = 1008
_E164 = re.compile(r"\A\+[1-9]\d{7,14}\Z")


class CaptainRelaySession:
    """One authorised WebSocket call. History and language live on its orchestrator."""

    def __init__(self, orchestrator: CaptainOrchestrator) -> None:
        self.orchestrator = orchestrator
        self.call_id = "call"
        self.caller_id = "anonymous-caller"
        self._stream_task: asyncio.Task[None] | None = None
        self._generation = 0
        self._reply_unsettled = False
        self._narrating = False
        self._resume_after_answer = False
        self._send_lock = asyncio.Lock()

    @property
    def history(self) -> list[dict[str, str]]:
        return self.orchestrator.history

    @property
    def language(self) -> str:
        return self.orchestrator.bcp47

    async def aclose(self) -> None:
        await self._cancel_stream()
        try:
            self.orchestrator.checkpoint(self.call_id)
        except ValueError:
            logger.info("session checkpoint skipped")
        await self.orchestrator.aclose()

    async def switch_language(self, websocket: WebSocket, language: str) -> bool:
        """Switch TTS and transcription. Emit Twilio's language message at most once."""

        code = canonical_language(language)
        if code is None or code == self.orchestrator.bcp47:
            return False
        self.orchestrator.switch_language(code)
        await self._send_json(websocket, language_message(self.orchestrator.bcp47))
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
            await self._on_setup(websocket, message)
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

    async def _on_setup(self, websocket: WebSocket, message: Mapping[str, object]) -> None:
        call_sid = message.get("callSid")
        if isinstance(call_sid, str) and call_sid.strip():
            self.call_id = call_sid.strip()
        self.caller_id = _caller_id(message)
        logger.info("conversation relay setup received")
        if _reconnect_requested(message):
            restored = await self.orchestrator.restore_session(self.call_id)
            if restored and self.orchestrator.bcp47 != "en-US":
                await self._send_json(websocket, language_message(self.orchestrator.bcp47))
        await self._cancel_stream()
        generation = self._generation
        self._stream_task = asyncio.create_task(self._narrate(websocket, generation))

    async def _on_directive(self, websocket: WebSocket, message: Mapping[str, object]) -> None:
        resume = self._narrating
        await self._cancel_stream()
        requested = directive_language(message)
        if requested is None:
            logger.warning("ignored conversation relay language directive")
            return
        await self.switch_language(websocket, requested)
        if resume:
            generation = self._generation
            self._stream_task = asyncio.create_task(self._narrate(websocket, generation))

    async def _on_prompt(self, websocket: WebSocket, message: Mapping[str, object]) -> None:
        if message.get("last") is False:
            return
        voice = message.get("voicePrompt")
        if not isinstance(voice, str) or not voice.strip():
            return
        resume_film = self._narrating or self._resume_after_answer
        self._resume_after_answer = False
        await self._cancel_stream()
        self._reply_unsettled = False
        requested = prompt_language(message, voice)
        if requested is not None:
            await self.switch_language(websocket, requested)
        prior = [dict(turn) for turn in self.orchestrator.history]
        self.orchestrator.history.append(
            {"role": "user", "content": self.orchestrator.stored_user_text(voice)}
        )
        self._reply_unsettled = True
        generation = self._generation
        self._stream_task = asyncio.create_task(
            self._run_turn(websocket, voice, prior, generation, resume_film)
        )

    async def _on_interrupt(self, message: Mapping[str, object]) -> None:
        was_narrating = self._narrating
        await self._cancel_stream()
        self._trim_interrupted_reply(_spoken_until_interrupt(message))
        if was_narrating:
            self._resume_after_answer = True

    async def _run_turn(
        self,
        websocket: WebSocket,
        voice: str,
        prior: list[dict[str, str]],
        generation: int,
        resume_film: bool,
    ) -> None:
        streamed: list[str] = []

        async def sink(delta: str) -> None:
            self._ensure_current(generation)
            payload = {"type": "text", "token": delta, "last": False}
            if not await self._send_text(websocket, payload, generation):
                raise asyncio.CancelledError
            streamed.append(delta)

        turn = await self.orchestrator.handle_utterance(
            voice,
            caller_id=self.caller_id,
            call_id=self.call_id,
            sms_to=self.caller_id if _E164.fullmatch(self.caller_id) else None,
            history_override=prior,
            token_sink=sink,
            commit=False,
        )
        self._ensure_current(generation)
        extra: dict[str, object] = {"interruptible": False} if turn.money_refused else {}
        if not streamed and turn.text:
            payload = {"type": "text", "token": turn.text, "last": False, **extra}
            if not await self._send_text(websocket, payload, generation):
                raise asyncio.CancelledError
        closing = {"type": "text", "token": "", "last": True, **extra}
        if not await self._send_text(websocket, closing, generation):
            raise asyncio.CancelledError
        spoken = "".join(streamed) if streamed else turn.text
        if spoken.strip() and self._reply_unsettled:
            self.orchestrator.history.append(
                {"role": "assistant", "content": redact_stored_text(spoken)}
            )
        self.orchestrator.persist_caller(self.caller_id, redact_stored_text(spoken))
        if generation != self._generation:
            return
        if self.orchestrator.narration is not None and (resume_film or turn.start_narration):
            self._reply_unsettled = False
            await self._narrate_body(websocket, generation)

    async def _narrate(self, websocket: WebSocket, generation: int) -> None:
        self._narrating = True
        try:
            await self._narrate_body(websocket, generation)
        finally:
            self._narrating = False

    async def _narrate_body(self, websocket: WebSocket, generation: int) -> None:
        narration = self.orchestrator.narration
        if narration is None or narration.state is NarrationState.COMPLETED:
            return
        self._narrating = True
        previous = narration.after_sentence

        async def _hook(_live: object, line: SpokenLine) -> None:
            self._ensure_current(generation)
            guarded = guard_spoken_reply(
                line.text,
                NO_NUMBER_FILTER,
                lang=self.orchestrator.language,
            ).text
            if guarded:
                payload = {"type": "text", "token": guarded, "last": False}
                if not await self._send_text(websocket, payload, generation):
                    raise asyncio.CancelledError
            closing = {"type": "text", "token": "", "last": True}
            if not await self._send_text(websocket, closing, generation):
                raise asyncio.CancelledError

        narration.after_sentence = _hook
        try:
            if narration.state in (NarrationState.PAUSED, NarrationState.DETOUR):
                await narration.resume()
            elif narration.state is not NarrationState.PLAYING:
                await narration.play()
        finally:
            narration.after_sentence = previous
            self._narrating = False

    def _ensure_current(self, generation: int) -> None:
        if generation != self._generation:
            raise asyncio.CancelledError

    def _trim_interrupted_reply(self, spoken: str) -> None:
        if not self._reply_unsettled:
            return
        history = self.orchestrator.history
        if history and history[-1].get("role") == "assistant":
            history.pop()
        if spoken:
            history.append({"role": "assistant", "content": redact_stored_text(spoken)})
        self._reply_unsettled = False

    async def _cancel_stream(self) -> None:
        """Invalidate this turn, cancel the stream task, and wait until it stops."""

        self._generation += 1
        task = self._stream_task
        self._stream_task = None
        narration = self.orchestrator.narration
        if narration is not None and narration.state is NarrationState.PLAYING:
            narration.pause()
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
        async with self._send_lock:
            if generation != self._generation:
                return False
            await websocket.send_json(dict(payload))
            return True

    async def _send_json(self, websocket: WebSocket, payload: Mapping[str, object]) -> None:
        async with self._send_lock:
            await websocket.send_json(dict(payload))


def _caller_id(message: Mapping[str, object]) -> str:
    for key in ("from", "From", "caller"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "anonymous-caller"


def _reconnect_requested(message: Mapping[str, object]) -> bool:
    kind = message.get("connectionType", message.get("connection_type"))
    if isinstance(kind, str) and kind.strip().casefold() == "reconnect":
        return True
    return message.get("reconnect") is True


def _spoken_until_interrupt(message: Mapping[str, object]) -> str:
    utterance = message.get("utteranceUntilInterrupt")
    if not isinstance(utterance, str):
        return ""
    return utterance.strip()


async def handle_captain_relay(
    websocket: WebSocket,
    *,
    orchestrator: CaptainOrchestrator,
    tokens: CallTokenStore,
    max_call_seconds: float,
    call_block_reason: Callable[[], str | None],
) -> None:
    """Run a fresh, time-limited call for an authorised relay socket."""

    if not tokens.consume(websocket.query_params.get("token")):
        await websocket.close(code=_UNAUTHORIZED_CLOSE)
        return
    reason = call_block_reason()
    if reason is not None:
        logger.warning("inbound relay refused: %s", reason)
        await websocket.close(code=_UNAUTHORIZED_CLOSE)
        return
    call = orchestrator.fork_call()
    app = websocket.scope.get("app")
    calls = getattr(getattr(app, "state", None), "calls", None)
    if isinstance(calls, list):
        calls.append(call)
    await websocket.accept()
    session = CaptainRelaySession(call)
    try:
        deadline = asyncio.timeout(max_call_seconds)
        try:
            async with deadline:
                # Stream cleanup can consume the timeout's cancellation.
                while not deadline.expired():
                    raw = await websocket.receive_text()
                    await session.on_message(websocket, raw)
        except TimeoutError:
            if not deadline.expired():
                raise
        if deadline.expired():
            logger.info("conversation relay reached its call time limit")
            await session._cancel_stream()
            goodbye = (
                "Nous avons atteint la durée maximale de l'appel. Au revoir."
                if session.language == "fr-FR"
                else "We've reached the call time limit. Goodbye."
            )
            await websocket.send_json({"type": "text", "token": goodbye, "last": True})
            await websocket.send_json({"type": "end"})
            await websocket.close()
    except WebSocketDisconnect:
        logger.info("conversation relay socket closed")
    finally:
        await session.aclose()
