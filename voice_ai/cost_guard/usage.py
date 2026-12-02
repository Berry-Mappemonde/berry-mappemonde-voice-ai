"""Apply a Twilio usage-trigger form to the kill switch.

The callback is a price total. ``CurrentValue`` is compared with the
configured cap. ``TriggerValue`` is not the cap. Count-style callbacks are
refused so a call count cannot be read as a USD amount.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from voice_ai.cost_guard.errors import UsagePayloadError
from voice_ai.cost_guard.store import KillSwitchState, KillSwitchStore, format_timestamp

_MAX_STAMP_CHARS = 128


def apply_usage_trigger(
    store: KillSwitchStore,
    params: Mapping[str, str],
) -> KillSwitchState:
    """Trip ``store`` when the callback's current price hits the cap."""
    _require_price_trigger(params)
    current = _required_text(params, "CurrentValue")
    if current.strip() == "":
        raise UsagePayloadError("CurrentValue is missing")
    raw_time = _optional_text(params, "DateFired")
    if raw_time is None or raw_time.strip() == "":
        return store.observe(current)
    return store.observe(current, triggered_at=normalize_triggered_at(raw_time))


def normalize_triggered_at(value: str) -> str:
    """Return a UTC ``Z`` timestamp from an ISO-8601 or RFC 2822 value."""
    text = value.strip()
    if not text or len(text) > _MAX_STAMP_CHARS or ":" not in text:
        raise UsagePayloadError("DateFired is not a timestamp")
    parsed = _try_iso(text)
    if parsed is None:
        parsed = _try_rfc2822(text)
    if parsed is None:
        raise UsagePayloadError("DateFired is not a timestamp")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    parsed = parsed.astimezone(UTC).replace(microsecond=0)
    if parsed.year < 2000 or parsed.year > 2100:
        raise UsagePayloadError("DateFired is not a timestamp")
    return format_timestamp(parsed)


def _require_price_trigger(params: Mapping[str, str]) -> None:
    trigger_by = _optional_text(params, "TriggerBy")
    if trigger_by is not None and trigger_by.strip() and trigger_by.strip().lower() != "price":
        raise UsagePayloadError("TriggerBy must be price")
    category = _optional_text(params, "UsageCategory")
    if category is not None and category.strip() and category.strip().lower() != "totalprice":
        raise UsagePayloadError("UsageCategory must be totalprice")


def _required_text(params: Mapping[str, str], name: str) -> str:
    if name not in params:
        raise UsagePayloadError("CurrentValue is missing")
    value = params[name]
    if not isinstance(value, str):
        raise UsagePayloadError("CurrentValue is not a USD amount")
    return value


def _optional_text(params: Mapping[str, str], name: str) -> str | None:
    if name not in params:
        return None
    value = params[name]
    if not isinstance(value, str):
        raise UsagePayloadError("callback field is not a string")
    return value


def _try_iso(value: str) -> datetime | None:
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _try_rfc2822(value: str) -> datetime | None:
    try:
        return parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
