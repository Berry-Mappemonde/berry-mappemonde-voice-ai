"""Spoken sea-day phrases.

Non-finite values and zero stay silent. Counts under eight days use half-up
rounding (``int(days + 0.5)``), so ``2.5`` is three days.
"""

from __future__ import annotations

import math
from typing import Any

_FR_SMALL = (
    "zéro",
    "un",
    "deux",
    "trois",
    "quatre",
    "cinq",
    "six",
    "sept",
    "huit",
    "neuf",
    "dix",
    "onze",
    "douze",
    "treize",
    "quatorze",
    "quinze",
    "seize",
    "dix-sept",
    "dix-huit",
    "dix-neuf",
)
_EN_SMALL = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)


def _en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


def _spoken_int(number: int, lang: str) -> str:
    if _en(lang):
        if 0 <= number <= 19:
            return _EN_SMALL[number]
        return str(number)
    if 0 <= number <= 19:
        return _FR_SMALL[number]
    return str(number)


def spoken_sea_days(days: Any, lang: str = "fr") -> str:
    """Rounded sea days. ``9.5`` becomes about ten days. ``0`` is empty."""

    try:
        value = float(days)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(value) or value <= 0:
        return ""
    english = _en(lang)
    if value < 0.75:
        return "less than a day at sea" if english else "moins d'un jour de mer"
    if value < 1.5:
        return "one day at sea" if english else "un jour de mer"
    if value < 8:
        count = int(value + 0.5)
        if english:
            suffix = "" if count == 1 else "s"
            return f"{_spoken_int(count, lang)} day{suffix} at sea"
        suffix = "" if count == 1 else "s"
        return f"{_spoken_int(count, lang)} jour{suffix} de mer"
    if value < 12.5:
        return "about ten days at sea" if english else "une dizaine de jours de mer"
    if value < 17.5:
        return "about fifteen days at sea" if english else "une quinzaine de jours de mer"
    if value < 25:
        return "about twenty days at sea" if english else "une vingtaine de jours de mer"
    if value < 35:
        return "about thirty days at sea" if english else "une trentaine de jours de mer"
    if value < 45:
        return "about forty days at sea" if english else "une quarantaine de jours de mer"
    count = round(value)
    return f"{count} days at sea" if english else f"{count} jours de mer"
