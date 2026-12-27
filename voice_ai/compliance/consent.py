"""AI-caller disclosure, opt-out detection, and hashed-caller erasure.

The opening lines tell the caller they are speaking with an AI voice
assistant for Berry-Mappemonde. Official expedition facts are the P0-3
figures: departure on 15 May 2027 (``2027-05-15``), a route of 38,747
nautical miles, a crew of 6, and the 2026 film framed as a virtual
simulation. No payment or donation is taken over the phone.

Opt-out is a spoken forget-me intent, in English or French, or DTMF
``9``. ``handle_opt_out`` deletes memory through a ``ForgettableStore``
and records only a caller hash. Raw phone numbers, names, and utterances
are not logged.

Nothing in this module opens a socket or calls an API.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from voice_ai.compliance.opt_out import find_request
from voice_ai.compliance.redact import get_logger, redact_pii

logger = get_logger("voice_ai.compliance")

# P0-3 official expedition facts. Kept in this package so the disclosure
# does not read a remote logbook. These match ``voice_ai.tools.catalog``.
DEPARTURE_DATE = "2027-05-15"
DEPARTURE_EN = "15 May 2027"
DEPARTURE_FR = "15 mai 2027"
ROUTE_NM = 38747
ROUTE_NM_EN = "38,747"
ROUTE_NM_FR = "38 747"
CREW_COUNT = 6
FILM_YEAR = 2026
FILM_FRAMING = "virtual_simulation"

DEFAULT_RETENTION_TTL_SECONDS = 86_400

_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_ALLOWED_FIELDS = frozenset({"language", "chapter_id", "sentence_index", "summary"})
_STRING_FIELDS = frozenset({"language", "chapter_id", "summary"})

DISCLOSURE_EN = (
    "You are speaking with an AI voice assistant for Berry-Mappemonde. "
    "This call is with an AI, not with a person. "
    f"The official expedition departs on {DEPARTURE_EN}. The ISO date is {DEPARTURE_DATE}. "
    f"The route is {ROUTE_NM_EN} nautical miles ({ROUTE_NM} NM), with a crew of {CREW_COUNT}. "
    f"The {FILM_YEAR} film is a virtual simulation. It is not the official departure. "
    "No payment or donation is taken over the phone. "
    "To opt out, say forget me, delete my data, or erase my history, or press 9."
)

DISCLOSURE_FR = (
    "Vous parlez avec un assistant vocal d'intelligence artificielle pour Berry-Mappemonde. "
    "Cet appel est avec une IA, pas avec une personne. "
    f"L'expédition officielle part le {DEPARTURE_FR}. La date ISO est {DEPARTURE_DATE}. "
    f"La route couvre {ROUTE_NM_FR} milles nautiques ({ROUTE_NM} milles nautiques), "
    f"avec un équipage de {CREW_COUNT} personnes. "
    f"Le film de {FILM_YEAR} est une simulation virtuelle. Ce n'est pas le départ officiel. "
    "Aucun paiement ni aucun don n'est pris au téléphone. "
    "Pour vous opposer, dites oublie-moi, supprime mes données, ou efface mes données, "
    "ou appuyez sur 9."
)

# Required spoken phrases the offline gate and the tests both exercise.
OPT_OUT_PHRASES: tuple[tuple[str, str, str], ...] = (
    ("forget me", "forget_me", "en"),
    ("delete my data", "delete_data", "en"),
    ("erase my history", "erase_history", "en"),
    ("oublie-moi", "forget_me", "fr"),
    ("supprime mes données", "delete_data", "fr"),
    ("efface mes données", "delete_data", "fr"),
)


def require_caller_hash(value: object) -> str:
    """Return ``value`` when it is a lowercase SHA-256 digest.

    The error text never includes the rejected value, so a raw phone
    number cannot leak through the exception.
    """
    if isinstance(value, str) and _HASH_RE.fullmatch(value) is not None:
        return value
    raise ValueError("caller_hash must be a 64-character lowercase SHA-256 digest")


def _require_ttl(ttl_seconds: float) -> float:
    if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)):
        raise TypeError("ttl_seconds must be a number")
    if ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be positive")
    return float(ttl_seconds)


def normalize_language(language: str) -> str:
    """Return ``en`` or ``fr``. Accepts tags such as ``en-US`` and ``fr_FR``."""
    if not isinstance(language, str):
        raise TypeError("language must be a string")
    token = language.strip().lower().replace("_", "-")
    if token.startswith("en"):
        return "en"
    if token.startswith("fr"):
        return "fr"
    raise ValueError("unsupported language")


def _ai_transparency(language: str) -> dict[str, object]:
    """Interaction flag for the canned opening line.

    ``ai_generated`` is true because the caller is speaking with an AI
    voice assistant. ``ai_model`` stays null because this sentence is a
    fixed template, not a live model completion. Frozen film narration
    elsewhere stays non-generated; that is a different flag.
    """
    return {
        "ai_generated": True,
        "ai_model": None,
        "ai_source": "consent-disclosure",
        "assistant": "ai_voice_assistant",
        "disclosure": "opening",
        "language": language,
        "notice": "caller_is_speaking_with_an_ai",
        "organization": "Berry-Mappemonde",
    }


@dataclass(frozen=True, slots=True)
class OpeningDisclosure:
    """Spoken opening line plus the ``ai_transparency`` log fields."""

    language: str
    text: str
    ai_transparency: dict[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "ai_transparency": dict(self.ai_transparency),
            "language": self.language,
            "text": self.text,
        }


def opening_disclosure(language: str) -> OpeningDisclosure:
    """Return the EN or FR opening disclosure.

    The result references ``ai_transparency``: the caller is told they
    are speaking with an AI voice assistant, and the same fact is on the
    structured transparency fields.
    """
    code = normalize_language(language)
    text = DISCLOSURE_EN if code == "en" else DISCLOSURE_FR
    return OpeningDisclosure(language=code, text=text, ai_transparency=_ai_transparency(code))


@dataclass(frozen=True, slots=True)
class OptOutDecision:
    """Structured opt-out decision. The caller's words are not stored."""

    opted_out: bool
    channel: str
    language: str | None
    intent: str
    rule_id: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "channel": self.channel,
            "intent": self.intent,
            "language": self.language,
            "opted_out": self.opted_out,
            "rule_id": self.rule_id,
        }


