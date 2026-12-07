"""Equator rule R3.

Inside a two-degree band the boat is near the equator. It is at the equator
only when the track actually crosses the line. Five degrees north is silent.
"""

from __future__ import annotations

import math
from typing import Any

EQUATOR_BAND_DEG = 2.0


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _crosses(previous: float, current: float) -> bool:
    return (previous < 0.0 <= current) or (current < 0.0 <= previous)


def place_phrase(lat: Any, lon: Any, lang: str = "fr", prev_lat: Any = None) -> str:
    """Equator phrase for one position. ``lon`` is accepted and not spoken."""

    del lon
    current = _finite(lat)
    if current is None or abs(current) > EQUATOR_BAND_DEG:
        return ""
    previous = _finite(prev_lat)
    english = str(lang or "").lower().startswith("en")
    if previous is not None and _crosses(previous, current):
        return "at the equator" if english else "à l'équateur"
    return "near the equator" if english else "près de l'équateur"
