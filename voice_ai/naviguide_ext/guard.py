"""Spoken-reply guard for the Captain.

Wraps the vendored number filter so a reply can be spoken. The vendored
module is not modified. Nothing here performs network I/O.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from voice_ai.naviguide.spoken_guard import (
    NO_NUMBER_FILTER,
    expand_spoken_units,
    filter_numbers,
)

# Spoken when every sentence was dropped, so TTS never receives silence.
_FALLBACK_EN = "I don't have that figure in my current logbook."
_FALLBACK_FR = "Je n'ai pas ce chiffre dans mon journal de bord actuel."


@dataclass(frozen=True, slots=True)
class SpokenGuardResult:
    """One reply cleared for TTS, and how the guard treated it."""

    text: str
    dropped_count: int
    used_fallback: bool


def _fallback_text(lang: str) -> str:
    if str(lang or "").strip().lower().startswith("fr"):
        return _FALLBACK_FR
    return _FALLBACK_EN


def guard_spoken_reply(
    text: str,
    facts: Any,
    *,
    lang: str = "en",
    expand_units: bool = True,
) -> SpokenGuardResult:
    """Drop invented figures, then expand units for speech.

    ``filter_numbers(..., spelled=True)`` removes sentences whose numeric or
    spelled figures are not already in ``facts``. ``facts is NO_NUMBER_FILTER``
    skips that filter (identity check: a reviewer verdict may quote figures
    it does not publish). When every sentence is dropped, an in-character
    English or French line is returned instead of an empty string.
    ``expand_spoken_units`` runs on the kept text when ``expand_units`` is true.
    """
    raw = text if isinstance(text, str) else ""
    if facts is NO_NUMBER_FILTER:
        kept, dropped = raw, 0
        used_fallback = False
    else:
        kept, dropped = filter_numbers(raw, facts, spelled=True)
        used_fallback = dropped > 0 and not kept.strip()
        if used_fallback:
            kept = _fallback_text(lang)
    if expand_units and not used_fallback:
        kept = expand_spoken_units(kept, lang)
    return SpokenGuardResult(
        text=kept,
        dropped_count=dropped,
        used_fallback=used_fallback,
    )
