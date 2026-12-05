"""Apply a Twilio usage-trigger form to the kill switch.

The callback is a price total. ``CurrentValue`` is compared with the
configured cap. ``TriggerValue`` is not the cap. Count-style callbacks are
refused so a call count cannot be read as a USD amount.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic

from voice_ai.cost_guard.config import (
    DAILY_CALL_MINUTES_CAP_ENV,
    DEFAULT_DAILY_CALL_MINUTES_CAP,
    DEFAULT_MAX_CONCURRENT_CALLS,
    MAX_CONCURRENT_CALLS_ENV,
    positive_limit_from_env,
)
from voice_ai.cost_guard.errors import UsagePayloadError
from voice_ai.cost_guard.store import KillSwitchState, KillSwitchStore, format_timestamp

_MAX_STAMP_CHARS = 128


class CallUsage:
    """Aggregate elapsed time for all relay sockets in one process, per UTC day.

    The relay's event loop owns this counter. Admission and reservation run
    together without yielding, so two sockets cannot claim the same slot.
    """

    def __init__(self, *, daily_minutes: int, max_concurrent_calls: int) -> None:
        if daily_minutes < 1 or max_concurrent_calls < 1:
            raise ValueError("relay usage limits must be positive")
        self._cap_seconds = daily_minutes * 60
        self._max_concurrent = max_concurrent_calls
        self._active = 0
        self._seconds = 0.0
        self._last_tick = monotonic()
        self._day = datetime.now(UTC).date()

    @classmethod
    def from_env(cls) -> CallUsage:
        return cls(
            daily_minutes=positive_limit_from_env(
                DAILY_CALL_MINUTES_CAP_ENV, DEFAULT_DAILY_CALL_MINUTES_CAP
            ),
            max_concurrent_calls=positive_limit_from_env(
                MAX_CONCURRENT_CALLS_ENV, DEFAULT_MAX_CONCURRENT_CALLS
            ),
        )

    def minute_block_reason(self) -> str | None:
        self._account_elapsed()
        if self._seconds >= self._cap_seconds:
            return "daily call minutes cap reached"
        return None

    def admission_block_reason(self) -> str | None:
        reason = self.minute_block_reason()
        if reason is None and self._active >= self._max_concurrent:
            return "concurrent call limit reached"
        return reason

    def start(self) -> str | None:
        reason = self.admission_block_reason()
        if reason is None:
            self._active += 1
        return reason

    def finish(self) -> None:
        self._account_elapsed()
        self._active -= 1

    def _account_elapsed(self) -> None:
        tick = monotonic()
        elapsed = tick - self._last_tick
        self._last_tick = tick
        now = datetime.now(UTC)
        if now.date() != self._day:
            self._day = now.date()
            self._seconds = 0.0
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
            elapsed = min(elapsed, (now - midnight).total_seconds())
        self._seconds += elapsed * self._active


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
