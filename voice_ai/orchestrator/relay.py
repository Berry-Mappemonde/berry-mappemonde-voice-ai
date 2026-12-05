"""Conversation Relay session backed by one ``CaptainOrchestrator`` per call.

``/twiml`` issues a one-time token. ``/ws`` accepts that token and turns
caller prompts into Captain replies. The socket keeps being read while a
reply or the film is generating. A generation counter is checked before
every ``send_json``. An ``interrupt`` cancels that generation, drops any
later token, and trims history to ``utteranceUntilInterrupt``.

Film sentences are not dumped at once. A lookahead window (10–15 seconds of
estimated speech by default) holds them until playback has room. The
interrupt's ``utteranceUntilInterrupt`` rewinds the narration cursor to the
sentence that was actually heard, and any chunk still queued is discarded.
A resume then starts with a short English or French cue.

DTMF is ignored. No payment is taken.
"""

from __future__ import annotations

import asyncio
import contextlib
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
from voice_ai.cost_guard.usage import CallUsage
from voice_ai.narration import NarrationState
from voice_ai.narration.controller import LiveNarration
from voice_ai.narration.pacing import (
    DEFAULT_WORDS_PER_MINUTE,
    Clock,
    LookaheadWindow,
    NarrationChunk,
    PacedNarrationStreamer,
    Sleeper,
    estimate_spoken_seconds,
    match_utterance,
    place_names,
    resume_announcement,
)
from voice_ai.naviguide_ext import NO_NUMBER_FILTER, guard_spoken_reply
from voice_ai.orchestrator.captain import CaptainOrchestrator, redact_stored_text
from voice_ai.orchestrator.speech import SpeechBuffer, clean_speech
from voice_ai.persona.film import SpokenLine

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

_UNAUTHORIZED_CLOSE = 1008
_GUARD_POLL_SECONDS = 0.25
_E164 = re.compile(r"\A\+[1-9]\d{7,14}\Z")


