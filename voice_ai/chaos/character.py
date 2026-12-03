"""In-character check for a spoken Captain line.

A line qualifies when it names the Captain and does not look like a traceback.
Film sentences may follow the acknowledgement; they are not required to repeat
the name on their own.
"""

from __future__ import annotations

_MARKERS = ("captain", "capitaine")
_BROKEN = ("traceback", "unhandled exception")


def stays_in_character(text: str) -> bool:
    """True when ``text`` is one spoken Captain line."""

    if not isinstance(text, str) or not text.strip() or "\n" in text:
        return False
    folded = " ".join(text.split()).casefold()
    if any(marker in folded for marker in _BROKEN):
        return False
    return any(marker in folded for marker in _MARKERS)
