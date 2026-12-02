"""Single-digit DTMF navigation for the Captain.

Keys are expedition briefing, the 2026 virtual-simulation film, stops, and
crew handoff. Any longer digit sequence is refused. The refusal log stores a
reason and a digit count. The digits themselves are not copied onto the
result, the log record, or the error text.

The Captain does not move money by phone. There is no payment path here.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from voice_ai.dtmf_menu.facts import (
    BRIEFING_FACTS,
    CREW_COUNT,
    DEPARTURE_DATE,
    DEPARTURE_EN,
    DEPARTURE_FR,
    FILM_CHAPTER,
    FILM_FRAMING_EN,
    FILM_FRAMING_FR,
    ROUTE_DISPLAY_EN,
    ROUTE_DISPLAY_FR,
    ROUTE_NM,
    STOPS,
)
from voice_ai.dtmf_menu.language import normalize_language

logger = logging.getLogger("voice_ai.dtmf_menu")

REASON_MULTI_DIGIT = "multi_digit_rejected"
REASON_INVALID = "invalid_digit"

ACTION_BRIEFING = "expedition_briefing"
ACTION_FILM = "film_narration"
ACTION_STOPS = "stops_milestones"
ACTION_HANDOFF = "crew_handoff"
ACTION_REFUSED = "refused"

# Spoken order used by the demo trace. ``0`` is crew handoff.
MENU: tuple[tuple[str, str], ...] = (
    ("1", ACTION_BRIEFING),
    ("2", ACTION_FILM),
    ("3", ACTION_STOPS),
    ("0", ACTION_HANDOFF),
)
MENU_KEYS: frozenset[str] = frozenset(key for key, _action in MENU)
MENU_ACTIONS: dict[str, str] = {key: action for key, action in MENU}

_STOP_IDS: tuple[str, ...] = tuple(stop_id for stop_id, _en, _fr in STOPS)
_STOP_NAMES_EN = " and ".join(name for _stop_id, name, _fr in STOPS[1:])
_STOP_NAMES_FR = " et ".join(name for _stop_id, _en, name in STOPS[1:])
_DEPARTURE_NAME_EN = STOPS[0][1]
_DEPARTURE_NAME_FR = STOPS[0][2]

_PROMPTS: dict[str, dict[str, str]] = {
    ACTION_BRIEFING: {
        "en": (
            "Expedition briefing. "
            f"The official departure is {DEPARTURE_EN} ({DEPARTURE_DATE}). "
            f"The route covers {ROUTE_NM} nautical miles ({ROUTE_DISPLAY_EN} NM). "
            f"The crew is {CREW_COUNT}. "
            f"The embedded film is the {FILM_FRAMING_EN}."
        ),
        "fr": (
            "Briefing de l'expédition. "
            f"Le départ officiel est le {DEPARTURE_FR} ({DEPARTURE_DATE}). "
            f"La route couvre {ROUTE_NM} milles nautiques ({ROUTE_DISPLAY_FR} milles). "
            f"L'équipage compte {CREW_COUNT} personnes. "
            f"Le film intégré est la {FILM_FRAMING_FR}."
        ),
    },
    ACTION_FILM: {
        "en": (
            "Film narration. "
            f"This is the {FILM_FRAMING_EN}, not the live voyage. "
            f"The official departure remains {DEPARTURE_EN}. "
            f"The opening chapter is {FILM_CHAPTER}."
        ),
        "fr": (
            "Narration du film. "
            f"Ceci est la {FILM_FRAMING_FR}, pas le voyage réel. "
            f"Le départ officiel reste le {DEPARTURE_FR}. "
            f"Le chapitre d'ouverture est {FILM_CHAPTER}."
        ),
    },
    ACTION_STOPS: {
        "en": (
            "Stops and milestones. "
            f"The route leaves {_DEPARTURE_NAME_EN} on {DEPARTURE_EN}. "
            f"Later calls include {_STOP_NAMES_EN}."
        ),
        "fr": (
            "Escales et jalons. "
            f"La route part de {_DEPARTURE_NAME_FR} le {DEPARTURE_FR}. "
            f"Les escales suivantes incluent {_STOP_NAMES_FR}."
        ),
    },
    ACTION_HANDOFF: {
        "en": (
            "Crew handoff. "
            "I will pass this call to the crew. "
            "The Captain does not move money by phone."
        ),
        "fr": (
            "Passage à l'équipage. "
            "Je passe cet appel à l'équipage. "
            "Le capitaine ne déplace pas d'argent par téléphone."
        ),
    },
    ACTION_REFUSED: {
        "en": (
            "That keypad sequence is refused. "
            "The Captain does not move money by phone. "
            "Press 1, 2, 3, or 0."
        ),
        "fr": (
            "Cette séquence au clavier est refusée. "
            "Le capitaine ne déplace pas d'argent par téléphone. "
            "Appuyez sur 1, 2, 3 ou 0."
        ),
    },
}


@dataclass(frozen=True, slots=True)
class RefusalEvent:
    """A redacted keypad refusal. ``digit_count`` is a count, not the digits."""

    reason: str
    digit_count: int

    def to_dict(self) -> dict[str, Any]:
        return {"reason": self.reason, "digit_count": self.digit_count}


@dataclass(frozen=True, slots=True)
class DtmfRoute:
    """One keypad decision, with English and French prompts."""

    accepted: bool
    key: str | None
    action: str
    language: str
    prompt_en: str
    prompt_fr: str
    spoken: str
    refusal: RefusalEvent | None
    handoff_requested: bool
    film_chapter: str | None
    stops: tuple[str, ...]
    facts: Mapping[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready decision. Refusals carry a count and never the digits."""
        return {
            "accepted": self.accepted,
            "key": self.key,
            "action": self.action,
            "language": self.language,
            "prompt_en": self.prompt_en,
            "prompt_fr": self.prompt_fr,
            "spoken": self.spoken,
            "refusal": None if self.refusal is None else self.refusal.to_dict(),
            "handoff_requested": self.handoff_requested,
            "film_chapter": self.film_chapter,
            "stops": list(self.stops),
            "facts": None if self.facts is None else dict(self.facts),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


class DtmfMenuRouter:
    """Map one navigation key, or refuse a longer digit sequence."""

    def route(self, digits: str, language: str = "en") -> DtmfRoute:
        """Route ``digits`` and speak the result in ``language``."""
        chosen = normalize_language(language)
        key, digit_count, reason = _classify(digits)
        if key is None:
            if reason is None:
                raise RuntimeError("refusal reason missing")
            return _refuse(chosen, reason, digit_count)
        return _accept(chosen, key)

    def prompts(self, action: str) -> dict[str, str]:
        """Return the English and French lines for a known action."""
        try:
            pair = _PROMPTS[action]
        except KeyError:
            raise ValueError("unknown menu action") from None
        return {"en": pair["en"], "fr": pair["fr"]}


def _accept(language: str, key: str) -> DtmfRoute:
    action = MENU_ACTIONS[key]
    prompt_en = _PROMPTS[action]["en"]
    prompt_fr = _PROMPTS[action]["fr"]
    return DtmfRoute(
        accepted=True,
        key=key,
        action=action,
        language=language,
        prompt_en=prompt_en,
        prompt_fr=prompt_fr,
        spoken=prompt_en if language == "en" else prompt_fr,
        refusal=None,
        handoff_requested=action == ACTION_HANDOFF,
        film_chapter=FILM_CHAPTER if action == ACTION_FILM else None,
        stops=_STOP_IDS if action == ACTION_STOPS else (),
        facts=BRIEFING_FACTS if action == ACTION_BRIEFING else None,
    )


def _refuse(language: str, reason: str, digit_count: int) -> DtmfRoute:
    event = _log_refusal(reason, digit_count)
    prompt_en = _PROMPTS[ACTION_REFUSED]["en"]
    prompt_fr = _PROMPTS[ACTION_REFUSED]["fr"]
    return DtmfRoute(
        accepted=False,
        key=None,
        action=ACTION_REFUSED,
        language=language,
        prompt_en=prompt_en,
        prompt_fr=prompt_fr,
        spoken=prompt_en if language == "en" else prompt_fr,
        refusal=event,
        handoff_requested=False,
        film_chapter=None,
        stops=(),
        facts=None,
    )


def _log_refusal(reason: str, digit_count: int) -> RefusalEvent:
    """Log a refusal without a digit sequence argument."""
    if not isinstance(reason, str):
        raise TypeError("reason must be a string")
    if isinstance(digit_count, bool) or not isinstance(digit_count, int):
        raise TypeError("digit_count must be an integer")
    if digit_count < 0:
        raise ValueError("digit_count must be zero or positive")
    logger.info('dtmf refusal reason="%s" digit_count=%s', reason, digit_count)
    return RefusalEvent(reason=reason, digit_count=digit_count)


def _classify(digits: str) -> tuple[str | None, int, str | None]:
    """Return ``(menu_key, digit_count, reason)``.

    ``menu_key`` is set only for one navigation key. A refused sequence is
    not returned. ``reason`` is ``None`` when the key is accepted.
    """
    if not isinstance(digits, str):
        raise TypeError("digits must be a string")
    key = _single_menu_key(digits)
    if key is not None:
        return key, 1, None
    digit_count = _count_digits(digits)
    if digit_count >= 2:
        return None, digit_count, REASON_MULTI_DIGIT
    return None, digit_count, REASON_INVALID


def _single_menu_key(digits: str) -> str | None:
    """Return the menu key when ``digits`` is that one character, plus outer whitespace."""
    start = 0
    end = len(digits)
    while start < end and digits[start] in " \t\r\n":
        start += 1
    while end > start and digits[end - 1] in " \t\r\n":
        end -= 1
    if end - start != 1:
        return None
    key = digits[start]
    if key in MENU_KEYS:
        return key
    return None


def _count_digits(digits: str) -> int:
    count = 0
    for character in digits:
        if "0" <= character <= "9":
            count += 1
    return count
