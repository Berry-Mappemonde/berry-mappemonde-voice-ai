"""One Captain for a single call.

Money requests are refused by the persona gate before any language model
runs. A request for the crew opens a warm ticket the same way, with no model
call. On a browser call, a question about joining the association gets a fixed
line that names the membership link on the caller's page if the fraud gate
allows it. Other questions use a Track 1 tool when the utterance
names one, and otherwise the fallback model. A free question is grounded on the
local offline pack: BM25 picks the top passages, and the spoken guard keeps only
verified expedition figures. Email addresses and phone numbers are removed
before the model sees the turn and before history is stored. Every spoken
answer goes through the number guard. While a figure is still open, the
stream holds that sentence so a blocked number cannot leak its first digit.
The live relay then passes accepted tokens through ``SpeechBuffer`` until a
word or a clause is safe to speak. Caller memory is keyed by a salted SHA-256 digest.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache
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
from voice_ai.actions.redact import redact_pii
from voice_ai.app.language import language_intent
from voice_ai.app.llm import LLMProvider
from voice_ai.app.signatures import install_secret_redaction, mask_card_runs
from voice_ai.cost_guard.config import FULL_NARRATION_SECONDS
from voice_ai.llm import build_llm_from_env, outer_timeout_seconds
from voice_ai.narration import CallEvent, DetourTurn, EventBus, LiveNarration, NarrationState
from voice_ai.narration.events import Event
from voice_ai.naviguide_ext import SpokenGuardResult, attach_ai_transparency
from voice_ai.naviguide_ext import guard_spoken_reply as guard_tracked_reply
from voice_ai.offline_pack import OfflineKnowledgeRetriever, RetrievalResult
from voice_ai.orchestrator.films import open_narration_directory
from voice_ai.orchestrator.health import health_report
from voice_ai.orchestrator.routing import (
    FULL_STORY_DURATION,
    normalize_utterance,
    select_tool,
    stop_id,
    story_duration_preference,
    unavailable_topic,
    wants_callback,
    wants_handoff,
    wants_narration,
    wants_pressure,
    wants_public_link,
)
from voice_ai.persona import Captain, NarrationCursor, SpokenLine, is_money_request, system_prompt
from voice_ai.persona.guard import (
    BROWSER_MONEY_REFUSALS,
    MONEY_REFUSAL_ONLY,
    browser_fraud_text,
    browser_payment_request,
    guard_spoken_reply,
    is_membership_price_question,
    is_membership_question,
    verified_expedition_facts,
)
from voice_ai.persona.prompts import BROWSER_CALL_NOTES, normalize_language
from voice_ai.persona.stream_hold import releasable_prefix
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
from voice_ai.webrtc.membership import (
    MEMBERSHIP_OFFER,
    MEMBERSHIP_PRICE_EUR,
    NO_SMS_LINK_ON_PAGE,
    PHONE_MEMBERSHIP_INFO,
)

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

_RECENT_LIMIT = 200
MEMORY_DIR_ENV = "VOICE_AI_MEMORY_DIR"
MONEY_HISTORY_PLACEHOLDER = "[redacted money request]"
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
_NARRATION_ACK = {
    "en": "Captain speaking. I will tell the voyage.",
    "fr": "Le capitaine à l'appareil. Je raconte le voyage.",
}
_UNAVAILABLE_REPLY = {
    "en": "That is not in the logbook yet.",
    "fr": "Ce n'est pas encore dans le journal de bord.",
}
_NO_SMS = {
    "en": "I can send the public expedition page when I have a phone number for this call.",
    "fr": "Je peux envoyer la page publique de l'expédition quand j'ai un numéro pour cet appel.",
}
_HANDOFF_ACK = {
    "en": "Captain speaking. I will leave a callback note for the crew.",
    "fr": "Le capitaine à l'appareil. Je laisse une note de rappel pour l'équipage.",
}
_CREW_TRANSFER_ACK = {
    "en": "I'll put you through to the crew.",
    "fr": "Je vous passe l'équipage.",
}
_NO_BROWSER_HANDOFF = {
    "en": "Crew callbacks are unavailable on browser calls.",
    "fr": "Les rappels de l'équipage sont indisponibles depuis le navigateur.",
}
_SALT_WARNING = "VOICE_AI_CALLER_SALT is unset; caller memory will stay in the call only"
_GROUNDING_K = 3
_GROUNDING_LEAD = {
    "en": (
        "Offline logbook passages follow. Speak a figure only when it appears "
        "there or in the official record: departure 15 May 2027, route 38747 "
        "nautical miles, 20 legs, crew of 6. The first and the last leg go by road "
        "between Saint-Maur and La Rochelle. The embedded NAVIGUIDE film is the "
        "2026 virtual simulation. 39384 nautical miles is the simulated approach "
        "sum and is not the official route."
    ),
    "fr": (
        "Des passages du journal hors ligne suivent. Ne cite un chiffre que s'il "
        "y figure ou dans le dossier officiel : départ le 15 mai 2027, route de "
        "38747 milles nautiques, 20 étapes, équipage de 6. La première et la "
        "dernière étape se font par la route entre Saint-Maur et La Rochelle. "
        "Le film NAVIGUIDE intégré est la simulation virtuelle de 2026. 39384 "
        "milles nautiques est la somme des approches simulées et n'est pas la "
        "route officielle."
    ),
}
def redact_stored_text(text: str) -> str:
    """Mask card-like runs and redact email addresses and phone numbers."""

    if not isinstance(text, str) or text == "":
        return text
    return redact_pii(mask_card_runs(text))


def _redact_model_history(history: list[dict[str, str]]) -> list[dict[str, str]]:
    """Copy history with caller contact data removed from every text field."""

    redacted: list[dict[str, str]] = []
    for turn in history:
        copy = dict(turn)
        for key in ("content", "text"):
            value = copy.get(key)
            if isinstance(value, str):
                copy[key] = redact_stored_text(value)
        redacted.append(copy)
    return redacted


def _same_speech(left: str, right: str) -> bool:
    return left.strip() == right.strip()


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
    start_narration: bool = False
    grounding: RetrievalResult | None = None
    story_duration: str | None = None
    crew_transfer: bool = False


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
    start_narration: bool = False
    grounding: RetrievalResult | None = None
    story_duration: str | None = None
    crew_transfer: bool = False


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
        bus: EventBus | None = None,
        owns_llm: bool = True,
        owns_memory: bool = True,
        owns_bus: bool = False,
        persist_memory: bool | None = None,
        load_narration: bool = True,
        retriever: OfflineKnowledgeRetriever | None = None,
        ground_prompts: bool = False,
    ) -> None:
        self.language = normalize_language(language)
        resolved_salt, persist = _resolve_salt(caller_salt)
        self._caller_salt = resolved_salt
        self._persist_memory = persist if persist_memory is None else persist_memory
        self._owns_llm = owns_llm
        self._owns_memory = owns_memory
        self._llm_source = llm_source
        self._llm_model = llm_model
        self._memory_ttl_seconds = memory_ttl_seconds
        self._reconnect_window_seconds = reconnect_window_seconds
        self.filler_elapsed_s = filler_elapsed_s
        self.retriever = retriever if retriever is not None else shared_offline_retriever()
        self.ground_prompts = ground_prompts
        self.llm_calls = 0
        self.history: list[dict[str, str]] = []
        self._story_minutes: int | None = None
        self._closed = False
        self._llm_closed = False
        self._gate = _PersonaGate()
        self._persona = Captain(self._gate, language=self.language)
        self._llm = llm if llm is not None else build_llm_from_env()
        labels: dict[str, str] = {}
        if llm_source is not None:
            labels["primary_source"] = llm_source
        if llm_model is not None:
            labels["primary_model"] = llm_model
        self.fallback = FallbackLLMProvider(
            self._llm, timeout_seconds=outer_timeout_seconds(self._llm), **labels
        )
        self.registry = registry if registry is not None else captain_registry()
        self.sms = sms if sms is not None else MockSmsSender()
        self.handoff = handoff if handoff is not None else MockHandoffManager()
        self.fillers = fillers if fillers is not None else FillerLineProvider()
        self.anti_fraud = anti_fraud if anti_fraud is not None else AntiFraudGuard(
            salt=self._caller_salt
        )
        # #102 replaces this after a caller asks to be forgotten.
        self._limit_key: str | None = None
        self.sessions = sessions if sessions is not None else SessionReconnectManager(
            window_seconds=reconnect_window_seconds
        )
        self._memory_owner: tempfile.TemporaryDirectory[str] | None = None
        if memory is None:
            memory_path = _configured_memory_path()
            if memory_path is None:
                self._memory_owner = tempfile.TemporaryDirectory(prefix="captain-memory-")
                memory_path = Path(self._memory_owner.name) / "callers.json"
            memory = JsonMemoryStore(memory_path, ttl_seconds=memory_ttl_seconds)
        self.memory = memory
        # Only a call's own bus (handed over by fork_call) ends with it.
        self._owns_bus = owns_bus
        self.bus = bus if bus is not None else EventBus()
        self._recent: list[Event] = []
        self.bus.add_listener(self._remember_event)
        self.snapshot_dir = resolve_snapshot_dir(snapshot_dir)
        self._narration_dir: Path | None = None
        self._narration_owner: tempfile.TemporaryDirectory[str] | None = None
        self.narration: LiveNarration | None = None
        if load_narration and self.snapshot_dir is not None:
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
    def recent_events(self) -> tuple[Event, ...]:
        return tuple(self._recent)

    def health(self) -> dict[str, Any]:
        return health_report(self.snapshot_dir)

    def fork_call(self) -> CaptainOrchestrator:
        """One call. History, language, and the narration cursor are new.

        The tool registry, snapshot directory, model, caller-memory store,
        reconnect store, and SMS sender stay shared. Each call gets its own
        event bus for narration event isolation.
        """

        return CaptainOrchestrator(
            snapshot_dir=self.snapshot_dir,
            llm=self._llm,
            caller_salt=self._caller_salt,
            memory=self.memory,
            sessions=self.sessions,
            sms=self.sms,
            handoff=self.handoff,
            fillers=self.fillers,
            anti_fraud=self.anti_fraud,
            registry=self.registry,
            language="en",
            filler_elapsed_s=self.filler_elapsed_s,
            llm_source=self._llm_source,
            llm_model=self._llm_model,
            memory_ttl_seconds=self._memory_ttl_seconds,
            reconnect_window_seconds=self.sessions.window_seconds,
            bus=EventBus(),
            owns_bus=True,
            owns_llm=False,
            owns_memory=False,
            persist_memory=self._persist_memory,
            retriever=self.retriever,
            ground_prompts=self.ground_prompts,
        )

    def stored_user_text(self, text: str) -> str:
        """Text safe to keep. A money turn is replaced; contact data is redacted."""

        if is_money_request(text):
            return MONEY_HISTORY_PLACEHOLDER
        return redact_stored_text(text)

    def set_story_length(self, minutes: int | None) -> None:
        """Load a condensed edition, or the full film for ``None``."""
        self._story_minutes = minutes
        self.narration = self._open_narration(self.language)

    def select_story_duration(self, duration: str) -> None:
        """Apply a call page ``duration`` value: minutes, or ``integral``.

        The edition already loaded is kept, with its cursor, unless it has
        finished. A different length starts that edition from the beginning.
        """
        minutes = None if duration == FULL_STORY_DURATION else int(duration)
        if (
            minutes == self._story_minutes
            and self.narration is not None
            and self.narration.state is not NarrationState.COMPLETED
        ):
            return
        self.set_story_length(minutes)

    def switch_language(self, language: str) -> NarrationCursor | None:
        """Keep the narration cursor and speak the other local film."""

        short = normalize_language(language)
        cursor = None
        if self.narration is not None:
            try:
                cursor = self.narration.switch_language(short)
            except ValueError:
                self.narration = self._open_narration(short)
        elif self.snapshot_dir is not None:
            self.narration = self._open_narration(short)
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
        history_override: list[dict[str, str]] | None = None,
        token_sink: Callable[[str], Awaitable[None]] | None = None,
        commit: bool = True,
        crew_transfer_available: bool = False,
    ) -> CaptainTurn:
        """Answer one barge-in. A payment request never reaches the model.

        A request for the crew announces a live transfer when the relay can
        provide one, otherwise it opens a warm ticket. Email addresses and
        phone numbers are redacted before model input and storage.
        ``commit`` False leaves history to the caller. ``history_override`` is
        the history the model sees, without the current user turn.
        ``token_sink`` receives guarded deltas while the model is streaming.
        """

        if not isinstance(text, str) or not text.strip():
            raise ValueError("utterance must not be empty")
        browser_call = caller_id.startswith("client:")
        if browser_call:
            sms_to = None
        fraud_caller = self._limit_key or caller_id
        # Money requests are refused before any membership offer, even on
        # browser calls. A price question such as "Combien coûte l'adhésion ?"
        # is membership information, on the phone and in the browser. A
        # membership sentence that mentions a card or a bank account, or asks
        # to be billed, is refused even when the word membership is present.
        asks_payment = (
            browser_payment_request(text) if browser_call else is_money_request(text)
        )
        if asks_payment:
            decision = self.anti_fraud.inspect(fraud_caller, text)
            draft = self._refuse_money(
                text,
                call_id=call_id,
                sms_to=sms_to,
                browser_call=browser_call,
                offer_allowed=decision.allowed,
            )
        else:
            # "Adhésion" is a payment word for the fraud gate. A price
            # question is not an attempt to pay. Strip fee words, and "pay"
            # in a price question, so those turns do not count as fraud.
            # Injection wording stays in the text.
            price_question = is_membership_price_question(text)
            inspected = (
                browser_fraud_text(text) if browser_call or price_question else text
            )
            decision = self.anti_fraud.inspect(fraud_caller, inspected)
            if not decision.allowed:
                draft = self._blocked()
            elif browser_call and is_membership_question(text):
                draft = self._membership_line(MEMBERSHIP_OFFER)
            elif price_question and not self._grounded_membership_sheet():
                # Without the sourced sheet, the fixed line is the membership
                # information. When the sheet can be grounded, the question
                # reaches the model so that sheet can be spoken.
                draft = self._phone_membership_info()
            elif language_only_request(text):
                draft = self._language_ack(text)
            elif (
                duration := story_duration_preference(
                    text, full_film_seconds=FULL_NARRATION_SECONDS
                )
            ) is not None or wants_narration(text):
                if duration is not None:
                    self.select_story_duration(duration)
                draft = self._narration_ack()
                draft.story_duration = duration
            elif (tool := select_tool(text)) is not None:
                draft = self._answer_with_tool(tool, text)
            elif wants_handoff(text):
                draft = self._crew_handoff(
                    text,
                    call_id=call_id,
                    sms_to=sms_to,
                    handoff_allowed=not browser_call,
                    crew_transfer_available=crew_transfer_available,
                )
            elif unavailable_topic(text):
                draft = self._unavailable()
            elif wants_public_link(text) and not (
                browser_call and {"map", "carte"}.intersection(normalize_utterance(text).split())
            ):
                draft = (
                    self._membership_line(NO_SMS_LINK_ON_PAGE)
                    if browser_call
                    else self._public_link(call_id, sms_to)
                )
            else:
                history = self.history if history_override is None else history_override
                draft = await self._answer_with_model(
                    text, history=history, token_sink=token_sink, browser_call=browser_call
                )
        detour = self._detour(self.stored_user_text(text), draft.text)
        if commit:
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

    async def restore_session(self, session_id: str) -> bool:
        """Load a reconnect checkpoint into this call. Does not speak it."""

        snapshot = self.sessions.restore(session_id)
        if snapshot is None or self.snapshot_dir is None:
            return False
        short = normalize_language(snapshot.language)
        self.language = short
        self._persona = Captain(self._gate, language=short)
        self.history = [
            {"role": turn.role, "content": turn.content} for turn in snapshot.history
        ]
        self.narration = self._open_narration(short)
        await self._align(snapshot.cursor)
        return True

    async def reconnect(
        self,
        session_id: str,
        *,
        max_sentences: int | None = 1,
    ) -> tuple[SpokenLine, ...]:
        """Reload the film and speak again from the saved sentence."""

        if not await self.restore_session(session_id):
            return ()
        return await self._play(max_sentences=max_sentences)

    def close(self) -> None:
        """Release this call's film copy and its own event bus. Shared stores stay open."""

        if self._closed:
            return
        self._closed = True
        self.bus.remove_listener(self._remember_event)
        if self._owns_bus:
            # Wakes every /events subscriber with an end-of-stream.
            self.bus.close()
        if self._owns_memory:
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
        if not self._owns_llm or self._llm_closed:
            return
        self._llm_closed = True
        closer = getattr(self._llm, "aclose", None)
        if closer is not None:
            await closer()

    def _open_narration(self, language: str) -> LiveNarration | None:
        if self.snapshot_dir is None:
            return None
        owner = None
        try:
            if self._narration_dir is not None:
                cached_film = self._narration_dir / f"film_chapters.{language}.json"
                if cached_film.is_file():
                    return LiveNarration.load(
                        self._narration_dir,
                        language=language,
                        bus=self.bus,
                        window=self._story_minutes,
                    )
            directory, owner = open_narration_directory(self.snapshot_dir)
            if directory is None:
                return None
            narration = LiveNarration.load(
                directory, language=language, bus=self.bus, window=self._story_minutes
            )
        except (OSError, TypeError, ValueError):
            if owner is not None:
                owner.cleanup()
            logger.info("film snapshot unavailable for language=%s", language)
            return None
        if self._narration_owner is not None:
            self._narration_owner.cleanup()
        self._narration_dir = directory
        self._narration_owner = owner
        return narration

    def _remember_event(self, event: Event) -> None:
        self._recent.append(event)
        extra = len(self._recent) - _RECENT_LIMIT
        if extra > 0:
            del self._recent[:extra]

    def _refuse_money(
        self,
        text: str,
        *,
        call_id: str,
        sms_to: str | None,
        browser_call: bool,
        offer_allowed: bool,
    ) -> _Draft:
        if browser_call and not offer_allowed:
            spoken = MONEY_REFUSAL_ONLY[self.language]
        elif browser_call:
            spoken = BROWSER_MONEY_REFUSALS[self.language]
            self._show_membership_link()
        else:
            spoken = self._persona.reply(text)
        delivery = self._send_link(call_id, sms_to)
        ticket = None if browser_call else self._open_handoff(text, call_id, sms_to)
        if delivery is not None:
            spoken = f"{spoken} {_SMS_NOTE[self.language]}"
        guard = guard_spoken_reply(spoken, verified_expedition_facts(), lang=self.language)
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

    def _membership_line(self, lines: Mapping[str, str]) -> _Draft:
        """Speak a fixed line that names the membership link on the caller's page."""

        guard = guard_spoken_reply(
            lines[self.language],
            verified_expedition_facts({"membership_price_eur": MEMBERSHIP_PRICE_EUR}),
            lang=self.language,
        )
        transparency = _mark(guard.text, source="membership", model=None, engine="membership")
        logger.info("membership link offered language=%s", self.language)
        self._show_membership_link()
        return _Draft(
            text=guard.text,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
        )

    def _grounded_membership_sheet(self) -> bool:
        """True when this call can put the association membership sheet in the prompt."""

        if not self.ground_prompts:
            return False
        try:
            self.retriever.passage("association-membership")
        except KeyError:
            return False
        return True

    def _phone_membership_info(self) -> _Draft:
        """Speak the membership price on a phone call. No page card is shown."""

        guard = guard_spoken_reply(
            PHONE_MEMBERSHIP_INFO[self.language],
            verified_expedition_facts({"membership_price_eur": MEMBERSHIP_PRICE_EUR}),
            lang=self.language,
        )
        transparency = _mark(guard.text, source="membership", model=None, engine="membership")
        logger.info("membership price answered language=%s", self.language)
        return _Draft(
            text=guard.text,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
        )

    def _show_membership_link(self) -> None:
        """Have the caller's page bring its membership link forward."""

        self.bus.publish(CallEvent("membership_offered", self.language))

    def _crew_handoff(
        self,
        text: str,
        *,
        call_id: str,
        sms_to: str | None,
        handoff_allowed: bool,
        crew_transfer_available: bool,
    ) -> _Draft:
        """Handle a crew request before the model."""

        ticket = None
        crew_transfer = handoff_allowed and crew_transfer_available and not wants_callback(text)
        if crew_transfer:
            spoken = _CREW_TRANSFER_ACK[self.language]
        elif handoff_allowed:
            ticket = self._open_handoff(text, call_id, sms_to)
            spoken = _HANDOFF_ACK[self.language]
            logger.info("crew handoff language=%s", self.language)
        else:
            spoken = _NO_BROWSER_HANDOFF[self.language]
        guard = guard_spoken_reply(spoken, verified_expedition_facts(), lang=self.language)
        transparency = _mark(guard.text, source="handoff", model=None, engine="handoff")
        return _Draft(
            text=guard.text,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
            handoff=ticket,
            crew_transfer=crew_transfer,
        )

    def _blocked(self) -> _Draft:
        spoken = _BLOCKED[self.language]
        guard = guard_spoken_reply(spoken, verified_expedition_facts(), lang=self.language)
        transparency = _mark(guard.text, source="anti-fraud", model=None, engine="anti-fraud")
        logger.info("caller turn blocked before the model")
        return _Draft(
            text=guard.text,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
        )

    def _narration_ack(self) -> _Draft:
        spoken = _NARRATION_ACK[self.language]
        guard = guard_spoken_reply(spoken, verified_expedition_facts(), lang=self.language)
        transparency = _mark(guard.text, source="narration", model=None, engine="narration")
        return _Draft(
            text=guard.text,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
            start_narration=True,
        )

    def _unavailable(self) -> _Draft:
        spoken = _UNAVAILABLE_REPLY[self.language]
        guard = guard_spoken_reply(spoken, verified_expedition_facts(), lang=self.language)
        transparency = _mark(guard.text, source="logbook", model=None, engine="logbook")
        logger.info("caller asked for data that is not in the logbook")
        return _Draft(
            text=guard.text,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
        )

    def _public_link(self, call_id: str, sms_to: str | None) -> _Draft:
        delivery = None
        if sms_to:
            try:
                delivery = self.sms.send_link(
                    call_id=call_id,
                    to=sms_to,
                    url=allowlisted_url("project", self.language),
                    language=self.language,
                )
            except (SmsLinkError, ValueError):
                logger.info("sms link was not recorded")
        spoken = _SMS_NOTE[self.language] if delivery is not None else _NO_SMS[self.language]
        guard = guard_spoken_reply(spoken, verified_expedition_facts(), lang=self.language)
        transparency = _mark(guard.text, source="sms-link", model=None, engine="sms")
        return _Draft(
            text=guard.text,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
            sms=delivery,
        )

    def _language_ack(self, text: str) -> _Draft:
        requested = language_intent(text)
        if requested is not None:
            self.switch_language(requested)
        spoken = _LANGUAGE_ACK[self.language]
        guard = guard_spoken_reply(spoken, verified_expedition_facts(), lang=self.language)
        transparency = _mark(guard.text, source="language-switch", model=None, engine="persona")
        return _Draft(
            text=guard.text,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
        )

    def _answer_with_tool(self, name: str, text: str) -> _Draft:
        started = time.perf_counter()
        result = self.registry.invoke(name, self._tool_arguments(name, text))
        filler = self.fillers.line_for_latency(
            language=self.language,
            elapsed_s=self._elapsed(started),
        )
        guard = guard_tracked_reply(
            result.spoken[self.language],
            dict(result.facts),
            lang=self.language,
        )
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

    async def _answer_with_model(
        self,
        text: str,
        *,
        history: list[dict[str, str]],
        token_sink: Callable[[str], Awaitable[None]] | None = None,
        browser_call: bool = False,
    ) -> _Draft:
        started = time.perf_counter()
        self.llm_calls += 1
        safe_user = redact_stored_text(text)
        safe_history = _redact_model_history(history)
        grounding = self._retrieve(safe_user)
        facts = verified_expedition_facts(grounding.facts)
        raw, spoken_live = await self._stream(
            safe_user,
            history=safe_history,
            token_sink=token_sink,
            facts=facts,
            system=self._grounded_system(grounding, browser_call=browser_call),
        )
        source, model = self._model_labels()
        model_transparency = _mark(raw, source=source, model=model, engine=source)
        guard = guard_spoken_reply(raw, facts, lang=self.language)
        if token_sink is not None and spoken_live:
            spoken = spoken_live
            filler = None
        else:
            filler = self.fillers.line_for_latency(
                language=self.language,
                elapsed_s=self._elapsed(started),
            )
            spoken = _with_filler(filler, guard.text)
        if guard.used_fallback and not spoken_live:
            transparency = _mark(
                guard.text,
                source="spoken-guard",
                model=None,
                engine="spoken-guard",
            )
        else:
            transparency = _mark(spoken, source=source, model=model, engine=source)
        return _Draft(
            text=spoken,
            llm_invoked=True,
            guard=guard,
            transparency=transparency,
            model_transparency=model_transparency,
            filler=filler,
            grounding=grounding,
        )

    async def _stream(
        self,
        text: str,
        *,
        history: list[dict[str, str]],
        token_sink: Callable[[str], Awaitable[None]] | None = None,
        facts: Mapping[str, Any] | None = None,
        system: str | None = None,
    ) -> tuple[str, str]:
        parts: list[str] = []
        sent = ""
        accepted = ""
        spoken_facts = facts if facts is not None else verified_expedition_facts()
        stream = self.fallback.stream(
            system=system if system is not None else system_prompt(self.language),
            user=text,
            history=history,
            language=self.bcp47,
        )
        try:
            async for token in stream:
                if _task_cancelling():
                    break
                if not isinstance(token, str) or token == "":
                    continue
                parts.append(token)
                if token_sink is None:
                    continue
                raw_so_far = "".join(parts)
                # ``19`` is already an allowed stopover count, so the guard
                # would speak it before `` metres`` arrives. Hold the open
                # figure, and the sentence that contains it, until a following
                # word closes it or the stream ends. ``SpeechBuffer`` still
                # holds a word or a figure for TTS after this gate.
                candidate = releasable_prefix(raw_so_far)
                if len(candidate) <= len(accepted):
                    continue
                guarded_now = guard_spoken_reply(
                    candidate, spoken_facts, lang=self.language
                ).text
                if guarded_now == candidate or guarded_now == candidate.strip():
                    delta = candidate[len(accepted) :]
                    if delta and not _task_cancelling():
                        await token_sink(delta)
                    accepted = candidate
                    sent = candidate
        finally:
            aclose = getattr(stream, "aclose", None)
            if aclose is not None:
                await aclose()
        if token_sink is not None and not _task_cancelling():
            sent = await self._emit_guarded_tail(
                parts,
                accepted=accepted,
                sent=sent,
                facts=spoken_facts,
                token_sink=token_sink,
            )
        raw = "".join(parts).strip()
        if raw:
            return raw, sent
        canned = canned_captain_reply(self.bcp47)
        return canned, sent

    async def _emit_guarded_tail(
        self,
        parts: list[str],
        *,
        accepted: str,
        sent: str,
        facts: Mapping[str, Any],
        token_sink: Callable[[str], Awaitable[None]],
    ) -> str:
        """Speak a guarded ending that was withheld while the number was incomplete."""

        raw_full = "".join(parts)
        if not raw_full or _same_speech(raw_full, accepted):
            return sent
        final = guard_spoken_reply(raw_full, facts, lang=self.language).text
        if _same_speech(final, accepted):
            return sent
        if accepted and final.startswith(accepted):
            extra = final[len(accepted) :]
        elif not accepted:
            extra = final
        elif final.startswith(accepted.rstrip()):
            extra = final[len(accepted.rstrip()) :]
        else:
            return sent
        if extra and not _task_cancelling():
            await token_sink(extra)
            return final
        return sent

    def _retrieve(self, text: str) -> RetrievalResult:
        """Top-k local passages for a free question. No socket is opened."""

        result = self.retriever.retrieve(text, k=_GROUNDING_K, language=self.language)
        logger.info(
            "offline grounding language=%s hits=%s",
            self.language,
            ",".join(passage.id for passage in result.passages),
        )
        return result

    def _grounded_system(self, result: RetrievalResult, *, browser_call: bool = False) -> str:
        """Persona prompt, plus retrieved passages when the phone app asks for them.

        Callers that compare the system string to ``system_prompt`` keep that
        exact text unless ``ground_prompts`` is set. The spoken guard still
        receives the retrieved facts either way. A browser call adds a note:
        no SMS and no crew there, and a membership link on the page.
        """

        base = system_prompt(self.language)
        if browser_call:
            base = f"{base}\n{BROWSER_CALL_NOTES[self.language]}"
        if not self.ground_prompts or not result.passages:
            return base
        lines = [base, "", _GROUNDING_LEAD[self.language]]
        for passage in result.passages:
            if self.language == "fr":
                lines.append(f"{passage.title_fr}. {passage.text_fr}")
            else:
                lines.append(f"{passage.title_en}. {passage.text_en}")
        return "\n".join(lines)

    def _model_labels(self) -> tuple[str, str | None]:
        report: Mapping[str, object] = self.fallback.ai_transparency
        source = _label(report.get("ai_source")) or "llm"
        return source, _label(report.get("ai_model"))

    def _tool_arguments(self, name: str, text: str) -> dict[str, Any]:
        if name == "get_boat_position_and_weather":
            weather: dict[str, Any] = {"include_pressure": wants_pressure(text)}
            if self.snapshot_dir is not None:
                weather["snapshot_dir"] = self.snapshot_dir
            return weather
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
        return self.open_crew_callback(
            call_id=call_id,
            language=self.language,
            summary=redact_stored_text(text),
            callback_number=sms_to,
        )

    def open_crew_callback(
        self, *, call_id: str, language: str, summary: str, callback_number: str | None
    ) -> HandoffTicket | None:
        """Record a callback for an already recognized crew request."""
        try:
            return self.handoff.open_ticket(
                call_id=call_id,
                language=language,
                reason="human_requested",
                summary=summary,
                callback_number=callback_number,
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
        stored_user = self.stored_user_text(user)
        stored_assistant = redact_stored_text(assistant)
        self.history.append({"role": "user", "content": stored_user})
        self.history.append({"role": "assistant", "content": stored_assistant})
        self.persist_caller(caller_id, stored_assistant)

    def persist_caller(self, caller_id: str, summary: str) -> None:
        """Write caller memory when a salt is configured and the film has a cursor."""

        if not self._persist_memory or caller_id.startswith("client:"):
            return
        film = self._film_position()
        if film is None:
            return
        self.memory.save(
            hash_caller_id(caller_id, salt=self._caller_salt),
            language=self.bcp47,
            film=film,
            summary=redact_stored_text(summary),
        )

    def _finish(self, draft: _Draft, decision: FraudDecision, detour: DetourTurn | None) -> CaptainTurn:
        guard = draft.guard
        if guard is None:
            guard = guard_spoken_reply(
                draft.text,
                verified_expedition_facts(),
                lang=self.language,
            )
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
            start_narration=draft.start_narration,
            grounding=draft.grounding,
            story_duration=draft.story_duration,
            crew_transfer=draft.crew_transfer,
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


def _configured_memory_path() -> Path | None:
    """``<VOICE_AI_MEMORY_DIR>/callers.json``, or ``None`` when unset or unusable.

    The directory is created when missing. When it cannot be created or
    written, one error is logged and the caller falls back to a temporary
    directory that does not survive a restart.
    """

    configured = os.environ.get(MEMORY_DIR_ENV, "").strip()
    if not configured:
        return None
    directory = Path(configured)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".probe-"):
            pass
    except OSError as exc:
        logger.error(
            "%s is not writable (%s); caller memory falls back to a temporary directory",
            MEMORY_DIR_ENV,
            type(exc).__name__,
        )
        return None
    return directory / "callers.json"


def _task_cancelling() -> bool:
    current = asyncio.current_task()
    return current is not None and current.cancelling() > 0


@lru_cache(maxsize=1)
def shared_offline_retriever() -> OfflineKnowledgeRetriever:
    """One in-memory BM25 index for the process. Loading it reads the local pack."""

    return OfflineKnowledgeRetriever()


def _resolve_salt(caller_salt: str | None) -> tuple[str, bool]:
    """Return ``(salt, persist)``. A missing salt is ephemeral and is not logged."""

    if isinstance(caller_salt, str) and len(caller_salt) >= 8:
        return caller_salt, True
    configured = os.environ.get("VOICE_AI_CALLER_SALT", "").strip()
    if len(configured) >= 8:
        return configured, True
    logger.warning(_SALT_WARNING)
    return secrets.token_hex(16), False


def language_only_request(text: str) -> bool:
    """True when ``text`` only asks to switch language (no tool, no money)."""

    if language_intent(text) is None or is_money_request(text):
        return False
    if select_tool(text) is not None:
        return False
    return len(text.strip()) <= 80
