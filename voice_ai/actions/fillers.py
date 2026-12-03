"""Short Captain lines for tool and model latency.

The lines are fixed English and French strings. They are not produced by a
model, so they cannot invent a distance, a date, or a wind figure. A line is
returned only when the measured latency is greater than the configured
threshold. Each language has its own cursor, and the cursor starts at the
first line on every new provider.
"""

from __future__ import annotations

import math
import unicodedata
from collections.abc import Mapping
from types import MappingProxyType

from voice_ai.actions.common import require_language

DEFAULT_FILLER_THRESHOLD_S = 1.0

_EN_LINES: tuple[str, ...] = (
    "Captain here. I am checking the log.",
    "Still with you. I am looking that up.",
    "Captain here. I am reading the chart.",
    "Stay on the line. The log is open.",
)
_FR_LINES: tuple[str, ...] = (
    "Capitaine à l'appareil. Je vérifie le journal.",
    "Je suis là. Je cherche dans le journal.",
    "Capitaine à l'appareil. Je lis la carte.",
    "Restez en ligne. Le journal est ouvert.",
)

FILLER_LINES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "en": _EN_LINES,
        "fr": _FR_LINES,
    }
)


def _require_seconds(value: object, *, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number of seconds")
    number = float(value)
    if number < 0 or not math.isfinite(number):
        raise ValueError(f"{name} must be a finite, non-negative number of seconds")
    return number


def _check_lines() -> None:
    for language, lines in FILLER_LINES.items():
        if len(lines) < 2:
            raise RuntimeError(f"filler lines for {language} need a rotation")
        for line in lines:
            if not line or "\n" in line or not line.endswith("."):
                raise RuntimeError(f"filler line for {language} must be one spoken sentence")
            if any(unicodedata.category(char) == "Nd" for char in line):
                raise RuntimeError(f"filler line for {language} must not contain a digit")


_check_lines()


class FillerLineProvider:
    """Rotates in-character filler lines once latency exceeds ``threshold_s``.

    ``elapsed_s == threshold_s`` does not trigger a line and does not advance
    the cursor. The next line above the threshold is therefore the same line
    the provider would have spoken first.
    """

    def __init__(self, *, threshold_s: float = DEFAULT_FILLER_THRESHOLD_S) -> None:
        self.threshold_s = _require_seconds(threshold_s, name="threshold_s")
        self._cursor = {"en": 0, "fr": 0}

    def line_for_latency(self, *, language: str, elapsed_s: float) -> str | None:
        """Return the next filler when ``elapsed_s`` exceeds the threshold."""
        lang = require_language(language)
        elapsed = _require_seconds(elapsed_s, name="elapsed_s")
        if elapsed <= self.threshold_s:
            return None
        lines = FILLER_LINES[lang]
        index = self._cursor[lang]
        self._cursor[lang] = index + 1
        return lines[index % len(lines)]