class CaptainRelaySession:
    """One authorised WebSocket call. History and language live on its orchestrator."""

    def __init__(
        self,
        orchestrator: CaptainOrchestrator,
        *,
        clock: Clock | None = None,
        sleeper: Sleeper | None = None,
        lookahead: LookaheadWindow | None = None,
        words_per_minute: float = DEFAULT_WORDS_PER_MINUTE,
    ) -> None:
        if isinstance(words_per_minute, bool) or not isinstance(words_per_minute, (int, float)):
            raise TypeError("words_per_minute must be a number")
        if words_per_minute <= 0:
            raise ValueError("words_per_minute must be positive")
        self.orchestrator = orchestrator
        self.call_id = "call"
        self.caller_id = "anonymous-caller"
        self._stream_task: asyncio.Task[None] | None = None
        self._generation = 0
        self._reply_unsettled = False
        self._narrating = False
        self._resume_after_answer = False
        self._resume_cue = False
        self._words_per_minute = float(words_per_minute)
        self._pacer = PacedNarrationStreamer(clock=clock, sleeper=sleeper, window=lookahead)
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
        self._resume_after_answer = False
        self._resume_cue = False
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
        heard = _spoken_until_interrupt(message)
        self._trim_interrupted_reply(heard)
        if was_narrating:
            self._rewind_narration(heard)
            self._resume_after_answer = True
            self._resume_cue = True

    async def _run_turn(
        self,
        websocket: WebSocket,
        voice: str,
        prior: list[dict[str, str]],
        generation: int,
        resume_film: bool,
    ) -> None:
        speech = SpeechBuffer(self.language)

        async def sink(delta: str) -> None:
            self._ensure_current(generation)
            if token := speech.feed(delta):
                await self._send_text(websocket, generation, token)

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
        token = speech.finish() if speech.received else clean_speech(turn.text, self.language)
        if token:
            await self._send_text(websocket, generation, token, **extra)
        await self._send_text(websocket, generation, "", last=True, **extra)
        stored = redact_stored_text(turn.text)
        if stored.strip() and self._reply_unsettled:
            self.orchestrator.history.append({"role": "assistant", "content": stored})
        self.orchestrator.persist_caller(self.caller_id, stored)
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
            self._resume_cue = False
            return
        self._narrating = True
        self._pacer.reset()
        previous = narration.after_sentence
        if self._resume_cue and narration.state in (NarrationState.PAUSED, NarrationState.DETOUR):
            await self._send_resume_cue(websocket, generation, narration)
            if generation == self._generation:
                self._resume_cue = False

        async def _hook(_live: object, line: SpokenLine) -> None:
            self._ensure_current(generation)
            guarded = guard_spoken_reply(
                line.text,
                NO_NUMBER_FILTER,
                lang=self.orchestrator.language,
            ).text
            spoken = clean_speech(guarded, self.language) if guarded else ""
            if not spoken:
                await self._send_text(websocket, generation, "", last=True)
                return
            chunk = _chunk_for_line(
                line,
                text=spoken,
                sequence_index=len(self._pacer.sent),
                words_per_minute=self._words_per_minute,
            )
            committed = False
            try:
                if not await self._pacer.begin_send(chunk):
                    self._pacer.drop(chunk)
                    raise asyncio.CancelledError
                await self._send_text(websocket, generation, spoken)
                self._pacer.commit(chunk)
                committed = True
                await self._send_text(websocket, generation, "", last=True)
            except asyncio.CancelledError:
                if not committed:
                    self._pacer.drop(chunk)
                raise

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

    def _rewind_narration(self, utterance: str) -> None:
        """Move the film cursor to the sentence ``utterance`` actually reached.

        An empty or unmatched utterance keeps the cursor ``stop`` already
        parked, including a sentence that was taken from the iterator and
        never written. A partial prefix replays the cut-off sentence. A full
        match continues at the next sentence that was not a dropped ghost.
        A ghost is a chunk cancelled before ``commit``: replaying it would
        leak the token the socket never delivered.
        """

        narration = self.orchestrator.narration
        if narration is None or narration.state is NarrationState.PLAYING:
            return
        match = match_utterance(utterance, self._pacer.sent)
        if match is None:
            return
        if match.partial:
            narration.rewind(match.chunk.chapter_id, match.chunk.sentence_index)
            return
        following = narration.following_cursor(
            match.chunk.chapter_id,
            match.chunk.sentence_index,
        )
        if following is None:
            narration.complete_after_interrupt()
            return
        landed = self._past_dropped_ghosts(
            narration,
            following.chapter_id,
            following.sentence_index,
        )
        if landed is None:
            narration.complete_after_interrupt()
            return
        narration.rewind(landed[0], landed[1])

    def _past_dropped_ghosts(
        self,
        narration: LiveNarration,
        chapter_id: str,
        sentence_index: int,
    ) -> tuple[str, int] | None:
        """Skip chunks cancelled before they were written to the socket."""

        ghosts = {
            (chunk.chapter_id, chunk.sentence_index) for chunk in self._pacer.held_back
        }
        chapter = chapter_id
        index = sentence_index
        while (chapter, index) in ghosts:
            nxt = narration.following_cursor(chapter, index)
            if nxt is None:
                return None
            chapter = nxt.chapter_id
            index = nxt.sentence_index
        return (chapter, index)

    def _restore_unsent(self, narration: LiveNarration | None) -> None:
        """Put an unsent sentence back so a cancel does not skip it."""

        if narration is None or narration.state is NarrationState.PLAYING:
            return
        held = self._pacer.held_back
        if not held:
            return
        target = held[0]
        cursor = narration.cursor
        if cursor == (target.chapter_id, target.sentence_index):
            return
        narration.rewind(target.chapter_id, target.sentence_index)

    async def _send_resume_cue(
        self,
        websocket: WebSocket,
        generation: int,
        narration: LiveNarration,
    ) -> None:
        metadata = narration.cursor_metadata()
        cursor = narration.cursor
        if metadata is None or cursor is None:
            return
        origin, destination, place = place_names(metadata, cursor.chapter_id)
        cue = resume_announcement(
            self.orchestrator.language,
            origin=origin,
            destination=destination,
            place=place,
        )
        guarded = guard_spoken_reply(
            cue,
            NO_NUMBER_FILTER,
            lang=self.orchestrator.language,
        ).text
        spoken = clean_speech(guarded, self.language) if guarded else ""
        if not spoken:
            return
        await self._send_text(websocket, generation, spoken)
        await self._send_text(websocket, generation, "", last=True)

    async def _cancel_stream(self) -> None:
        """Invalidate this turn, cancel the stream task, and wait until it stops."""

        self._generation += 1
        task = self._stream_task
        self._stream_task = None
        self._pacer.stop()
        narration = self.orchestrator.narration
        if narration is not None and narration.state is NarrationState.PLAYING:
            narration.pause()
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._restore_unsent(narration)

    async def _send_text(
        self,
        websocket: WebSocket,
        generation: int,
        token: str,
        *,
        last: bool = False,
        **options: object,
    ) -> None:
        async with self._send_lock:
            self._ensure_current(generation)
            await websocket.send_json({"type": "text", "token": token, "last": last, **options})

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


