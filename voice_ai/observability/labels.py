"""Allowlisted metric labels.

Keys and values are closed sets. A phone number, an email address, or any
other free-text label is rejected. The exception text never includes the
rejected key or value.
"""

from __future__ import annotations

from collections.abc import Mapping

_MIN_PHONE_DIGITS = 7
_SEPARATORS = frozenset(" \t().-")
_REASONS = frozenset({"phone", "email", "label_key", "label_value"})

ALLOWED_LABEL_VALUES: dict[str, frozenset[str]] = {
    "language": frozenset({"en", "fr", "en-US", "en-GB", "fr-FR", "fr-CA"}),
    "reason": frozenset({"money", "card", "pledge", "donation", "dtmf"}),
    "component": frozenset(
        {
            "actions",
            "narration",
            "orchestrator",
            "persona",
            "resilience",
            "tools",
            "worker",
        }
    ),
    "outcome": frozenset({"fallback", "guarded", "redacted", "refused"}),
    "snapshot": frozenset(
        {
            "film_chapters.en",
            "film_chapters.fr",
            "grib_summary",
            "sea_state",
        }
    ),
    "provider": frozenset({"fallback", "fake", "rules"}),
    "kind": frozenset({"barge_in", "interrupt"}),
}

ALLOWED_LABEL_KEYS = frozenset(ALLOWED_LABEL_VALUES)

# PII key names stay rejected even if a later edit adds one to the allowlist.
FORBIDDEN_LABEL_KEYS = frozenset(
    {
        "account_sid",
        "address",
        "ani",
        "call_sid",
        "caller",
        "caller_id",
        "dnis",
        "e-mail",
        "email",
        "ip",
        "msisdn",
        "name",
        "number",
        "password",
        "phone",
        "phone_number",
        "secret",
        "token",
        "user",
    }
)


class LabelRejected(ValueError):
    """A metric label failed the zero-PII allowlist.

    ``reason`` is ``phone``, ``email``, ``label_key``, or ``label_value``.
    The message does not include the rejected key or value.
    """

    def __init__(self, reason: str) -> None:
        if reason not in _REASONS:
            reason = "label_value"
        self.reason = reason
        super().__init__(f"metric label rejected: {reason}")


def validate_labels(
    labels: Mapping[str, str] | None,
) -> tuple[tuple[str, str], ...]:
    """Return labels sorted by key, or raise ``LabelRejected``."""
    if labels is None:
        return ()
    if isinstance(labels, (str, bytes)) or not isinstance(labels, Mapping):
        raise TypeError("labels must be a mapping of strings")
    normalized: list[tuple[str, str]] = []
    for key, value in labels.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise TypeError("labels must be a mapping of strings")
        reason = _reject_reason(key, value)
        if reason is not None:
            raise LabelRejected(reason)
        normalized.append((key, value))
    normalized.sort()
    return tuple(normalized)


def _reject_reason(key: str, value: str) -> str | None:
    if "@" in key or "@" in value:
        return "email"
    if "+" in key or "+" in value or _long_digit_run(key) or _long_digit_run(value):
        return "phone"
    if key in FORBIDDEN_LABEL_KEYS or key not in ALLOWED_LABEL_KEYS:
        return "label_key"
    if value not in ALLOWED_LABEL_VALUES[key]:
        return "label_value"
    return None


def _long_digit_run(text: str) -> bool:
    run = 0
    for character in text:
        if character.isdigit():
            run += 1
            if run >= _MIN_PHONE_DIGITS:
                return True
        elif character in _SEPARATORS:
            continue
        else:
            run = 0
    return False
