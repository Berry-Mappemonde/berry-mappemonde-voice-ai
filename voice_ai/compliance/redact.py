"""Redact phone numbers and email addresses before they reach a log or a store.

A 64-character caller hash is kept intact. Official dates such as
``2027-05-15`` and short figures such as ``38747`` are kept as well.
This module does not use the network.
"""

from __future__ import annotations

import logging
import re

_HASH_TOKEN = re.compile(r"[0-9a-f]{64}")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# A run of digits with phone separators. A date of eight digits is a
# candidate and is then kept: a leading "+" needs 8–15 digits, any other
# run needs 10–19. Same bounds as ``voice_ai.resilience.caller_hash``.
_PHONE_CANDIDATE = re.compile(r"(?<!\d)\+?(?:\d[\s().-]*){7,}\d(?!\d)")


def redact_pii(text: str) -> str:
    """Replace email addresses and phone-shaped numbers with ``[redacted]``.

    Caller hashes are copied through unchanged so an audit line can keep
    the digest. The replacement contains no digits.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    pieces = _HASH_TOKEN.split(text)
    hashes = _HASH_TOKEN.findall(text)
    rendered: list[str] = []
    for index, piece in enumerate(pieces):
        rendered.append(_redact_fragment(piece))
        if index < len(hashes):
            rendered.append(hashes[index])
    return "".join(rendered)


def _redact_fragment(text: str) -> str:
    cleaned = _EMAIL.sub("[redacted]", text)
    return _PHONE_CANDIDATE.sub(_replace_phone, cleaned)


def _replace_phone(match: re.Match[str]) -> str:
    span = match.group(0)
    digits = sum(character.isdigit() for character in span)
    if span.startswith("+"):
        return "[redacted]" if 8 <= digits <= 15 else span
    return "[redacted]" if 10 <= digits <= 19 else span


class PiiRedactionFilter(logging.Filter):
    """Redact contact data on any record emitted by a compliance logger."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_pii(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                redact_pii(arg) if isinstance(arg, str) else arg for arg in record.args
            )
        elif isinstance(record.args, dict):
            record.args = {
                key: redact_pii(value) if isinstance(value, str) else value
                for key, value in record.args.items()
            }
        return True


def get_logger(name: str = "voice_ai.compliance") -> logging.Logger:
    """Return a logger that redacts phone numbers and email addresses."""
    target = logging.getLogger(name)
    if not any(isinstance(item, PiiRedactionFilter) for item in target.filters):
        target.addFilter(PiiRedactionFilter())
    return target