def _chunk_for_line(
    line: SpokenLine,
    *,
    text: str,
    sequence_index: int,
    words_per_minute: float,
) -> NarrationChunk:
    metadata = line.metadata if isinstance(line.metadata, Mapping) else {}
    origin, destination, place = place_names(metadata, line.chapter_id)
    return NarrationChunk(
        chapter_id=line.chapter_id,
        sentence_index=line.sentence_index,
        text=text,
        duration_seconds=estimate_spoken_seconds(text, words_per_minute=words_per_minute),
        sequence_index=sequence_index,
        origin=origin,
        destination=destination,
        place=place,
    )


async def handle_captain_relay(
    websocket: WebSocket,
    *,
    orchestrator: CaptainOrchestrator,
    tokens: CallTokenStore,
    max_call_seconds: float,
    call_block_reason: Callable[[], str | None],
    call_usage: CallUsage | None,
) -> None:
    """Run a fresh, time-limited call for an authorised relay socket."""

    if not tokens.consume(websocket.query_params.get("token")):
        await websocket.close(code=_UNAUTHORIZED_CLOSE)
        return
    reason = call_block_reason()
    if call_usage is None:
        reason = reason or "call usage is unconfigured"
    elif reason is None:
        reason = call_usage.start()
    if reason is not None:
        logger.warning("inbound relay refused: %s", reason)
        await websocket.close(code=_UNAUTHORIZED_CLOSE)
        return
    assert call_usage is not None
    try:
        call = orchestrator.fork_call()
        app = websocket.scope.get("app")
        calls = getattr(getattr(app, "state", None), "calls", None)
        if isinstance(calls, list):
            calls.append(call)
        session = CaptainRelaySession(call)
        try:
            await websocket.accept()
            await _run_call(websocket, session, max_call_seconds, call_block_reason, call_usage)
        except WebSocketDisconnect:
            logger.info("conversation relay socket closed")
        finally:
            await session.aclose()
    finally:
        call_usage.finish()


async def _run_call(
    websocket: WebSocket,
    session: CaptainRelaySession,
    max_call_seconds: float,
    call_block_reason: Callable[[], str | None],
    call_usage: CallUsage,
) -> None:
    deadline = asyncio.timeout(max_call_seconds)
    guard_reason = None

    async def watch_limits() -> None:
        nonlocal guard_reason
        while not deadline.expired():
            guard_reason = call_block_reason() or call_usage.minute_block_reason()
            if guard_reason is not None:
                deadline.reschedule(asyncio.get_running_loop().time())
                return
            await asyncio.sleep(_GUARD_POLL_SECONDS)

    watchdog = None
    try:
        try:
            async with deadline:
                watchdog = asyncio.create_task(watch_limits())
                # Stream cleanup can consume the timeout's cancellation.
                while not deadline.expired():
                    raw = await websocket.receive_text()
                    await session.on_message(websocket, raw)
        except TimeoutError:
            if not deadline.expired():
                raise
    finally:
        if watchdog is not None:
            watchdog.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watchdog

    if not deadline.expired():
        return
    await session._cancel_stream()
    if guard_reason is not None:
        logger.warning("active relay ended: %s", guard_reason)
    else:
        logger.info("conversation relay reached its call time limit")
        goodbye = (
            "Nous avons atteint la durée maximale de l'appel. Au revoir."
            if session.language == "fr-FR"
            else "We've reached the call time limit. Goodbye."
        )
        await session._send_json(
            websocket,
            {"type": "text", "token": clean_speech(goodbye, session.language), "last": True},
        )
    await session._send_json(websocket, {"type": "end"})
    await websocket.close()
