"""Redact phone numbers and email addresses before they reach a log."""

from __future__ import annotations

import logging
import re

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Eight or more digits, with optional separators. Short counters stay intact.
_LONG_NUMBER = re.compile(r"(?<![\w/])\+?\d(?:[ \t().-]*\d){7,18}(?!\d)")


def redact_pii(text: str) -> str:
    """Replace email addresses and long digit runs with ``[redacted]``."""
    cleaned = _EMAIL.sub("[redacted]", text)
    return _LONG_NUMBER.sub("[redacted]", cleaned)


def scrub_summary(text: str) -> str:
    """Drop emails, digits, and plus signs from a free-text crew note."""
    if not isinstance(text, str):
        raise TypeError("summary must be a string")
    without_email = _EMAIL.sub(" ", text)
    without_digits = re.sub(r"[+\d]", " ", without_email)
    return " ".join(without_digits.split())


class PiiRedactionFilter(logging.Filter):
    """Redact contact data on any record emitted by an actions logger."""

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


def get_logger(name: str) -> logging.Logger:
    """Return a logger that redacts phone numbers and email addresses."""
    target = logging.getLogger(name)
    if not any(isinstance(item, PiiRedactionFilter) for item in target.filters):
        target.addFilter(PiiRedactionFilter())
    return target
