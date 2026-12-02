"""Remove emails, phone numbers, and card-like digit runs from summary text.

Official figures stay: the departure date ``2027-05-15``, the years 2026 and
2027, and the route length 38747. A field that is only a 4 to 6 digit keypad
dump is replaced as a whole, so a PIN is not stored. Longer phone numbers and
card runs are removed even when other words sit beside them.
"""

from __future__ import annotations

import re

REDACTED = "[redacted]"

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_KEEP_DUMPS = frozenset({"2026", "2027", "38747"})
_KEPT_FIGURES = frozenset({"2027-05-15", "2026", "2027", "38747"})
_JOINERS = set("-.")
_SPACES = set(" \t")


def redact_text(text: str) -> str:
    """Return ``text`` with contact data and card-like runs replaced."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if _keypad_dump(text):
        return REDACTED
    return _redact_numbers(_EMAIL.sub(REDACTED, text))


def _keypad_dump(text: str) -> bool:
    """True when ``text`` is digits and separators only, and long enough to be a PIN."""
    if len(text) <= 16 and text.strip() in _KEPT_FIGURES:
        return False
    count = 0
    for character in text:
        if character.isascii() and character.isdigit():
            count += 1
        elif character in _SPACES or character in _JOINERS or character in "()\r\n+":
            continue
        else:
            return False
    if count < 4 or count > 6:
        return False
    token = "".join(character for character in text if character.isdigit())
    return token not in _KEEP_DUMPS


def _redact_numbers(text: str) -> str:
    parts: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        if _number_start(text, index):
            end, digit_count, saw_plus = _scan_number(text, index)
            if _should_redact(digit_count, saw_plus):
                parts.append(REDACTED)
            else:
                parts.append(text[index:end])
            index = end
            continue
        parts.append(text[index])
        index += 1
    return "".join(parts)


def _number_start(text: str, index: int) -> bool:
    character = text[index]
    if character == "+":
        return True
    if character.isascii() and character.isdigit():
        return True
    return character == "(" and index + 1 < len(text) and text[index + 1].isdigit()


def _scan_number(text: str, index: int) -> tuple[int, int, bool]:
    length = len(text)
    saw_plus = text[index] == "+"
    cursor = index + 1 if text[index] in "+(" else index
    digit_count = 0
    while cursor < length:
        character = text[cursor]
        if character.isascii() and character.isdigit():
            digit_count += 1
            cursor += 1
            continue
        if character == ")" and digit_count:
            cursor += 1
            continue
        joined = _joiner_end(text, cursor)
        if joined is None:
            break
        cursor = joined
    return cursor, digit_count, saw_plus


def _joiner_end(text: str, index: int) -> int | None:
    """Index of the next digit when a phone or card separator sits at ``index``."""
    length = len(text)
    look = index
    while look < length and text[look] in _SPACES:
        look += 1
    if look < length and text[look] in _JOINERS:
        look += 1
        while look < length and text[look] in _SPACES:
            look += 1
    if look != index and look < length and text[look].isdigit():
        return look
    return None


def _should_redact(digit_count: int, saw_plus: bool) -> bool:
    """Card-like runs are 13 digits or more. Phones are 10 digits, or 8 with a plus."""
    if digit_count >= 13:
        return True
    if saw_plus and digit_count >= 8:
        return True
    return digit_count >= 10
