"""Hold an unfinished figure until the spoken-number guard can decide.

A streaming reply must not speak the first digit of a blocked number.
``19`` is already on the allow-list (the stopover count), so the guard
accepts ``19`` before `` metres`` arrives. The open figure, and the
unfinished sentence that contains it, stays here until a following word
closes it or the stream ends.

Nothing in this module opens a socket.
"""

from __future__ import annotations

import re

_SPELLED_OPEN = re.compile(
    r"(?i)(?:^|\s)(?P<word>quinze|fifteen|nineteen|dix-neuf|dix neuf|dix-|dix)\s*$"
)
_FIGURE_CHARS = frozenset("0123456789.,'’ \t\u00a0\u202f+-")


def releasable_prefix(text: str) -> str:
    """Return the prefix whose figures the guard can already judge.

    ``Hello `` has no open figure and is returned whole. A trailing ``1``,
    ``38,``, ``19 ``, or ``quinze`` holds the current sentence.
    """

    if not text:
        return text
    start = _open_figure_start(text)
    if start is None:
        return text
    return text[:_sentence_start(text, start)]


def _open_figure_start(text: str) -> int | None:
    """Index of a trailing figure the next token can still extend."""

    spelled = _SPELLED_OPEN.search(text)
    if spelled is not None:
        return spelled.start("word")
    end = len(text)
    cursor = end
    while cursor > 0 and text[cursor - 1] in _FIGURE_CHARS:
        cursor -= 1
    if cursor == end or not any(char.isdigit() for char in text[cursor:]):
        return None
    while cursor < end and not text[cursor].isdigit():
        cursor += 1
    return cursor


def _sentence_start(text: str, index: int) -> int:
    """Start of the sentence that contains ``index``. A decimal point is not a split."""

    boundary = 0
    cursor = 0
    limit = min(index, len(text))
    while cursor < limit:
        char = text[cursor]
        if char in ".!?…":
            decimal = (
                char == "."
                and cursor > 0
                and cursor + 1 < len(text)
                and text[cursor - 1].isdigit()
                and text[cursor + 1].isdigit()
            )
            if not decimal:
                nxt = cursor + 1
                while nxt < len(text) and text[nxt].isspace():
                    nxt += 1
                if nxt > cursor + 1 and nxt <= index:
                    boundary = nxt
                cursor = max(nxt, cursor + 1)
                continue
        cursor += 1
    return boundary
