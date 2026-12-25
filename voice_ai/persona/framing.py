"""Speak the embedded film as the 2026 virtual simulation.

``FilmNarration`` applies this while it splits a chapter, before
``LiveNarration`` plays the line. The chapter JSON is unchanged. A 2026 date
is labeled as the simulation, so it does not stand in for the official
15 May 2027 departure. A present-tense "today the boat is ..." line is the
simulated voyage, not a live position. The film ends in La Rochelle, one leg
before the end of the journey, so its "last leg" is the last leg at sea.
English route distances say "nautical miles".
"""

from __future__ import annotations

import re

_YEAR = re.compile(r"\b2026\b")
_TODAY_EN = re.compile(r"\bToday,?\s+the boat is\b", re.IGNORECASE)
_TODAY_FR = re.compile(r"\bAujourd['’]hui,?\s+le bateau est\b", re.IGNORECASE)
_LAST_LEG_EN = re.compile(r"\b(for the last leg),", re.IGNORECASE)
_LAST_LEG_FR = re.compile(r"\b(pour la dernière étape),", re.IGNORECASE)
_MILES = re.compile(r"\bmiles\b", re.IGNORECASE)


def frame_spoken_film(text: str, language: str) -> str:
    """Return ``text`` framed for speech. Unrelated sentences stay as written."""

    if not isinstance(text, str) or not text:
        return text
    if str(language).lower().replace("_", "-").startswith("fr"):
        return _frame_fr(text)
    return _frame_en(text)


def _frame_en(text: str) -> str:
    framed = _qualify_year(text, "2026 in the virtual simulation", "virtual simulation")
    framed = _TODAY_EN.sub("In the 2026 virtual simulation, the boat is", framed)
    framed = _LAST_LEG_EN.sub(r"\1 at sea,", framed)
    return _MILES.sub(_nautical_miles, framed)


def _frame_fr(text: str) -> str:
    framed = _qualify_year(text, "2026, dans la simulation virtuelle,", "simulation virtuelle")
    framed = _TODAY_FR.sub("Dans la simulation virtuelle de 2026, le bateau est", framed)
    return _LAST_LEG_FR.sub(r"\1 en mer,", framed)


def _qualify_year(text: str, replacement: str, marker: str) -> str:
    if marker in text.casefold():
        return text
    return _YEAR.sub(replacement, text, count=1)


def _nautical_miles(match: re.Match[str]) -> str:
    start = match.start()
    prefix = match.string[max(0, start - len("nautical ")) : start].casefold()
    if prefix.endswith("nautical "):
        return match.group(0)
    return "nautical miles"
