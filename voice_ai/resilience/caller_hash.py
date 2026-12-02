"""Salted SHA-256 caller identifiers.

The digest is SHA-256 over ``utf-8(salt) || 0x00 || utf-8(caller_id)``.
The NUL byte keeps ``(salt="ab", id="c")`` distinct from ``(salt="a", id="bc")``.
Raw caller ids are hashed in memory and are never logged, returned, or written.
"""

from __future__ import annotations

import hashlib
import re

_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
# A run of digits with phone separators. Dates of eight digits stay put:
# a leading "+" needs 8–15 digits, any other run needs 10–19.
_PHONE_CANDIDATE = re.compile(r"(?<!\d)\+?(?:\d[\s().-]*){7,}\d(?!\d)")
_MIN_SALT_LENGTH = 8
_MAX_CALLER_ID_LENGTH = 256


def hash_caller_id(caller_id: str, *, salt: str) -> str:
    """Return the salted SHA-256 hex digest of a caller id.

    ``salt`` stays with the caller of this function. It is not part of the
    digest string and this function does not log either input.
    """
    if not isinstance(caller_id, str):
        raise TypeError("caller_id must be a string")
    if caller_id == "" or caller_id.strip() == "":
        raise ValueError("caller_id must not be empty")
    if len(caller_id) > _MAX_CALLER_ID_LENGTH:
        raise ValueError("caller_id is too long")
    if not isinstance(salt, str):
        raise TypeError("salt must be a string")
    if len(salt) < _MIN_SALT_LENGTH:
        raise ValueError("salt must be at least 8 characters")
    material = salt.encode("utf-8") + b"\x00" + caller_id.encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def is_caller_hash(value: object) -> bool:
    """True when ``value`` is a lowercase SHA-256 hex digest."""
    return isinstance(value, str) and _HASH_RE.fullmatch(value) is not None


def require_caller_hash(value: object) -> str:
    """Return ``value`` when it is a caller hash. Never echo the rejected text."""
    if not is_caller_hash(value):
        raise ValueError("caller_hash must be a 64-character salted SHA-256 digest")
    return str(value)


def redact_phone_numbers(text: str) -> str:
    """Replace phone-shaped numbers with ``[redacted]``.

    An E.164 value (leading ``+``, 8 to 15 digits) and any other run of
    10 to 19 digits are removed. Shorter numbers, including a calendar year,
    are left unchanged. The replacement contains no digits.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")

    def replace(match: re.Match[str]) -> str:
        span = match.group(0)
        digits = sum(character.isdigit() for character in span)
        if span.startswith("+"):
            return "[redacted]" if 8 <= digits <= 15 else span
        return "[redacted]" if 10 <= digits <= 19 else span

    return _PHONE_CANDIDATE.sub(replace, text)
