"""Character budgets for the spoken film.

Duration is characters divided by a fixed 15 characters per second.
``2``, ``3``, ``5`` and ``10`` are the minute marks ``120``, ``180``,
``300`` and ``600``. ``full`` and ``0`` mean the integral story, with no cap.
"""

from __future__ import annotations

from typing import Any

FILM_ESTIMATE_CPS = 15
FILM_CONDENSE_MARGIN = 0.95
SUPPORTED_DURATIONS_S: tuple[int, ...] = (120, 180, 300, 600)

_MINUTE_SECONDS = {2: 120, 3: 180, 5: 300, 10: 600}
_FULL = frozenset({"", "0", "full", "integral", "integrale", "intégral", "integal"})


def _en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


def resolve_duration(seconds: Any) -> int:
    """Return a positive spoken length in seconds, or ``0`` for the full story.

    Bare ``2``, ``3``, ``5`` and ``10`` are minutes. ``120``, ``180``, ``300``
    and ``600`` are the same lengths in seconds. Any other positive integer is
    already a second count, so ``150`` stays two minutes and thirty seconds.
    """

    if isinstance(seconds, bool) or seconds is None:
        return 0
    if isinstance(seconds, str):
        key = seconds.strip().casefold().replace(" ", "")
        if key in _FULL:
            return 0
        for suffix in ("minutes", "minute", "mins", "min", "m"):
            if key.endswith(suffix) and key[: -len(suffix)].isdigit():
                minutes = int(key[: -len(suffix)])
                return _MINUTE_SECONDS.get(minutes, minutes * 60 if minutes > 0 else 0)
        if key.endswith("s") and key[:-1].isdigit():
            value = int(key[:-1])
            return max(0, value)
        if key.isdigit():
            return resolve_duration(int(key))
        return 0
    try:
        value = int(seconds)
    except (TypeError, ValueError):
        return 0
    if value in _MINUTE_SECONDS:
        return _MINUTE_SECONDS[value]
    return max(0, value)


def film_char_budget(seconds: Any) -> int:
    """Character ceiling at 15 characters per second. ``0`` means no ceiling."""

    length = resolve_duration(seconds)
    if length <= 0:
        return 0
    return int(length * FILM_ESTIMATE_CPS)


def film_spoken_char_cap(seconds: Any) -> int:
    """Characters that fit in ``seconds``, including a five percent pause margin."""

    length = resolve_duration(seconds)
    if length <= 0:
        return 0
    return int(length * FILM_ESTIMATE_CPS * FILM_CONDENSE_MARGIN)


def film_estimated_seconds(chars: int, cps: float | None = None) -> int:
    """Spoken length is characters divided by the measured rate. Never a guessed figure."""

    count = int(chars or 0)
    if count <= 0:
        return 0
    rate = float(cps) if cps and float(cps) > 0 else float(FILM_ESTIMATE_CPS)
    return max(1, round(count / rate))


def script_chars(chapters: list[dict]) -> int:
    return sum(len(str(chapter.get("text") or "")) for chapter in chapters)


def sentences(text: str) -> list[str]:
    parts = []
    start = 0
    for index, char in enumerate(text or ""):
        if char in ".!?…" and index + 1 < len(text) and text[index + 1].isspace():
            piece = text[start : index + 1].strip()
            if piece:
                parts.append(piece)
            start = index + 1
    tail = (text or "")[start:].strip()
    if tail:
        parts.append(tail)
    return parts
