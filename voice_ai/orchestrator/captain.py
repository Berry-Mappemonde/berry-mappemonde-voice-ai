"""One Captain for a single call.

Money requests are refused by the persona gate before any language model
runs. Other questions use a Track 1 tool when the utterance names one, and
otherwise the fallback model. Every spoken answer goes through the number
guard. Caller memory is keyed by a salted SHA-256 digest.
"""

from __future__ import annotations

import logging
import os
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from voice_ai.actions import (
    FillerLineProvider,
    HandoffRejected,
    HandoffTicket,
    MockHandoffManager,
    MockSmsSender,
    SmsDelivery,
    SmsLinkError,
    allowlisted_url,
)
from voice_ai.app.language import language_intent
from voice_ai.app.llm import GeminiLLMProvider, LLMProvider
from voice_ai.app.signatures import install_secret_redaction
from voice_ai.narration import DetourTurn, EventBus, LiveNarration, NarrationEvent, NarrationState
from voice_ai.naviguide_ext import SpokenGuardResult, attach_ai_transparency, guard_spoken_reply
from voice_ai.orchestrator.films import open_narration_directory
from voice_ai.orchestrator.health import health_report
from voice_ai.orchestrator.routing import select_tool, stop_id, wants_handoff
from voice_ai.persona import Captain, NarrationCursor, SpokenLine, is_money_request, system_prompt
from voice_ai.persona.prompts import normalize_language
from voice_ai.resilience import (
    AntiFraudGuard,
    ConversationMemoryStore,
    FallbackLLMProvider,
    FraudDecision,
    JsonMemoryStore,
    SessionReconnectManager,
    SessionSnapshot,
    canned_captain_reply,
    hash_caller_id,
)
from voice_ai.tools import ToolRegistry, captain_registry
from voice_ai.tools.snapshots import resolve_snapshot_dir

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

_RECENT_LIMIT = 200
_DEV_CALLER_SALT = "dev-caller-salt"
_LANGUAGE_ACK = {
    "en": "Captain speaking. I will continue in English.",
    "fr": "Le capitaine à l'appareil. Je continue en français.",
}
_SMS_NOTE = {
    "en": "I am sending the public page by SMS.",
    "fr": "J'envoie la page publique par SMS.",
}
_BLOCKED = {
    "en": "Captain speaking. I need a moment before I answer another question.",
    "fr": "Le capitaine à l'appareil. J'ai besoin d'un instant avant de répondre.",
}


class _PersonaGate:
    """Satisfies the persona protocol. Money refusals return before ``complete``."""

    def __init__(self) -> None:
        self.completions = 0

    def complete(self, *, system: str, user: str) -> str:
        del system, user
        self.completions += 1
        raise RuntimeError("persona model ran before the money gate")


@dataclass(frozen=True, slots=True)
class CaptainTurn:
    """One caller turn after the guard, the tool, and the money gate."""

    text: str
    language: str
    money_refused: bool
    llm_invoked: bool
    tool_name: str | None
    guard: SpokenGuardResult
    transparency: dict[str, Any]
    model_transparency: dict[str, Any]
    sms: SmsDelivery | None
    handoff: HandoffTicket | None
    filler: str | None
    fraud_allowed: bool
    fraud_reasons: tuple[str, ...]
    detour: DetourTurn | None


@dataclass
class _Draft:
    text: str
    money_refused: bool = False
    llm_invoked: bool = False
    tool_name: str | None = None
    guard: SpokenGuardResult | None = None
    transparency: dict[str, Any] | None = None
    model_transparency: dict[str, Any] | None = None
    sms: SmsDelivery | None = None
    handoff: HandoffTicket | None = None
    filler: str | None = None


def _mark(
    text: str,
    *,
    source: str,
    model: str | None,
    engine: str | None,
) -> dict[str, Any]:
    return attach_ai_transparency(
        {"text": text, "source": source, "model": model, "engine": engine}
    )


def _with_filler(filler: str | None, text: str) -> str:
    if filler:
        return f"{filler} {text}"
    return text


