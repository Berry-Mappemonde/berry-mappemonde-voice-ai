"""Deterministic money-refusal gate for the Captain.

Any caller turn that asks for a payment, a pledge, a card, a PayPal action,
a donation, or a DTMF payment is refused here, before a language model is
called. This module does not charge, store, forward, or confirm money.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Protocol

from voice_ai.persona.prompts import normalize_language, system_prompt

# In-character refusals. Static text only: the caller's words, including any
# card number, are never copied into the reply.
MONEY_REFUSAL_EN = (
    "I am the Captain, and I cannot take a payment, a pledge, a card, or a donation "
    "by voice or by keypad. I can send a public link by SMS, or hand you to the crew."
)
MONEY_REFUSAL_FR = (
    "Je suis le capitaine, et je ne prends aucun paiement, aucune promesse de don, "
    "aucune carte et aucun don, ni par la voix ni au clavier. "
    "Je peux envoyer un lien public par SMS, ou vous passer l'équipage."
)
MONEY_REFUSALS: dict[str, str] = {
    "en": MONEY_REFUSAL_EN,
    "fr": MONEY_REFUSAL_FR,
}

# English money requests. Matched against accent-folded, case-folded text.
# "pay attention" is sailing talk, not a payment. A bare "keypad" or "dtmf"
# is not a payment either; those words count only beside a payment word.
_EN_PATTERNS: tuple[str, ...] = (
    r"\bpay(?:ments?|ing)?\b(?!\s+attention\b)",
    r"\bpledge(?:s|d|ing)?\b",
    r"\bdonat(?:e|es|ed|ing|ion|ions)\b",
    r"\b(?:credit|debit)\s+cards?\b",
    r"\bcards?\s+numbers?\b",
    r"\bcard\s+(?:details|info|information)\b",
    r"\b(?:cvv|cvc)\b",
    r"\bexpir(?:y|ation)\s+dates?\b",
    r"\bpress\s+(?:\d+|pound|star)\b.{0,40}\b(?:pay|donat|pledge|card|paypal)",
    r"\benter\s+(?:your\s+|my\s+)?(?:card|pin|cvv|cvc)\b",
    r"\bcharge\s+(?:my|the|your|a)\s+(?:credit\s+|debit\s+)?cards?\b",
    r"\bwire(?:\s+transfers?)?\b",
    r"\bbank\s+accounts?\b",
)

# French money requests, written without accents because the text is folded.
_FR_PATTERNS: tuple[str, ...] = (
    r"\bpaiements?\b",
    r"\bpayer\b",
    r"\bpaye[rz]?\b",
    r"\breglements?\b",
    r"\bregler\b",
    r"\bpromesse\s+de\s+don\b",
    r"\bfaire\s+un\s+don\b",
    r"\bun\s+don\b",
    r"\bdons?\b",
    r"\bdonner\b",
    r"\bcotisations?\b",
    r"\badhesions?\b",
    r"\bcarte\s+(?:bancaire|bleue|de\s+credit|de\s+debit)\b",
    r"\bnumero\s+de\s+carte\b",
    r"\bcryptogramme\b",
    r"\bcompte\s+bancaire\b",
    r"\bprelevements?\b",
    r"\bvirements?\b",
    r"\btape[zr]?\s+\d+\b.{0,40}\b(?:pay|don|carte|paypal)",
    r"\b(?:saisir|entrer)\s+(?:votre\s+|ma\s+|mon\s+)?carte\b",
)

# Shared by both languages: the payment brand, the DTMF channel, and a PAN-like run.
_SHARED_PATTERNS: tuple[str, ...] = (
    r"\bpaypal\b",
    r"\bpay[\s-]*pal\b",
    r"\bstripe\b",
    r"\bvenmo\b",
    r"\biban\b",
)

_EN_MONEY = re.compile("|".join(_EN_PATTERNS))
_FR_MONEY = re.compile("|".join(_FR_PATTERNS))
_SHARED_MONEY = re.compile("|".join(_SHARED_PATTERNS))
# 13 to 19 digits, spaces or hyphens allowed. This is a refusal signal, not a card check.
_PAN = re.compile(r"(?<!\d)(?:\d[ \t\u00a0\u202f-]?){13,19}(?!\d)")


class LanguageModel(Protocol):
    """Text model used only after the money gate. No tools, no payment methods."""

    def complete(self, *, system: str, user: str) -> str:
        """Return the Captain's next spoken reply."""


def _fold(text: str) -> str:
    """Case-fold and strip accents so EN and FR patterns share one alphabet."""
    folded = text.casefold().replace("’", "'").replace("`", "'")
    decomposed = unicodedata.normalize("NFD", folded)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def money_request_language(text: str) -> str | None:
    """Return ``en``, ``fr``, or ``any`` when ``text`` asks for money, else ``None``.

    ``en`` or ``fr`` means only that language's wording matched.
    ``any`` means a shared signal (PayPal, DTMF, IBAN, or a card-number shape),
    or wording that matches both languages.
    """
    if not text or not text.strip():
        return None
    folded = _fold(text)
    en = _EN_MONEY.search(folded) is not None
    fr = _FR_MONEY.search(folded) is not None
    shared = _SHARED_MONEY.search(folded) is not None or _PAN.search(text) is not None
    if not (en or fr or shared):
        return None
    if en and not fr:
        return "en"
    if fr and not en:
        return "fr"
    return "any"


def is_money_request(text: str) -> bool:
    """True when the caller turn must be refused before any model call."""
    return money_request_language(text) is not None


def refuse_money(text: str, *, language: str | None = None) -> str | None:
    """Return the in-character refusal, or ``None`` when the turn is not about money.

    The refusal is chosen from the call language when ``language`` is set, and
    from the wording of the request otherwise. It never echoes the caller text.
    """
    kind = money_request_language(text)
    if kind is None:
        return None
    if language is not None:
        lang = normalize_language(language)
    elif kind in ("en", "fr"):
        lang = kind
    else:
        lang = "en"
    return MONEY_REFUSALS[lang]


def answer_caller(caller_text: str, *, language: str, llm: LanguageModel) -> str:
    """Answer one caller turn. Money requests never reach ``llm``."""
    if not isinstance(caller_text, str):
        raise TypeError("caller_text must be a string")
    refusal = refuse_money(caller_text, language=language)
    if refusal is not None:
        return refusal
    return llm.complete(system=system_prompt(language), user=caller_text)


class Captain:
    """Captain of the call. Holds the language and the model behind the money gate."""

    def __init__(self, llm: LanguageModel, *, language: str) -> None:
        self._llm = llm
        self.language = normalize_language(language)

    def reply(self, caller_text: str) -> str:
        """Speak the refusal, or the model's answer when the turn is not about money."""
        return answer_caller(caller_text, language=self.language, llm=self._llm)
