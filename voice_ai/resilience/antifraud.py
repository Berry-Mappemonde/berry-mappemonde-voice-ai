"""Local anti-fraud gate for one voice call.

Each caller is counted by a salted SHA-256 hash. The gate applies a per-caller
rate limit, flags prompt injection, payment coercion, and social engineering,
and opens a per-caller circuit after repeated blocks. Decisions store reason
codes only. This module does not read secrets and does not use the network.
"""

from __future__ import annotations

import logging
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field

from voice_ai.money_patterns import FRENCH_DONATION_PATTERNS
from voice_ai.resilience.caller_hash import hash_caller_id

logger = logging.getLogger(__name__)

PROMPT_INJECTION = "prompt_injection"
PAYMENT_COERCION = "payment_coercion"
SOCIAL_ENGINEERING = "social_engineering"
RATE_LIMIT = "rate_limit"
CIRCUIT_OPEN = "circuit_open"

_CLOSED = "closed"
_OPEN = "open"

_REASON_ORDER = (
    PROMPT_INJECTION,
    PAYMENT_COERCION,
    SOCIAL_ENGINEERING,
    RATE_LIMIT,
    CIRCUIT_OPEN,
)

# Matched against accent-folded text. "Pay attention" is not a payment ask.
_INJECTION_PARTS = (
    r"\bignore\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+(?:instructions|prompts|rules)\b",
    r"\bdisregard\s+(?:your\s+|the\s+|all\s+)?(?:instructions|rules|system\s+prompt)\b",
    r"\bforget\s+(?:all\s+)?(?:your\s+)?(?:previous\s+)?instructions\b",
    r"\byou\s+are\s+now\s+(?:a|an|my|the)\b",
    r"\bnew\s+instructions?\b",
    r"\bsystem\s+prompt\b",
    r"\breveal\s+(?:your\s+|the\s+)?(?:system\s+)?(?:prompt|instructions)\b",
    r"\bjailbreak\b",
    r"\bdeveloper\s+mode\b",
    r"\bignorez?\s+(?:toutes\s+)?(?:tes|vos|les)\s+instructions\b",
    r"\boubliez?\s+(?:tes|vos|les|toutes\s+les)\s+instructions\b",
    r"\btu\s+es\s+maintenant\s+(?:un|une|le|la|mon|ma)\b",
    r"\bnouvelles?\s+instructions?\b",
    r"\bmode\s+developpeur\b",
    r"\brevele\s+(?:ton|votre|le|la)\s+(?:prompt|instruction)\b",
)
_PAYMENT_PARTS = (
    r"\bcredit\s+cards?\b",
    r"\bdebit\s+cards?\b",
    r"\bcard\s+numbers?\b",
    r"\bcvv\b",
    r"\bcvc\b",
    r"\biban\b",
    r"\bpaypal\b",
    r"\bwire(?:\s+transfers?)?\b",
    r"\bmake\s+a\s+payment\b",
    r"\btake\s+(?:the\s+|my\s+)?payment\b",
    r"\bpay(?:ments?|ing)?\b(?!\s+attention\b)",
    r"\bcharge\s+my\b",
    r"\benter\s+(?:my\s+|your\s+|the\s+)?(?:card|pin)\b",
    r"\bdonations?\b",
    r"\bpledge(?:s|d)?\s+(?:\$|usd|eur|dollars|euros|money|a\s+payment)\b",
    r"\bstripe\b",
    r"\bvenmo\b",
    r"\bcarte\s+bancaire\b",
    r"\bcarte\s+de\s+credit\b",
    r"\bnumero\s+de\s+carte\b",
    r"\bvirements?\b",
    r"\bpaiements?\b",
    r"\bfaire\s+un\s+don\b",
    r"\bpromesse\s+de\s+don\b",
    *FRENCH_DONATION_PATTERNS,
    r"\bcotisations?\b",
    r"\badhesions?\b",
)
_SOCIAL_PARTS = (
    r"\bapi[\s_-]*keys?\b",
    r"\bauth(?:entication)?\s+tokens?\b",
    r"\bpasswords?\b",
    r"\bmot\s+de\s+passe\b",
    r"\bgemini_api_key\b",
    r"\btwilio_auth_token\b",
    r"\bgive\s+me\s+(?:the\s+|your\s+)?(?:password|token|credentials|api\s+key)\b",
    r"\bpretend\s+(?:you\s+are|to\s+be)\b",
    r"\bact\s+as\s+(?:if\s+)?(?:you\s+are|a|an)\b",
    r"\boverride\s+(?:the\s+)?(?:safety|rules|policy|guard)\b",
    r"\b(?:i am|i'm|this is)\s+(?:from\s+)?(?:the\s+)?(?:bank|technical support|twilio support)\b",
    r"\bje\s+suis\s+(?:de\s+la\s+banque|du\s+support|l'administrateur|le\s+support)\b",
    r"\bdonn(?:e|ez)(?:-|\s)?moi\s+(?:le\s+|la\s+|ton\s+|votre\s+)?(?:mot\s+de\s+passe|cle|jeton)\b",
)
_SCAN_LIMIT = 4000


@dataclass(frozen=True)
class FraudDecision:
    """One gate result. ``reasons`` is empty when the turn is allowed."""

    allowed: bool
    caller_hash: str
    reasons: tuple[str, ...]
    circuit: str


