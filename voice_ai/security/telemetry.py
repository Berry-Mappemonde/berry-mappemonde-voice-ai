"""Structured call telemetry with no raw phone numbers, emails, or caller names.

A record can carry turn latency, barge-in count, a tool name and status, a
language switch, a fallback tier, and an anti-fraud trigger. Contact fields are
replaced with deterministic tokens before the JSON line is logged.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from voice_ai.security.pii import (
    email_token,
    hash_pii,
    install_contact_scrubber,
    name_token,
    phone_token,
    scrub_text,
    telemetry_pepper,
)

logger = logging.getLogger("voice_ai.security.telemetry")
install_contact_scrubber(logger)

_EVENTS = frozenset(
    {
        "call.started",
        "call.ended",
        "call.turn",
        "call.barge_in",
        "call.tool",
        "call.language_switch",
        "call.fallback",
        "call.antifraud",
    }
)
_TOOL_STATUSES = frozenset({"ok", "error", "timeout", "refused"})
_IDENTIFIER = re.compile(r"[a-z][a-z0-9_.:-]{0,63}\Z")
_LANGUAGE = re.compile(r"(?:en|fr)(?:-[A-Z]{2})?\Z")
_CALL_SID = re.compile(r"CA[0-9a-fA-F]{32}\Z")
_DETAIL_LIMIT = 2_000


@dataclass(frozen=True, slots=True)
class CallTelemetry:
    """One call-lifecycle event. Constructors reject raw contact data in identifiers."""

    event: str
    call_sid: str | None = None
    turn_latency_ms: int | None = None
    barge_in_count: int | None = None
    tool_name: str | None = None
    tool_status: str | None = None
    from_language: str | None = None
    to_language: str | None = None
    fallback_tier: str | None = None
    antifraud_trigger: str | None = None
    caller_phone: str | None = field(default=None, repr=False)
    caller_email: str | None = field(default=None, repr=False)
    caller_name: str | None = field(default=None, repr=False)
    detail: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.event not in _EVENTS:
            raise ValueError("event is not a call lifecycle event")
        _optional_int("turn_latency_ms", self.turn_latency_ms, 3_600_000)
        _optional_int("barge_in_count", self.barge_in_count, 10_000)
        _optional_identifier("tool_name", self.tool_name)
        if self.tool_status is not None and self.tool_status not in _TOOL_STATUSES:
            raise ValueError("tool_status is not a known status")
        _optional_language("from_language", self.from_language)
        _optional_language("to_language", self.to_language)
        _optional_identifier("fallback_tier", self.fallback_tier)
        _optional_identifier("antifraud_trigger", self.antifraud_trigger)
        if self.detail is not None:
            if not isinstance(self.detail, str):
                raise TypeError("detail must be a string")
            if len(self.detail) > _DETAIL_LIMIT:
                raise ValueError("detail is too long")
        _require_event_fields(self)

    def public_view(self, pepper: str) -> dict[str, object]:
        """Return the log payload. Contact fields are tokens, never the raw value."""
        payload: dict[str, object] = {"event": self.event}
        if self.call_sid is not None:
            payload["call_sid"] = _public_call_sid(self.call_sid, pepper)
        if self.turn_latency_ms is not None:
            payload["turn_latency_ms"] = self.turn_latency_ms
        if self.barge_in_count is not None:
            payload["barge_in_count"] = self.barge_in_count
        if self.tool_name is not None:
            payload["tool_name"] = self.tool_name
        if self.tool_status is not None:
            payload["tool_status"] = self.tool_status
        if self.from_language is not None:
            payload["from_language"] = self.from_language
        if self.to_language is not None:
            payload["to_language"] = self.to_language
        if self.fallback_tier is not None:
            payload["fallback_tier"] = self.fallback_tier
        if self.antifraud_trigger is not None:
            payload["antifraud_trigger"] = self.antifraud_trigger
        if self.caller_phone is not None:
            payload["caller_phone"] = phone_token(self.caller_phone, pepper=pepper)
        if self.caller_email is not None:
            payload["caller_email"] = email_token(self.caller_email, pepper=pepper)
        if self.caller_name is not None:
            payload["caller_name"] = name_token(self.caller_name, pepper=pepper)
        if self.detail is not None:
            names = (self.caller_name,) if isinstance(self.caller_name, str) else ()
            payload["detail"] = scrub_text(self.detail, names=names, pepper=pepper)
        return payload


class CallTelemetryLogger:
    """Write one JSON object per event on ``voice_ai.security.telemetry``."""

    def __init__(self, target: logging.Logger | None = None, *, pepper: str | None = None) -> None:
        self._logger = target if target is not None else logger
        install_contact_scrubber(self._logger)
        self._pepper = pepper

    def emit(self, event: CallTelemetry) -> dict[str, object]:
        """Log ``event`` and return the same object that was written."""
        if not isinstance(event, CallTelemetry):
            raise TypeError("event must be CallTelemetry")
        pepper = telemetry_pepper() if self._pepper is None else self._pepper
        payload = event.public_view(pepper)
        line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        names = (event.caller_name,) if isinstance(event.caller_name, str) else ()
        safe = scrub_text(line, names=names, pepper=pepper)
        self._logger.info("%s", safe)
        parsed = json.loads(safe)
        if not isinstance(parsed, dict):
            raise TypeError("telemetry payload must be a JSON object")
        return parsed


def _require_event_fields(event: CallTelemetry) -> None:
    if event.event == "call.turn" and event.turn_latency_ms is None:
        raise ValueError("call.turn requires turn_latency_ms")
    if event.event == "call.barge_in" and event.barge_in_count is None:
        raise ValueError("call.barge_in requires barge_in_count")
    if event.event == "call.tool" and (event.tool_name is None or event.tool_status is None):
        raise ValueError("call.tool requires tool_name and tool_status")
    if event.event == "call.language_switch" and (
        event.from_language is None or event.to_language is None
    ):
        raise ValueError("call.language_switch requires from_language and to_language")
    if event.event == "call.fallback" and event.fallback_tier is None:
        raise ValueError("call.fallback requires fallback_tier")
    if event.event == "call.antifraud" and event.antifraud_trigger is None:
        raise ValueError("call.antifraud requires antifraud_trigger")


def _optional_int(name: str, value: object, upper: int) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < 0 or value > upper:
        raise ValueError(f"{name} is out of range")


def _optional_identifier(name: str, value: object) -> None:
    if value is None:
        return
    if not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None:
        raise ValueError(f"{name} must be a lowercase identifier")


def _optional_language(name: str, value: object) -> None:
    if value is None:
        return
    if not isinstance(value, str) or _LANGUAGE.fullmatch(value) is None:
        raise ValueError(f"{name} must be en or fr")


def _public_call_sid(value: str, pepper: str) -> str:
    if not isinstance(value, str):
        raise TypeError("call_sid must be a string")
    if _CALL_SID.fullmatch(value):
        return value
    stripped = value.strip()
    if stripped == "":
        return "call:unusable"
    return hash_pii("call", stripped.casefold(), pepper=pepper)