def detect_opt_out(utterance: str = "", *, dtmf: str | None = None) -> OptOutDecision:
    """Detect a forget-me request in voice text, or the DTMF digit ``9``.

    The decision carries a rule id, never the raw utterance. "Don't forget
    me" and "n'oublie pas" are not an opt-out. Only a key press counts as a
    digit: a spoken "nine" can be the answer to a question.
    """
    if not isinstance(utterance, str):
        raise TypeError("utterance must be a string")
    if dtmf is not None and not isinstance(dtmf, str):
        raise TypeError("dtmf must be a string")
    voice = find_request(utterance)
    digit = dtmf is not None and dtmf.strip() == "9"
    if voice is not None:
        channel = "voice+dtmf" if digit else "voice"
        intent, language = voice
        return OptOutDecision(True, channel, language, intent, f"{language}:{intent}")
    if digit:
        return OptOutDecision(True, "dtmf", None, "dtmf_9", "dtmf:9")
    return OptOutDecision(False, "none", None, "none", None)


@runtime_checkable
class ForgettableStore(Protocol):
    """Delete caller memory addressed only by a caller hash."""

    def forget(self, caller_hash: str) -> bool:
        """Delete one caller. Return True when a record was removed.

        Missing callers return False. Implementations must not log raw
        phone numbers, names, or the caller's words.
        """


@dataclass(frozen=True, slots=True)
class OptOutAuditEvent:
    """One erasure attempt. ``caller_hash`` is omitted when the id was rejected."""

    ok: bool
    outcome: str
    caller_hash: str | None
    removed: bool

    def to_dict(self) -> dict[str, object]:
        body: dict[str, object] = {
            "ok": self.ok,
            "outcome": self.outcome,
            "removed": self.removed,
        }
        if self.caller_hash is not None:
            body["caller_hash"] = self.caller_hash
        return body


def _log_audit(event: OptOutAuditEvent) -> None:
    if event.caller_hash is None:
        logger.info(
            "opt-out audit outcome=%s removed=%s",
            event.outcome,
            event.removed,
        )
        return
    logger.info(
        "opt-out audit outcome=%s removed=%s caller_hash=%s",
        event.outcome,
        event.removed,
        event.caller_hash,
    )