def _label(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


class CaptainOrchestrator:
    """Wires the Captain's voice plane for one process-local call."""

    def __init__(
        self,
        *,
        snapshot_dir: str | Path | None = None,
        llm: LLMProvider | None = None,
        caller_salt: str | None = None,
        memory: ConversationMemoryStore | None = None,
        sessions: SessionReconnectManager | None = None,
        sms: MockSmsSender | None = None,
        handoff: MockHandoffManager | None = None,
        fillers: FillerLineProvider | None = None,
        anti_fraud: AntiFraudGuard | None = None,
        registry: ToolRegistry | None = None,
        language: str = "en",
        filler_elapsed_s: float | None = None,
        llm_source: str | None = None,
        llm_model: str | None = None,
        memory_ttl_seconds: float = 86_400,
        reconnect_window_seconds: float = 120,
    ) -> None:
        self.language = normalize_language(language)
        self._caller_salt = _salt(caller_salt)
        self.filler_elapsed_s = filler_elapsed_s
        self.llm_calls = 0
        self.history: list[dict[str, str]] = []
        self._closed = False
        self._llm_closed = False
        self._gate = _PersonaGate()
        self._persona = Captain(self._gate, language=self.language)
        self._llm = llm if llm is not None else GeminiLLMProvider()
        labels: dict[str, str] = {}
        if llm_source is not None:
            labels["primary_source"] = llm_source
        if llm_model is not None:
            labels["primary_model"] = llm_model
        self.fallback = FallbackLLMProvider(self._llm, **labels)
        self.registry = registry if registry is not None else captain_registry()
        self.sms = sms if sms is not None else MockSmsSender()
        self.handoff = handoff if handoff is not None else MockHandoffManager()
        self.fillers = fillers if fillers is not None else FillerLineProvider()
        self.anti_fraud = anti_fraud if anti_fraud is not None else AntiFraudGuard(
            salt=self._caller_salt
        )
        self.sessions = sessions if sessions is not None else SessionReconnectManager(
            window_seconds=reconnect_window_seconds
        )
        self._memory_owner: tempfile.TemporaryDirectory[str] | None = None
        if memory is None:
            self._memory_owner = tempfile.TemporaryDirectory(prefix="captain-memory-")
            memory = JsonMemoryStore(
                Path(self._memory_owner.name) / "callers.json",
                ttl_seconds=memory_ttl_seconds,
            )
        self.memory = memory
        self.bus = EventBus()
        self._recent: list[NarrationEvent] = []
        self.bus.add_listener(self._remember_event)
        self.snapshot_dir = resolve_snapshot_dir(snapshot_dir)
        self._narration_dir: Path | None = None
        self._narration_owner: tempfile.TemporaryDirectory[str] | None = None
        self.narration: LiveNarration | None = None
        if self.snapshot_dir is not None:
            self.narration = self._open_narration(self.language)

    @property
    def bcp47(self) -> str:
        return "fr-FR" if self.language == "fr" else "en-US"

    @property
    def persona_completions(self) -> int:
        return self._gate.completions

    @property
    def narration_directory(self) -> Path | None:
        return self._narration_dir

    @property
    def recent_events(self) -> tuple[NarrationEvent, ...]:
        return tuple(self._recent)

    def health(self) -> dict[str, Any]:
        return health_report(self.snapshot_dir)

    def switch_language(self, language: str) -> NarrationCursor | None:
        """Keep the narration cursor and speak the other local film."""

        short = normalize_language(language)
        cursor = None
        if self.narration is not None:
            cursor = self.narration.switch_language(short)
        self.language = short
        self._persona = Captain(self._gate, language=short)
        return cursor

    async def narrate(self, *, max_sentences: int | None = None) -> tuple[SpokenLine, ...]:
        """Speak film sentences until ``max_sentences`` or the caller barges in."""

        return await self._play(max_sentences=max_sentences)

    async def handle_utterance(
        self,
        text: str,
        *,
        caller_id: str,
        call_id: str,
        sms_to: str | None = None,
    ) -> CaptainTurn:
        """Answer one barge-in. A payment request never reaches the model."""

        if not isinstance(text, str) or not text.strip():
            raise ValueError("utterance must not be empty")
        decision = self.anti_fraud.inspect(caller_id, text)
        if is_money_request(text):
            draft = self._refuse_money(text, call_id=call_id, sms_to=sms_to)
        elif not decision.allowed:
            draft = self._blocked()
        elif _language_only(text):
            draft = self._language_ack(text)
        elif select_tool(text) is not None:
            draft = self._answer_with_tool(text)
        else:
            draft = await self._answer_with_model(text)
        detour = self._detour(text, draft.text)
        self._remember(caller_id, text, draft.text)
        return self._finish(draft, decision, detour)

    def checkpoint(self, session_id: str) -> SessionSnapshot:
        """Save language, history, and the narration cursor for a reconnect."""

        cursor = None if self.narration is None else self.narration.cursor
        return self.sessions.save(
            session_id,
            language=self.bcp47,
            history=self.history,
            cursor=cursor,
        )

    async def reconnect(
        self,
        session_id: str,
        *,
        max_sentences: int | None = 1,
    ) -> tuple[SpokenLine, ...]:
        """Reload the film and speak again from the saved sentence."""

        snapshot = self.sessions.restore(session_id)
        if snapshot is None or self.snapshot_dir is None:
            return ()
        short = normalize_language(snapshot.language)
        self.language = short
        self._persona = Captain(self._gate, language=short)
        self.history = [
            {"role": turn.role, "content": turn.content} for turn in snapshot.history
        ]
        self.narration = self._open_narration(short)
        await self._align(snapshot.cursor)
        return await self._play(max_sentences=max_sentences)

    def close(self) -> None:
        """Release memory files and the process-local film copy."""

        if self._closed:
            return
        self._closed = True
        closer = getattr(self.memory, "close", None)
        if callable(closer):
            closer()
        if self._memory_owner is not None:
            self._memory_owner.cleanup()
            self._memory_owner = None
        if self._narration_owner is not None:
            self._narration_owner.cleanup()
            self._narration_owner = None

    async def aclose(self) -> None:
        self.close()
        if self._llm_closed:
            return
        self._llm_closed = True
        closer = getattr(self._llm, "aclose", None)
        if closer is not None:
            await closer()

    def _open_narration(self, language: str) -> LiveNarration:
        if self.snapshot_dir is None:
            raise RuntimeError("snapshot directory is not configured")
        if self._narration_dir is None:
            directory, owner = open_narration_directory(self.snapshot_dir)
            self._narration_dir = directory
            self._narration_owner = owner
        return LiveNarration.load(self._narration_dir, language=language, bus=self.bus)

    def _remember_event(self, event: NarrationEvent) -> None:
        self._recent.append(event)
        extra = len(self._recent) - _RECENT_LIMIT
        if extra > 0:
            del self._recent[:extra]

    def _refuse_money(self, text: str, *, call_id: str, sms_to: str | None) -> _Draft:
        spoken = self._persona.reply(text)
        delivery = self._send_link(call_id, sms_to)
        ticket = self._open_handoff(text, call_id, sms_to)
        if delivery is not None:
            spoken = f"{spoken} {_SMS_NOTE[self.language]}"
        guard = guard_spoken_reply(spoken, {}, lang=self.language)
        transparency = _mark(guard.text, source="money-refusal", model=None, engine="persona")
        logger.info("money refusal language=%s", self.language)
        return _Draft(
            text=guard.text,
            money_refused=True,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
            sms=delivery,
            handoff=ticket,
        )

    def _blocked(self) -> _Draft:
        spoken = _BLOCKED[self.language]
        guard = guard_spoken_reply(spoken, {}, lang=self.language)
        transparency = _mark(guard.text, source="anti-fraud", model=None, engine="anti-fraud")
        logger.info("caller turn blocked before the model")
        return _Draft(
            text=guard.text,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
        )

    def _language_ack(self, text: str) -> _Draft:
        requested = language_intent(text)
        if requested is not None:
            self.switch_language(requested)
        spoken = _LANGUAGE_ACK[self.language]
        guard = guard_spoken_reply(spoken, {}, lang=self.language)
        transparency = _mark(guard.text, source="language-switch", model=None, engine="persona")
        return _Draft(
            text=guard.text,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
        )

    def _answer_with_tool(self, text: str) -> _Draft:
        name = select_tool(text)
        if name is None:
            raise RuntimeError("tool routing lost the tool name")
        started = time.perf_counter()
        result = self.registry.invoke(name, self._tool_arguments(name, text))
        filler = self.fillers.line_for_latency(
            language=self.language,
            elapsed_s=self._elapsed(started),
        )
        guard = guard_spoken_reply(result.spoken[self.language], dict(result.facts), lang=self.language)
        spoken = _with_filler(filler, guard.text)
        transparency = _mark(spoken, source="track1-tool", model=None, engine=name)
        return _Draft(
            text=spoken,
            tool_name=name,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
            filler=filler,
        )

    async def _answer_with_model(self, text: str) -> _Draft:
        started = time.perf_counter()
        self.llm_calls += 1
        raw = await self._stream(text)
        filler = self.fillers.line_for_latency(
            language=self.language,
            elapsed_s=self._elapsed(started),
        )
        source, model = self._model_labels()
        model_transparency = _mark(raw, source=source, model=model, engine=source)
        guard = guard_spoken_reply(raw, {}, lang=self.language)
        if guard.used_fallback:
            transparency = _mark(
                guard.text,
                source="spoken-guard",
                model=None,
                engine="spoken-guard",
            )
        else:
            transparency = _mark(guard.text, source=source, model=model, engine=source)
        return _Draft(
            text=_with_filler(filler, guard.text),
            llm_invoked=True,
            guard=guard,
            transparency=transparency,
            model_transparency=model_transparency,
            filler=filler,
        )

    async def _stream(self, text: str) -> str:
        parts: list[str] = []
        stream = self.fallback.stream(
            system=system_prompt(self.language),
            user=text,
            history=self.history,
            language=self.bcp47,
        )
        try:
            async for token in stream:
                if isinstance(token, str) and token:
                    parts.append(token)
        finally:
            aclose = getattr(stream, "aclose", None)
            if aclose is not None:
                await aclose()
        raw = "".join(parts).strip()
        if raw:
            return raw
        return canned_captain_reply(self.bcp47)

    def _model_labels(self) -> tuple[str, str | None]:
        report: Mapping[str, object] = self.fallback.ai_transparency
        source = _label(report.get("ai_source")) or "llm"
        return source, _label(report.get("ai_model"))

    def _tool_arguments(self, name: str, text: str) -> dict[str, Any]:
        if name == "get_boat_position_and_weather":
            if self.snapshot_dir is None:
                return {}
            return {"snapshot_dir": self.snapshot_dir}
        if name == "get_film_chapter_info":
            arguments: dict[str, Any] = {"language": self.language}
            if self.snapshot_dir is not None:
                arguments["snapshot_dir"] = self.snapshot_dir
            chapter = self._chapter_id()
            if chapter is not None:
                arguments["chapter_id"] = chapter
            return arguments
        if name == "get_next_stops":
            return {"limit": 3}
        if name == "get_stop_details":
            identifier = stop_id(text)
            if identifier is None:
                raise ValueError("stop id missing")
            return {"stop_id": identifier}
        return {}

    def _chapter_id(self) -> str | None:
        position = self._film_position()
        if position is None:
            return None
        return position[0]

    def _film_position(self) -> tuple[str, int] | None:
        narration = self.narration
        if narration is None:
            return None
        cursor = narration.cursor
        if cursor is not None:
            return (cursor.chapter_id, cursor.sentence_index)
        if not narration.spoken:
            return None
        last = narration.spoken[-1]
        return (last.chapter_id, last.sentence_index)

    def _send_link(self, call_id: str, sms_to: str | None) -> SmsDelivery | None:
        if not sms_to:
            return None
        try:
            return self.sms.send_link(
                call_id=call_id,
                to=sms_to,
                url=allowlisted_url("info", self.language),
                language=self.language,
            )
        except (SmsLinkError, ValueError):
            logger.info("sms link was not recorded")
            return None

    def _open_handoff(self, text: str, call_id: str, sms_to: str | None) -> HandoffTicket | None:
        if not wants_handoff(text):
            return None
        try:
            return self.handoff.open_ticket(
                call_id=call_id,
                language=self.language,
                reason="human_requested",
                summary="",
                callback_number=sms_to,
            )
        except (HandoffRejected, ValueError):
            logger.info("handoff ticket was not recorded")
            return None

    def _detour(self, question: str, answer: str) -> DetourTurn | None:
        narration = self.narration
        if narration is None or not question.strip() or not answer.strip():
            return None
        try:
            return narration.detour(question, answer)
        except RuntimeError:
            logger.info("narration detour skipped")
            return None

    def _remember(self, caller_id: str, user: str, assistant: str) -> None:
        self.history.append({"role": "user", "content": user})
        self.history.append({"role": "assistant", "content": assistant})
        film = self._film_position()
        if film is None:
            return
        self.memory.save(
            hash_caller_id(caller_id, salt=self._caller_salt),
            language=self.bcp47,
            film=film,
            summary=assistant,
        )

    def _finish(self, draft: _Draft, decision: FraudDecision, detour: DetourTurn | None) -> CaptainTurn:
        guard = draft.guard
        if guard is None:
            guard = guard_spoken_reply(draft.text, {}, lang=self.language)
        transparency = draft.transparency or _mark(
            guard.text,
            source="captain",
            model=None,
            engine="captain",
        )
        return CaptainTurn(
            text=draft.text,
            language=self.language,
            money_refused=draft.money_refused,
            llm_invoked=draft.llm_invoked,
            tool_name=draft.tool_name,
            guard=guard,
            transparency=transparency,
            model_transparency=draft.model_transparency or transparency,
            sms=draft.sms,
            handoff=draft.handoff,
            filler=draft.filler,
            fraud_allowed=decision.allowed,
            fraud_reasons=decision.reasons,
            detour=detour,
        )

    def _elapsed(self, started: float) -> float:
        if self.filler_elapsed_s is not None:
            return self.filler_elapsed_s
        return max(0.0, time.perf_counter() - started)

    async def _play(self, *, max_sentences: int | None) -> tuple[SpokenLine, ...]:
        narration = self.narration
        if narration is None:
            return ()
        previous = narration.after_sentence
        if max_sentences is not None:
            remaining = max_sentences

            def _limit(live: LiveNarration, _line: SpokenLine) -> None:
                nonlocal remaining
                remaining -= 1
                if remaining <= 0:
                    live.pause()

            narration.after_sentence = _limit
        try:
            if narration.state in (NarrationState.PAUSED, NarrationState.DETOUR):
                return await narration.resume()
            return await narration.play()
        finally:
            narration.after_sentence = previous

    async def _align(self, cursor: NarrationCursor | None) -> None:
        narration = self.narration
        if narration is None or cursor is None or narration.cursor == cursor:
            return
        previous = narration.after_sentence

        def _stop_at(live: LiveNarration, _line: SpokenLine) -> None:
            if live.cursor == cursor or live.cursor is None:
                live.pause()

        narration.after_sentence = _stop_at
        try:
            await narration.play()
        finally:
            narration.after_sentence = previous
        if narration.cursor != cursor:
            raise RuntimeError("narration cursor was not restored")


def _salt(caller_salt: str | None) -> str:
    if isinstance(caller_salt, str) and len(caller_salt) >= 8:
        return caller_salt
    configured = os.environ.get("CALLER_HASH_SALT", "").strip()
    if len(configured) >= 8:
        return configured
    return _DEV_CALLER_SALT


def _language_only(text: str) -> bool:
    if language_intent(text) is None or is_money_request(text):
        return False
    if select_tool(text) is not None:
        return False
    return len(text.strip()) <= 80
