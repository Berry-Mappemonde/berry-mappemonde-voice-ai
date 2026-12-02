"""Deterministic one-way tokens for phone numbers, emails, and caller names.

The digest is SHA-256 over ``voice-ai-telemetry-v1|{kind}|{normalized}``.
When ``VOICE_AI_TELEMETRY_PEPPER`` is set, the digest is HMAC-SHA256 with that
pepper as the key. The pepper is read from the environment and is never written
into the log line. Raw contact values are not returned.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
from collections.abc import Mapping, Sequence

_PEPPER_ENV = "VOICE_AI_TELEMETRY_PEPPER"
_DOMAIN = "voice-ai-telemetry-v1"
_KINDS = frozenset({"phone", "email", "name", "call"})

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_EMAIL_IN_TEXT = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![\w-])"
)
# A leading "+" plus 8 to 19 digits. E.164 is 8 to 15; longer runs are not kept.
_PHONE_IN_TEXT = re.compile(r"\+\d(?:[\t ().-]*\d){7,18}(?!\d)")
_NAME = re.compile(r"[^\W\d_]+(?:[ '\u2019-][^\W\d_]+){0,5}\Z")
# Thirteen to nineteen digits. A run inside a hex token (after ":" or a-f) stays put.
_LONG_DIGITS = re.compile(r"(?<![\da-fA-F:])(?:\d[ \t().-]?){13,19}(?![\da-fA-F:])")
_PHONE_SEPARATORS = set("+0123456789 \t().-")


def telemetry_pepper() -> str:
    """Return the optional HMAC pepper. An unset variable is an empty string."""
    return os.environ.get(_PEPPER_ENV, "")


def hash_pii(kind: str, normalized: str, *, pepper: str) -> str:
    """Return ``kind:`` plus a hex digest of an already-normalized value."""
    if kind not in _KINDS:
        raise ValueError("unsupported pii kind")
    if not isinstance(normalized, str) or normalized == "":
        raise ValueError("normalized value must be a non-empty string")
    material = f"{_DOMAIN}|{kind}|{normalized}".encode()
    if pepper:
        digest = hmac.new(pepper.encode("utf-8"), material, hashlib.sha256).hexdigest()
    else:
        digest = hashlib.sha256(material).hexdigest()
    return f"{kind}:{digest}"


def normalize_phone(value: str) -> str:
    """Return ``+`` and the digits of an E.164 number."""
    if not isinstance(value, str):
        raise TypeError("phone must be a string")
    stripped = value.strip()
    if not stripped.startswith("+"):
        raise ValueError("phone must be E.164")
    if any(character not in _PHONE_SEPARATORS for character in stripped):
        raise ValueError("phone must be E.164")
    digits = "".join(character for character in stripped if character.isdigit())
    if not digits or digits[0] == "0" or not 8 <= len(digits) <= 15:
        raise ValueError("phone must be E.164")
    return f"+{digits}"


def normalize_email(value: str) -> str:
    """Return a stripped, case-folded email address."""
    if not isinstance(value, str):
        raise TypeError("email must be a string")
    email = value.strip().casefold()
    if _EMAIL.fullmatch(email) is None:
        raise ValueError("email must be an email address")
    return email


def normalize_name(value: str) -> str:
    """Return a case-folded caller name with collapsed whitespace."""
    if not isinstance(value, str):
        raise TypeError("name must be a string")
    collapsed = " ".join(value.strip().casefold().split())
    if _NAME.fullmatch(collapsed) is None:
        raise ValueError("name must be letters")
    return collapsed


def phone_token(value: str, *, pepper: str) -> str:
    """Hash an E.164 number, or return ``phone:unusable`` without echoing it."""
    try:
        normalized = normalize_phone(value)
    except (TypeError, ValueError):
        return "phone:unusable"
    return hash_pii("phone", normalized, pepper=pepper)


def email_token(value: str, *, pepper: str) -> str:
    """Hash an email address, or return ``email:unusable`` without echoing it."""
    try:
        normalized = normalize_email(value)
    except (TypeError, ValueError):
        return "email:unusable"
    return hash_pii("email", normalized, pepper=pepper)


def name_token(value: str, *, pepper: str) -> str:
    """Hash a caller name, or return ``name:unusable`` without echoing it."""
    try:
        normalized = normalize_name(value)
    except (TypeError, ValueError):
        return "name:unusable"
    return hash_pii("name", normalized, pepper=pepper)


def scrub_text(text: str, *, names: Sequence[str] = (), pepper: str = "") -> str:
    """Replace contact data in ``text``. Digit characters that are not contact data stay."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    cleaned = _EMAIL_IN_TEXT.sub(lambda found: _email_match(found.group(0), pepper), text)
    cleaned = _PHONE_IN_TEXT.sub(lambda found: _phone_match(found.group(0), pepper), cleaned)
    for name in names:
        cleaned = _replace_name(cleaned, name, pepper)
    return _LONG_DIGITS.sub("[redacted]", cleaned)


def install_contact_scrubber(target: logging.Logger) -> None:
    """Attach a filter that removes emails, E.164 numbers, and long digit runs."""
    if any(isinstance(item, ContactScrubFilter) for item in target.filters):
        return
    target.addFilter(ContactScrubFilter())


class ContactScrubFilter(logging.Filter):
    """Scrub contact data on a log record before it is formatted."""

    def filter(self, record: logging.LogRecord) -> bool:
        pepper = telemetry_pepper()
        try:
            if isinstance(record.msg, str):
                record.msg = scrub_text(record.msg, pepper=pepper)
            record.args = _scrub_args(record.args, pepper)
        except Exception:  # noqa: BLE001 - a failed scrub must not emit the original record
            record.msg = "log scrub failed"
            record.args = ()
            record.exc_info = None
            record.stack_info = None
        return True


def _email_match(value: str, pepper: str) -> str:
    try:
        return hash_pii("email", normalize_email(value), pepper=pepper)
    except ValueError:
        return "email:unusable"


def _phone_match(value: str, pepper: str) -> str:
    digits = "".join(character for character in value if character.isdigit())
    if not 8 <= len(digits) <= 15:
        return "[redacted]"
    try:
        return hash_pii("phone", normalize_phone(value), pepper=pepper)
    except ValueError:
        return "[redacted]"


def _replace_name(text: str, name: object, pepper: str) -> str:
    if not isinstance(name, str):
        return text
    stripped = name.strip()
    if len(stripped) < 2:
        return text
    try:
        normalized = normalize_name(stripped)
    except ValueError:
        return re.sub(re.escape(stripped), "name:unusable", text, flags=re.IGNORECASE)
    token = hash_pii("name", normalized, pepper=pepper)
    parts = [re.escape(part) for part in normalized.split(" ")]
    pattern = re.compile(r"\b" + r"\s+".join(parts) + r"\b", flags=re.IGNORECASE)
    return pattern.sub(token, text)


def _scrub_args(args: object, pepper: str) -> object:
    if isinstance(args, tuple):
        return tuple(_scrub_item(item, pepper) for item in args)
    if isinstance(args, Mapping):
        return {key: _scrub_item(value, pepper) for key, value in args.items()}
    return args


def _scrub_item(value: object, pepper: str) -> object:
    if isinstance(value, str):
        return scrub_text(value, pepper=pepper)
    return value
