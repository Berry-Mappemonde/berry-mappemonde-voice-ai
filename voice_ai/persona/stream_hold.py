"""Hold an unfinished figure or date until the spoken guard can decide.

A streaming reply must not speak the first digit of a blocked number.
``19`` is already on the allow-list (the stopover count), so the guard
accepts ``19`` before `` metres`` arrives. The open figure, and the
unfinished sentence that contains it, stays here until a following word
closes it or the stream ends. A sentence that names a month stays until its
end, because the day or the year can come last.

Nothing in this module opens a socket.
"""

from __future__ import annotations

import re

from voice_ai.persona.dates import closes_a_short_month, date_is_open

_SPELLED_OPEN = re.compile(
    r"(?i)(?:^|\s)(?P<word>quinze|fifteen|nineteen|dix-neuf|dix neuf|dix-|dix)\s*$"
)
_FIGURE_CHARS = frozenset("0123456789.,'’ \t\u00a0\u202f+-")
_UNFINISHED_WORD = re.compile(r"[^\W\d_]+$")


def releasable_prefix(text: str, *, whole_sentences: bool = False) -> str:
    """Return the prefix whose figures and dates the guard can already judge.

    ``Hello `` has no open figure and is returned whole. A trailing ``1``,
    ``38,``, ``19 ``, or ``quinze`` holds the current sentence, and so does a
    month. ``whole_sentences`` holds every sentence until it ends.
    """

    if not text:
        return text
    sentence = _sentence_start(text, len(text))
    # An unfinished word closes nothing: "Janu" can still become "January".
    finished = _UNFINISHED_WORD.sub("", text)
    if whole_sentences or any(date_is_open(seen[sentence:]) for seen in (text, finished)):
        return text[:sentence]
    text = finished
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
    """Start of the sentence that contains ``index``.

    ``38.7``, ``15. 05``, ``15 . 05`` and ``Aug. 19`` are not splits.
    """

    boundary = 0
    cursor = 0
    limit = min(index, len(text))
    while cursor < limit:
        char = text[cursor]
        if char in ".!?…":
            decimal = char == "." and _figures_around_point(text, cursor)
            if not decimal and not closes_a_short_month(text, cursor):
                nxt = cursor + 1
                while nxt < len(text) and text[nxt].isspace():
                    nxt += 1
                if nxt > cursor + 1 and nxt <= index:
                    boundary = nxt
                cursor = max(nxt, cursor + 1)
                continue
        cursor += 1
    return boundary


def _figures_around_point(text: str, index: int) -> bool:
    """True when a figure sits on both sides of the point, with or without spaces.

    A point after a figure, with nothing but space after it, can still become
    ``15.5``, ``15. 05`` or ``15 . 05``. The sentence stays open until the next
    token arrives.
    """

    cursor = index - 1
    while cursor >= 0 and text[cursor].isspace():
        cursor -= 1
    if cursor < 0 or not text[cursor].isdigit():
        return False
    cursor = index + 1
    while cursor < len(text) and text[cursor].isspace():
        cursor += 1
    return cursor == len(text) or text[cursor].isdigit()
