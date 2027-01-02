"""One Captain for a single call.

Money requests are refused by the persona gate before any language model
runs. A request for the crew is handled the same way, with no model call: a live
transfer, or a question about passing on the caller's number for a callback.
On a browser call, a question about joining the association gets a fixed
line that names the membership link on the caller's page if the fraud gate
allows it. Other questions use a Track 1 tool when the utterance names one, and
otherwise the fallback model. A free question is grounded on the local
offline pack: BM25 picks the top passages, and the spoken guard keeps only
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
import re
import secrets
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import monotonic
from typing import Any

from voice_ai.actions import (
    FillerLineProvider,
    MockHandoffManager,
    MockSmsSender,
    SmsDelivery,
    SmsLinkError,
    allowlisted_url,
)
from voice_ai.actions.callback_notes import CallbackNotes, NoteResult
from voice_ai.actions.redact import redact_pii
from voice_ai.app.language import language_intent
from voice_ai.app.llm import LLMProvider
from voice_ai.app.signatures import install_secret_redaction, mask_card_runs
from voice_ai.compliance.opt_out import fold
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
    refuses_text,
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
from voice_ai.persona import (
    MONEY_REFUSALS,
    Captain,
    NarrationCursor,
    SpokenLine,
    is_money_request,
    system_prompt,
)
from voice_ai.persona.dates import asks_when
from voice_ai.persona.guard import (
    BROWSER_MONEY_REFUSALS,
    MONEY_REFUSAL_ONLY,
    browser_fraud_text,
    browser_payment_request,
    departure_answer,
    guard_spoken_reply,
    is_membership_price_question,
    is_membership_question,
    verified_expedition_facts,
)
from voice_ai.persona.prompts import BROWSER_CALL_NOTES, normalize_language
from voice_ai.persona.stream_hold import releasable_prefix
from voice_ai.resilience import (
    AntiFraudGuard,
    BackgroundJsonMemoryStore,
    ConversationMemoryStore,
    FallbackLLMProvider,
    FraudDecision,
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
# A callback note gives the crew the caller's number, so he asks first.
CALLBACK_ASK = {
    "en": "May I give the crew your phone number so they can call you back? Please say yes or no.",
    "fr": (
        "Puis-je donner votre numéro de téléphone à l'équipage pour qu'il vous rappelle ? "
        "Répondez par oui ou par non."
    ),
}
CALLBACK_SENT = {
    "en": (
        "Thank you. I've sent the crew a callback note with your number. "
        "I can't promise when they will call."
    ),
    "fr": (
        "Merci. J'ai envoyé à l'équipage une note de rappel avec votre numéro. "
        "Je ne peux pas promettre quand il vous rappellera."
    ),
}
CALLBACK_NO = {
    "en": "All right. I won't give the crew your number.",
    "fr": "Très bien. Je ne donne pas votre numéro à l'équipage.",
}
CALLBACK_UNCLEAR = {
    "en": (
        "I didn't hear a clear yes, so I won't give the crew your number. "
        "If you want a callback, just ask me again."
    ),
    "fr": (
        "Je n'ai pas entendu un oui clair, donc je ne donne pas votre numéro à l'équipage. "
        "Si vous voulez être rappelé, demandez-le-moi encore."
    ),
}
CALLBACK_UNSURE = {
    "en": "I'm sorry, I couldn't confirm that your callback note was sent.",
    "fr": "Je suis désolé, je n'ai pas pu confirmer l'envoi de votre note de rappel.",
}
CALLBACK_LIMIT = {
    "en": "I can't take another callback note today.",
    "fr": "Je ne peux plus prendre de note de rappel aujourd'hui.",
}
CALLBACK_UNAVAILABLE = {
    "en": "I can't take a callback note on this call.",
    "fr": "Je ne peux pas prendre de note de rappel pendant cet appel.",
}
# Added to the "forget me" reply. The app cannot delete an email it has sent.
CREW_HAS_NOTE = {
    "en": (
        "The crew already has your callback note, with your phone number. "
        "To have it deleted, please write to the association."
    ),
    "fr": (
        "L'équipage a déjà votre note de rappel, avec votre numéro. "
        "Pour la faire effacer, écrivez à l'association."
    ),
}
CREW_MAY_HAVE_NOTE = {
    "en": (
        "The crew may already have your callback note, with your phone number. "
        "To have it deleted, please write to the association."
    ),
    "fr": (
        "L'équipage a peut-être déjà votre note de rappel, avec votre numéro. "
        "Pour la faire effacer, écrivez à l'association."
    ),
}
# A yes counts from the time the question can have been heard, and not for ever.
_HEARING_SECONDS = 3.0
_ANSWER_SECONDS = 30.0
_NOT_HEARD = (0.0, 0.0)
_YES_WORD = (
    r"(?:yes|yeah|yep|yup|sure|sure thing|of course|absolutely|certainly|definitely|ok|okay"
    r"|go ahead|please do|you (?:can|may)|that would be (?:great|nice|fine|good)"
    r"|oui|ouais|d accord|c est d accord|bien sur|absolument|volontiers|tout a fait"
    r"|avec plaisir|je veux bien|je suis d accord|allez y|vas y|vous pouvez|tu peux)"
)
# "That's okay, thanks" and "OK, c'est bon" are often a polite no.
_POLITE_NO = re.compile(r"\bthat (?:s|is) (?:fine|ok|okay|good)\b|\ball right\b|\balright\b|\bc est bon\b")
_REAL_YES = re.compile(r"\b(?:yes|yeah|yep|yup|oui|ouais)\b")
_YES_MORE = (
    r"(?:that (?:s|is) (?:fine|ok|okay|good)|all right|alright|i agree|c est bon|pas de souci"
    r"|sans probleme|monsieur|madame|(?:ils peuvent|il peut) me rappeler|please|captain|sir|thanks|thank you(?: very much| so much)?|no problem|call me(?: back)?"
    r"|(?:they|the crew) can call me(?: back)?"
    r"|give (?:it to )?(?:them|the crew)(?: my (?:phone )?number)?|give my (?:phone )?number"
    r"|s il (?:vous|te) plait|capitaine|merci(?: beaucoup)?|pas de probleme|rappelez moi"
    r"|(?:leur )?donner mon numero(?: a l equipage)?|(?:le|leur) donner|donnez (?:leur )?mon numero)"
)
# The whole answer has to be a yes: "yes but not now" is not one.
_CLEAR_YES = re.compile(
    rf"(?:(?:um|uh|oh|ah|well|euh|eh bien|ben) )*{_YES_WORD}(?: (?:{_YES_WORD}|{_YES_MORE}))*"
)
_CLEAR_NO = re.compile(
    r"(?!no problem|n hesite)(?:no|nope|non|don t|dont|do not|never|ne|n|surtout pas|pas la peine"
    r"|i (?:d|would) rather (?:not|you didn t)|je prefere (?:pas|que non))\b.*"
)
_SAY_AGAIN = re.compile(
    r"(?:sorry|pardon(?: me)?|excuse me|what|huh|which number|whose number|who gets it"
    r"|comment|quoi|hein|quel numero|a qui|(?:.* )?(?:repeat|say (?:that|it) again|repet\w+)\b.*)"
)
_HESITATES = re.compile(
    rf"(?:{_YES_WORD}|that s|all right|alright|c est bon|i d like that|maybe|perhaps|i don t know|i m not sure|not sure"
    r"|peut etre|je (?:ne )?sais pas|pas sur)\b.*"
)
# Wider than the money gate: a request about paying must not end in a callback note.
_PAYMENT_HINT = re.compile(
    r"\b(?:pay|pays? for|paying|payments?|donat\w*|contribu\w*|sponsor\w*|pledg\w*"
    r"|invest(?!ig)\w*|fund\w*|money|euros?|dollars?|bucks|quid|pounds|(?:a|by) check|checks"
    r"|cheques?|(?:my|by|on a|credit|debit|bank) cards?|invoices?|card number|bank|paypal|membership"
    r"|support (?:the|this|you|your)|buy\w*|purchas\w*"
    r"|paye[rz]?|paie\w*|dons?(?! t\b)|parrain\w*|souten\w*|soutien|financ\w*|mecen\w*"
    r"|cotis\w*|adher\w*|adhes\w*|banque|bancaires?|carte (?:bleue|de credit)|ma carte|cb|rib"
    r"|argent|verser|verse|versements?|virements?|achet\w*|achats?|cagnotte)\b"
)
_CREW_TRANSFER_ACK = {
    "en": "I'll put you through to the crew.",
    "fr": "Je vous passe l'équipage.",
}
_NO_BROWSER_HANDOFF = {
    "en": "Crew callbacks are unavailable on browser calls.",
    "fr": "Les rappels de l'équipage sont indisponibles depuis le navigateur.",
}
# Spoken after a "forget me" request, once the result is known. This app cannot
# delete what the phone, speech, and AI services keep, so he never says it did.
_OTHER_COMPANIES = {
    "en": (
        "The other companies involved in the call, such as the phone and AI services, may keep "
        "their own records. I can't delete those."
    ),
    "fr": (
        "Les autres sociétés qui interviennent dans l'appel, comme les services de téléphonie et "
        "d'intelligence artificielle, peuvent garder leurs propres données. Je ne peux pas les "
        "effacer."
    ),
}
FORGOTTEN = {
    "en": (
        "Done. I deleted everything I found about you in our app, and I won't save anything "
        f"else during this call. {_OTHER_COMPANIES['en']}"
    ),
    "fr": (
        "C'est fait. J'ai effacé tout ce que j'ai trouvé sur vous dans notre application, et je "
        f"ne garde plus rien pendant cet appel. {_OTHER_COMPANIES['fr']}"
    ),
}
FORGOTTEN_HIDDEN_NUMBER = {
    "en": (
        "Done. I deleted what our app kept about this call, and I won't save anything else "
        "during it. I can't see your phone number, so I can't find any earlier calls. "
        f"{_OTHER_COMPANIES['en']}"
    ),
    "fr": (
        "C'est fait. J'ai effacé ce que notre application gardait sur cet appel, et je ne garde "
        "plus rien jusqu'à la fin. Je ne vois pas votre numéro, donc je ne peux pas retrouver "
        f"d'éventuels appels précédents. {_OTHER_COMPANIES['fr']}"
    ),
}
FORGET_FAILED = {
    "en": (
        "I'm sorry, I could not delete everything. Our app may still hold something about you. "
        "I won't save anything else during this call. To try again, say forget me."
    ),
    "fr": (
        "Je suis désolé, je n'ai pas pu tout effacer. Notre application garde peut-être encore "
        "quelque chose sur vous. Je ne garde plus rien pendant cet appel. "
        "Pour réessayer, dites oubliez-moi."
    ),
}
FORGET_HELP = {
    "en": (
        "If you want our app to delete what it keeps about you, just say forget me. "
        "On a phone, you can also press nine."
    ),
    "fr": (
        "Si vous voulez que notre application efface ce qu'elle garde sur vous, dites simplement "
        "oubliez-moi. Au téléphone, vous pouvez aussi appuyer sur la touche neuf."
    ),
}
_FORGOTTEN_NO_CONTACT = {
    "en": (
        "We were asked to forget this call, so I can't send a text or reach the crew until it ends. "
        "Please call again if you want a text or the crew."
    ),
    "fr": (
        "On nous a demandé d'oublier cet appel, donc je ne peux plus envoyer de SMS ni joindre "
        "l'équipage avant la fin. Rappelez si vous voulez un SMS ou l'équipage."
    ),
}
# Caller ids that stand for "no number": many people share each of them. The
# digits spell ANONYMOUS, RESTRICTED, BLOCKED, UNKNOWN, and UNAVAILABLE.
_SHARED_CALLER_IDS = frozenset(
    {
        "blocked", "private", "restricted", "unknown", "unavailable",
        "+266696687", "+7378742833", "+2562533", "+8656696", "+86282452253",
    }
)
_SALT_WARNING = "VOICE_AI_CALLER_SALT is unset; caller memory will stay in the call only"
_GROUNDING_K = 3
_GROUNDING_LEAD = {
    "en": (
        "Offline logbook passages follow. Speak a figure only when it appears "
        "there or in the official record. Keep the full conditional departure sentence. Route 38747 "
        "nautical miles, 20 legs, crew of 6. The first and the last leg go by road "
        "between Saint-Maur and La Rochelle. The embedded NAVIGUIDE film is the "
        "2026 virtual simulation. 39384 nautical miles is the simulated approach "
        "sum and is not the official route."
    ),
    "fr": (
        "Des passages du journal hors ligne suivent. Ne cite un chiffre que s'il "
        "y figure ou dans le dossier officiel. Garde toute la condition du départ. Route de "
        "38747 milles nautiques, 20 étapes, équipage de 6. La première et la "
        "dernière étape se font par la route entre Saint-Maur et La Rochelle. "
        "Le film NAVIGUIDE intégré est la simulation virtuelle de 2026. 39384 "
        "milles nautiques est la somme des approches simulées et n'est pas la "
        "route officielle."
    ),
}


def identifies_one_caller(caller_id: str) -> bool:
    """False for a hidden number, which says nothing about who is calling."""

    folded = caller_id.casefold()
    return folded not in _SHARED_CALLER_IDS and "anonymous" not in folded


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


def _is_clear_yes(text: str) -> bool:
    if "?" in text or re.search(r"[^\u0000-\u024F\u2010-\u2026]", text):
        return False
    said = fold(text)
    if _POLITE_NO.search(said) and not _REAL_YES.search(said):
        return False
    return _CLEAR_YES.fullmatch(said) is not None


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
        notes: CallbackNotes | None = None,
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
        # Salted hash of the caller's number, or ``None`` when it is hidden or not
        # known yet. Finds this person's other calls without keeping the number.
        self.caller_key: str | None = None
        # True after "forget me": nothing about the caller is saved any more.
        self.forgotten = False
        self._limit_key: str | None = None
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
        # In-memory tickets, used by the demo page only. Phone calls use ``notes``.
        self.handoff = handoff if handoff is not None else MockHandoffManager()
        self.notes = notes if notes is not None else CallbackNotes()
        # Set while "May I give the crew your number?" is open: when a yes counts.
        self.answer_window: tuple[float, float] | None = None
        # "sent" or "unsure" once the crew has, or may have, this caller's note.
        self.crew_has_note: str | None = None
        # The result he is saying now, and how often he has had to say it again.
        self._telling_note: tuple[str, str] | None = None
        self._note_repeats = 0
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
            memory = BackgroundJsonMemoryStore(memory_path, ttl_seconds=memory_ttl_seconds)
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
            notes=self.notes,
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
        on_model_start: Callable[[], Awaitable[None]] | None = None,
        commit: bool = True,
        crew_transfer_available: bool = False,
        answer_window: tuple[float, float] | None = None,
    ) -> CaptainTurn:
        """Answer one barge-in. A payment request never reaches the model.

        A request for the crew announces a live transfer when the relay can
        provide one, otherwise he asks to pass on the number for a callback. Email addresses and
        phone numbers are redacted before model input and storage.
        ``commit`` False leaves history to the caller. ``history_override`` is
        the history the model sees, without the current user turn.
        ``answer_window`` is set when this utterance answers the callback question.
        ``token_sink`` receives guarded deltas while the model is streaming.
        """

        if not isinstance(text, str) or not text.strip():
            raise ValueError("utterance must not be empty")
        browser = caller_id.startswith("client:")
        handoff_allowed = not browser and not self.forgotten
        if not handoff_allowed:
            sms_to = None
        fraud_caller = self._limit_key or caller_id
        # Money requests are refused before any membership offer, even on
        # browser calls. A price question such as "Combien coûte l'adhésion ?"
        # is membership information, on the phone and in the browser. A
        # membership sentence that mentions a card or a bank account, or asks
        # to be billed, is refused even when the word membership is present.
        asks_payment = browser_payment_request(text) if browser else is_money_request(text)
        price_question = is_membership_price_question(text)
        if asks_payment:
            decision = self.anti_fraud.inspect(fraud_caller, text)
        else:
            # "Adhésion" is a payment word for the fraud gate. A price
            # question is not an attempt to pay. Strip fee words, and "pay"
            # in a price question, so those turns do not count as fraud.
            # Injection wording stays in the text.
            inspected = browser_fraud_text(text) if browser or price_question else text
            decision = self.anti_fraud.inspect(fraud_caller, inspected)
        self._telling_note = None
        if self.note_untold and not asks_payment:
            draft = await self._note_news()
        elif answer_window is not None and _is_clear_yes(text):
            # First, because "vous pouvez donner mon numéro" also sounds like a gift.
            draft = await self._send_callback_note(answer_window, sms_to)
        elif asks_payment:
            draft = self._refuse_money(
                text,
                call_id=call_id,
                sms_to=sms_to,
                browser=browser,
                offer_allowed=decision.allowed,
            )
        elif not decision.allowed:
            draft = self._blocked()
        elif answer_window is not None and (no := self._no_callback(text, sms_to)) is not None:
            draft = no
        elif browser and is_membership_question(text):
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
        elif (planned := departure_answer(text, self.language)) is not None:
            draft = self._logbook_answer(planned)
        elif (tool := select_tool(text)) is not None:
            draft = self._answer_with_tool(tool, text)
        elif (
            self.forgotten and not browser and (wants_handoff(text) or wants_public_link(text))
        ):
            draft = self._forgotten_no_contact()
        elif wants_handoff(text):
            if handoff_allowed and crew_transfer_available and not wants_callback(text):
                draft = self._crew_line(_CREW_TRANSFER_ACK, crew_transfer=True)
            elif browser:
                draft = self._crew_line(_NO_BROWSER_HANDOFF)
            elif _PAYMENT_HINT.search(fold(text)) or re.search("[$€£]", text):
                draft = self._crew_line(MONEY_REFUSALS)
            else:
                draft = self._ask_for_callback(sms_to)
        elif unavailable_topic(text):
            draft = self._unavailable()
        elif wants_public_link(text) and not (
            browser and {"map", "carte"}.intersection(normalize_utterance(text).split())
        ):
            draft = (
                self._membership_line(NO_SMS_LINK_ON_PAGE)
                if browser
                else self._public_link(call_id, sms_to)
            )
        else:
            history = self.history if history_override is None else history_override
            if on_model_start is not None:
                await on_model_start()
            draft = await self._answer_with_model(
                text, history=history, token_sink=token_sink, browser_call=browser
            )
        detour = self._detour(self.stored_user_text(text), draft.text)
        if commit:
            self._remember(caller_id, text, draft.text)
        return self._finish(draft, decision, detour)

    def identify(self, caller_id: str) -> None:
        """Note whose call this is. The number itself is not kept here."""

        self.caller_key = (
            hash_caller_id(caller_id, salt=self._caller_salt)
            if identifies_one_caller(caller_id)
            else None
        )

    def forget_conversation(self) -> None:
        """Drop this call's conversation and stop saving anything about the caller.

        The language and the place in the film stay in this call only, because
        it goes on. They are not saved either: after a dropped line the film
        starts again, in the language the call began with.
        """

        self.forgotten = True
        self.answer_window = None
        # Hidden numbers share one limit, which says nothing about this caller.
        if self._limit_key is None and self.caller_key is not None:
            self._limit_key = f"forgotten-{secrets.token_hex(16)}"
        self.history.clear()
        if self.narration is not None:
            self.narration.forget_detours()

    async def forget_caller(self, *, caller_id: str, call_id: str) -> bool:
        """Delete everything this app holds about the caller.

        Return True only when every store did it. One failure does not stop
        the others. A hidden number is shared by many people, so only what
        belongs to this call is deleted then. No record is saved for it now;
        one left by an older version goes too.
        """

        self.forget_conversation()
        number = None if self.caller_key is None else caller_id
        steps: dict[str, Callable[[], None]] = {
            "saved record": lambda: self.memory.forget(
                hash_caller_id(caller_id, salt=self._caller_salt)
            ),
            "reconnect copies": lambda: self.sessions.forget(call_id, caller_hash=self.caller_key),
            "crew tickets": lambda: self.handoff.forget(call_id=call_id, callback_number=number),
        }
        if number is not None:
            steps["abuse counters"] = lambda: self.anti_fraud.forget(
                number, continue_as=self._limit_key
            )
        failed: list[str] = []
        for name, step in steps.items():
            try:
                step()
            except Exception:  # noqa: BLE001 - any failure must reach the caller as "not deleted"
                failed.append(name)
        try:
            # May wait for a text that is being sent, so not on the event loop.
            await asyncio.to_thread(self.sms.forget, call_id=call_id, to=number)
        except Exception:  # noqa: BLE001 - as above
            failed.append("texts")
        if self.caller_key is not None:
            # May wait for a note that is being sent, to say truly who has it.
            note = await self.notes.forget(self.caller_key)
            self.crew_has_note = note or self.crew_has_note
        if failed:
            # The error text could contain the number or a path. It is not logged.
            logger.error("forget-me request failed for: %s", ", ".join(failed))
            return False
        logger.info("forget-me request completed")
        return True

    def forget_reply(self, worked: bool) -> str:
        """What the Captain says once ``forget_caller`` has returned."""

        found_all = self.caller_key is not None
        reply = FORGOTTEN if found_all else FORGOTTEN_HIDDEN_NUMBER
        spoken = (reply if worked else FORGET_FAILED)[self.language]
        if self.crew_has_note is None:
            return spoken
        crew = CREW_HAS_NOTE if self.crew_has_note == "sent" else CREW_MAY_HAVE_NOTE
        return f"{spoken} {crew[self.language]}"

    def record_turn(self, role: str, content: str) -> None:
        """Add one line to the call history, unless the caller asked to be forgotten."""

        if not self.forgotten:
            self.history.append({"role": role, "content": content})

    def checkpoint(self, session_id: str) -> SessionSnapshot | None:
        """Save language, history, and the narration cursor for a reconnect."""

        if self.forgotten:
            return None
        cursor = None if self.narration is None else self.narration.cursor
        return self.sessions.save(
            session_id,
            language=self.bcp47,
            history=self.history,
            cursor=cursor,
            caller_hash=self.caller_key,
        )

    async def restore_session(self, session_id: str) -> bool:
        """Load a reconnect checkpoint into this call. Does not speak it."""

        if self.forgotten:
            return False
        snapshot = self.sessions.restore(session_id)
        if snapshot is None or self.snapshot_dir is None:
            return False
        short = normalize_language(snapshot.language)
        self.language = short
        self._persona = Captain(self._gate, language=short)
        self.history = [
            {"role": turn.role, "content": turn.content} for turn in snapshot.history
        ]
        self.reopen_callback_question()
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
        if self._limit_key is not None:
            self.anti_fraud.forget(self._limit_key)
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
        browser: bool,
        offer_allowed: bool = True,
    ) -> _Draft:
        if browser and not offer_allowed:
            spoken = MONEY_REFUSAL_ONLY[self.language]
        elif browser:
            spoken = BROWSER_MONEY_REFUSALS[self.language]
            self._show_membership_link()
        else:
            spoken = self._persona.reply(text)
        delivery = None if refuses_text(text) else self._send_link(call_id, sms_to)
        if delivery is not None:
            spoken = f"{spoken} {_SMS_NOTE[self.language]}"
        if self.forgotten and not browser:
            spoken = f"{spoken} {_FORGOTTEN_NO_CONTACT[self.language]}"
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

    def _crew_line(self, line: Mapping[str, str], *, crew_transfer: bool = False) -> _Draft:
        """Say one fixed line about the crew, without the model."""

        guard = guard_spoken_reply(
            line[self.language], verified_expedition_facts(), lang=self.language
        )
        transparency = _mark(guard.text, source="handoff", model=None, engine="handoff")
        return _Draft(
            text=guard.text,
            guard=guard,
            transparency=transparency,
            model_transparency=transparency,
            crew_transfer=crew_transfer,
        )

    def _ask_for_callback(self, number: str | None) -> _Draft:
        """Ask before the caller's number goes to the crew."""

        if not self.notes.ready or number is None or self.caller_key is None:
            return self._crew_line(CALLBACK_UNAVAILABLE)
        if self.crew_has_note is not None or not self.notes.open_to(self.caller_key):
            return self._crew_line(CALLBACK_LIMIT)
        self.answer_window = _NOT_HEARD
        return self._crew_line(CALLBACK_ASK)

    async def _send_callback_note(
        self, answer_window: tuple[float, float], number: str | None
    ) -> _Draft:
        """After a clear yes: send the note, or ask again if the question was not heard."""

        opens, closes = answer_window
        if not opens <= monotonic() < closes or number is None or self.caller_key is None:
            return self._ask_for_callback(number)
        result = await self.notes.send(self.caller_key, number, self.language)
        if result == "limit":
            return self._crew_line(CALLBACK_LIMIT)
        return self._tell_note(result, CALLBACK_SENT if result == "sent" else CALLBACK_UNSURE)

    @property
    def note_untold(self) -> bool:
        """True when a note was, or is being, sent and the caller has not heard so."""

        return self.caller_key is not None and self.notes.is_untold(self.caller_key)

    async def _note_news(self) -> _Draft:
        """He was cut off while the note was being sent, so he first says who has it."""

        assert self.caller_key is not None
        result = await self.notes.outcome(self.caller_key)
        lines = {"sent": CREW_HAS_NOTE, "unsure": CREW_MAY_HAVE_NOTE}
        return self._tell_note(result, lines.get(result, CALLBACK_UNSURE))

    def _tell_note(self, result: NoteResult, line: Mapping[str, str]) -> _Draft:
        if result != "refused":
            self.crew_has_note = result
        draft = self._crew_line(line)
        self._telling_note = (result, draft.text)
        return draft

    def _no_callback(self, text: str, number: str | None) -> _Draft | None:
        """Any answer but a clear yes: nothing is sent and nothing is kept.

        ``None`` means that the caller asked for something else, to handle as usual.
        """

        said = fold(text)
        if wants_handoff(text):
            return None
        if _CLEAR_NO.fullmatch(said):
            return self._crew_line(CALLBACK_NO)
        if _SAY_AGAIN.fullmatch(said):
            return self._ask_for_callback(number)
        if len(said.split()) < 4 or _HESITATES.fullmatch(said):
            return self._crew_line(CALLBACK_UNCLEAR)
        return None

    def take_question(self) -> tuple[float, float] | None:
        """Close the open question. Only the very next thing the caller says answers it."""

        window, self.answer_window = self.answer_window, None
        return window

    def reply_said(self, *, after_seconds: float = 0.0) -> None:
        """The whole reply went out. ``after_seconds``: what is played before it."""

        if self.answer_window is not None:
            now = monotonic() + after_seconds
            self.answer_window = (now + _HEARING_SECONDS, now + _ANSWER_SECONDS)
        if self._telling_note and self.caller_key is not None:
            self.notes.told(self.caller_key)

    def reply_cut(self, heard: str) -> None:
        """The caller spoke over him. A yes counts only if the question was heard."""

        if self._telling_note is not None and self.caller_key is not None and not self.forgotten:
            result, line = self._telling_note
            # The last sentence is an extra. Twice is enough for someone who talks on.
            sentences = re.split(r"(?<=\.) ", line)
            needed = " ".join(sentences[:-1] or sentences)
            # Other words, such as the film, mean that this line was over.
            missed = fold(needed) not in fold(heard) and fold(heard) in fold(line)
            if missed and self._note_repeats < 2:
                self._note_repeats += 1
                self.notes.tell_again(self.caller_key, result)
            self._telling_note = None
        if self.answer_window is None:
            return
        question = CALLBACK_ASK[self.language].split("?")[0]
        if fold(question) in fold(heard):
            now = monotonic()
            self.answer_window = (now, now + _ANSWER_SECONDS)
        else:
            self.answer_window = _NOT_HEARD

    def reopen_callback_question(self) -> None:
        """After a dropped line, a yes makes him ask again. It does not send."""

        if self.history and self.history[-1]["role"] == "assistant":
            last = fold(self.history[-1]["content"])
            if last and fold(CALLBACK_ASK[self.language]).startswith(last):
                self.answer_window = _NOT_HEARD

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

    def _forgotten_no_contact(self) -> _Draft:
        spoken = _FORGOTTEN_NO_CONTACT[self.language]
        guard = guard_spoken_reply(spoken, verified_expedition_facts(), lang=self.language)
        transparency = _mark(guard.text, source="forget-me", model=None, engine="forget-me")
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
        logger.info("caller asked for data that is not in the logbook")
        return self._logbook_answer(_UNAVAILABLE_REPLY[self.language])

    def _logbook_answer(self, spoken: str) -> _Draft:
        guard = guard_spoken_reply(spoken, verified_expedition_facts(), lang=self.language)
        transparency = _mark(guard.text, source="logbook", model=None, engine="logbook")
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
        # A refused date takes its sentence with it. When the question is about
        # time, wait for whole sentences, so the caller never hears half of one.
        whole_sentences = asks_when(text)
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
                candidate = releasable_prefix(raw_so_far, whole_sentences=whole_sentences)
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

    def _detour(self, question: str, answer: str) -> DetourTurn | None:
        narration = self.narration
        if self.forgotten or narration is None or not question.strip() or not answer.strip():
            return None
        try:
            return narration.detour(question, answer)
        except RuntimeError:
            logger.info("narration detour skipped")
            return None

    def _remember(self, caller_id: str, user: str, assistant: str) -> None:
        stored_user = self.stored_user_text(user)
        stored_assistant = redact_stored_text(assistant)
        self.record_turn("user", stored_user)
        self.record_turn("assistant", stored_assistant)
        self.persist_caller(caller_id, stored_assistant)

    def persist_caller(self, caller_id: str, summary: str) -> None:
        """Write caller memory when a salt is configured and the film has a cursor.

        A hidden number gets no record: everybody who hides theirs would share it.
        """

        if self.forgotten or not self._persist_memory or caller_id.startswith("client:"):
            return
        if not identifies_one_caller(caller_id):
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