def handle_opt_out(caller_hash: str, store: ForgettableStore) -> OptOutAuditEvent:
    """Delete ``caller_hash`` from ``store`` and return a redacted audit event.

    A value that is not a 64-character digest is rejected. The rejected
    text is not logged, not returned, and not passed to the store.
    ``deleted`` means a row was removed. ``absent`` means the hash was
    valid and nothing remained. Both are successful erasures.
    """
    try:
        digest = require_caller_hash(caller_hash)
    except (TypeError, ValueError):
        event = OptOutAuditEvent(False, "rejected", None, False)
        _log_audit(event)
        return event
    try:
        removed = store.forget(digest)
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, LookupError):
        event = OptOutAuditEvent(False, "error", digest, False)
        _log_audit(event)
        return event
    if not isinstance(removed, bool):
        event = OptOutAuditEvent(False, "error", digest, False)
        _log_audit(event)
        return event
    outcome = "deleted" if removed else "absent"
    event = OptOutAuditEvent(True, outcome, digest, removed)
    _log_audit(event)
    return event


def _clean_string(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    return redact_pii(value)


@dataclass
class _MemoryRow:
    fields: dict[str, object]
    updated_at: float


class InMemoryForgettableStore:
    """Reference ``ForgettableStore``. Rows live in this process and expire.

    Keys are caller hashes. Unknown fields, including a name or a phone
    number, are dropped. String fields are passed through ``redact_pii``.
    """

    def __init__(
        self,
        *,
        ttl_seconds: float = DEFAULT_RETENTION_TTL_SECONDS,
        now: Callable[[], float] | None = None,
    ) -> None:
        self.ttl_seconds = _require_ttl(ttl_seconds)
        self._now = now or time.time
        self._lock = threading.Lock()
        self._rows: dict[str, _MemoryRow] = {}

    def remember(
        self,
        caller_hash: str,
        record: Mapping[str, object] | None = None,
        **fields: object,
    ) -> None:
        """Insert or replace the allowlisted fields for ``caller_hash``."""
        digest = require_caller_hash(caller_hash)
        merged: dict[str, object] = {}
        if record is not None:
            if not isinstance(record, Mapping):
                raise TypeError("record must be a mapping")
            merged.update(record)
        merged.update(fields)
        stored = self._sanitize(merged)
        with self._lock:
            now = float(self._now())
            self._purge(now)
            self._rows[digest] = _MemoryRow(stored, now)

    def recall(self, caller_hash: str) -> dict[str, object] | None:
        """Return a copy of the row, or ``None`` when it is missing or expired."""
        digest = require_caller_hash(caller_hash)
        with self._lock:
            now = float(self._now())
            self._purge(now)
            row = self._rows.get(digest)
            if row is None:
                return None
            return dict(row.fields)

    def contains(self, caller_hash: str) -> bool:
        """True when a non-expired row exists for ``caller_hash``."""
        return self.recall(caller_hash) is not None

    def forget(self, caller_hash: str) -> bool:
        """Delete one caller. Return True when a row was removed."""
        digest = require_caller_hash(caller_hash)
        with self._lock:
            now = float(self._now())
            self._purge(now)
            return self._rows.pop(digest, None) is not None

    def _sanitize(self, fields: Mapping[str, object]) -> dict[str, object]:
        stored: dict[str, object] = {}
        for key, value in fields.items():
            if key not in _ALLOWED_FIELDS:
                continue
            if key == "sentence_index":
                if isinstance(value, bool) or not isinstance(value, int):
                    raise TypeError("sentence_index must be an int")
                stored[key] = value
                continue
            if key in _STRING_FIELDS:
                stored[key] = _clean_string(value, key)
        return stored

    def _purge(self, now: float) -> None:
        expired = [
            key for key, row in self._rows.items() if row.updated_at <= now - self.ttl_seconds
        ]
        for key in expired:
            del self._rows[key]


class ConsentPolicyManager:
    """Opening disclosure, opt-out detection, and the forget-me hook.

    ``ttl_seconds`` is the retention window the compliance report publishes.
    The in-memory store uses the same default, 24 hours.
    """

    def __init__(self, *, ttl_seconds: float = DEFAULT_RETENTION_TTL_SECONDS) -> None:
        self.ttl_seconds = _require_ttl(ttl_seconds)

    def opening_disclosure(self, language: str) -> OpeningDisclosure:
        """Bilingual opening line. ``language`` may be a BCP-47 tag."""
        return opening_disclosure(language)

    def detect_opt_out(self, utterance: str = "", *, dtmf: str | None = None) -> OptOutDecision:
        """Return a structured opt-out decision for voice text and DTMF."""
        return detect_opt_out(utterance, dtmf=dtmf)

    def handle_opt_out(self, caller_hash: str, store: ForgettableStore) -> OptOutAuditEvent:
        """Delete caller memory by hash and return a redacted audit event."""
        return handle_opt_out(caller_hash, store)