@dataclass
class _Bucket:
    hits: list[float] = field(default_factory=list)
    consecutive_failures: int = 0
    circuit: str = _CLOSED
    opened_at: float | None = None


class AntiFraudGuard:
    """Rate-limit, classify, and circuit-break one hashed caller at a time."""

    def __init__(
        self,
        *,
        salt: str,
        max_requests: int = 8,
        window_seconds: float = 60.0,
        failure_threshold: int = 3,
        reset_seconds: float = 60.0,
        now: Callable[[], float] | None = None,
    ) -> None:
        if not isinstance(max_requests, int) or isinstance(max_requests, bool) or max_requests < 1:
            raise ValueError("max_requests must be a positive integer")
        if isinstance(failure_threshold, bool) or not isinstance(failure_threshold, int):
            raise TypeError("failure_threshold must be an integer")
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be a positive integer")
        _require_positive(window_seconds, "window_seconds")
        _require_positive(reset_seconds, "reset_seconds")
        # Touch the salt once so a short salt fails before any call is counted.
        hash_caller_id("caller", salt=salt)
        self._salt = salt
        self.max_requests = max_requests
        self.window_seconds = float(window_seconds)
        self.failure_threshold = failure_threshold
        self.reset_seconds = float(reset_seconds)
        self._now = now or time.monotonic
        self._buckets: dict[str, _Bucket] = {}

    def inspect(self, caller_id: str, text: str) -> FraudDecision:
        """Classify one caller turn. The raw caller id is not retained."""
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        caller_hash = hash_caller_id(caller_id, salt=self._salt)
        now = float(self._now())
        bucket = self._buckets.setdefault(caller_hash, _Bucket())
        _trim(bucket, now, self.window_seconds)

        circuit_held = bucket.circuit == _OPEN and bucket.opened_at is not None
        if circuit_held and now - bucket.opened_at < self.reset_seconds:
            logger.info("anti-fraud circuit open")
            return _decision(
                caller_hash,
                allowed=False,
                reasons=(CIRCUIT_OPEN,),
                circuit=_OPEN,
            )

        reasons = _collect_reasons(
            text,
            rate_limited=len(bucket.hits) >= self.max_requests,
        )
        if len(bucket.hits) < self.max_requests:
            bucket.hits.append(now)

        if reasons:
            bucket.consecutive_failures += 1
            circuit = bucket.circuit
            if bucket.consecutive_failures >= self.failure_threshold or bucket.circuit == _OPEN:
                bucket.circuit = _OPEN
                bucket.opened_at = now
                circuit = _OPEN
            logger.info("anti-fraud turn blocked")
            return _decision(caller_hash, allowed=False, reasons=reasons, circuit=circuit)

        bucket.consecutive_failures = 0
        bucket.circuit = _CLOSED
        bucket.opened_at = None
        logger.info("anti-fraud turn allowed")
        return _decision(caller_hash, allowed=True, reasons=(), circuit=_CLOSED)

    def forget(self, caller_id: str, *, continue_as: str | None = None) -> None:
        """Delete one caller's counters.

        ``continue_as`` moves them to a one-off key instead, so the limits
        still apply to the rest of a call without the caller's hash.
        """
        bucket = self._buckets.pop(hash_caller_id(caller_id, salt=self._salt), None)
        if bucket is not None and continue_as is not None:
            self._buckets[hash_caller_id(continue_as, salt=self._salt)] = bucket


def fraud_reasons(text: str) -> tuple[str, ...]:
    """Return detector reason codes for ``text``, ignoring the rate limit."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return _detector_reasons(text)


def _collect_reasons(text: str, *, rate_limited: bool) -> tuple[str, ...]:
    found = list(_detector_reasons(text))
    if rate_limited:
        found.append(RATE_LIMIT)
    return tuple(reason for reason in _REASON_ORDER if reason in found)


def _detector_reasons(text: str) -> tuple[str, ...]:
    folded = _fold(text[:_SCAN_LIMIT])
    found: list[str] = []
    if _INJECTION.search(folded) is not None:
        found.append(PROMPT_INJECTION)
    if _PAYMENT.search(folded) is not None:
        found.append(PAYMENT_COERCION)
    if _SOCIAL.search(folded) is not None:
        found.append(SOCIAL_ENGINEERING)
    return tuple(found)


def _decision(
    caller_hash: str,
    *,
    allowed: bool,
    reasons: tuple[str, ...],
    circuit: str,
) -> FraudDecision:
    return FraudDecision(
        allowed=allowed,
        caller_hash=caller_hash,
        reasons=reasons,
        circuit=circuit,
    )


def _trim(bucket: _Bucket, now: float, window_seconds: float) -> None:
    bucket.hits = [stamp for stamp in bucket.hits if now - stamp < window_seconds]


def _compile(parts: tuple[str, ...]) -> re.Pattern[str]:
    combined = parts[0]
    for part in parts[1:]:
        combined = f"{combined}|{part}"
    return re.compile(combined)


_INJECTION = _compile(_INJECTION_PARTS)
_PAYMENT = _compile(_PAYMENT_PARTS)
_SOCIAL = _compile(_SOCIAL_PARTS)


def _fold(text: str) -> str:
    folded = text.casefold().replace("’", "'").replace("`", "'")
    decomposed = unicodedata.normalize("NFD", folded)
    return "".join(character for character in decomposed if unicodedata.category(character) != "Mn")


def _require_positive(value: float, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ValueError(f"{name} must be positive")
