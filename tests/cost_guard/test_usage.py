"""Usage-trigger field rules and timestamp parsing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from voice_ai.cost_guard import usage
from voice_ai.cost_guard.errors import UsagePayloadError
from voice_ai.cost_guard.store import KillSwitchStore
from voice_ai.cost_guard.usage import CallUsage, apply_usage_trigger, normalize_triggered_at


def test_call_usage_counts_overlapping_sessions_and_rolls_over_at_utc_midnight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tick = 0.0
    start = datetime(2026, 12, 5, 23, 59, 20, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (start + timedelta(seconds=tick)).astimezone(tz)

    monkeypatch.setattr(usage, "monotonic", lambda: tick)
    monkeypatch.setattr(usage, "datetime", Clock)
    tracker = CallUsage(daily_minutes=1, max_concurrent_calls=2)
    assert tracker.start() is None
    tick = 10.0
    assert tracker.start() is None
    tick = 34.0
    assert tracker.minute_block_reason() is None  # 34 + 24 seconds
    tick = 35.0
    assert tracker.minute_block_reason() == "daily call minutes cap reached"
    tick = 42.0
    assert tracker.minute_block_reason() is None  # 2 seconds each in the new day
    tracker.finish()
    tick = 97.0
    assert tracker.minute_block_reason() is None
    tick = 98.0
    assert tracker.minute_block_reason() == "daily call minutes cap reached"
    tracker.finish()


def test_price_total_at_the_cap_trips() -> None:
    store = KillSwitchStore("10.00")
    state = apply_usage_trigger(
        store,
        {
            "CurrentValue": "10.00",
            "TriggerValue": "50.00",
            "TriggerBy": "price",
            "UsageCategory": "totalprice",
            "DateFired": "Wed, 02 Dec 2026 16:00:00 +0000",
            "AccountSid": "ACtest",
        },
    )
    assert state.active is True
    assert state.trigger_count == 1
    assert state.last_triggered_at == "2026-12-02T16:00:00Z"
    assert "ACtest" not in str(state.as_dict())


def test_trigger_value_does_not_replace_the_configured_cap() -> None:
    store = KillSwitchStore("10.00")
    state = apply_usage_trigger(
        store,
        {
            "CurrentValue": "9.00",
            "TriggerValue": "1.00",
            "TriggerBy": "price",
            "UsageCategory": "totalprice",
        },
    )
    assert state.active is False
    assert state.trigger_count == 0


def test_iso_timestamp_is_normalized() -> None:
    assert normalize_triggered_at("2026-12-02T16:00:00Z") == "2026-12-02T16:00:00Z"
    assert normalize_triggered_at("2026-12-02T16:00:00+00:00") == "2026-12-02T16:00:00Z"


def test_count_trigger_is_rejected() -> None:
    store = KillSwitchStore("10.00")
    with pytest.raises(UsagePayloadError):
        apply_usage_trigger(
            store,
            {"CurrentValue": "1000", "TriggerBy": "count", "UsageCategory": "totalprice"},
        )
    assert store.status().active is False


def test_non_price_category_is_rejected() -> None:
    store = KillSwitchStore("10.00")
    with pytest.raises(UsagePayloadError):
        apply_usage_trigger(store, {"CurrentValue": "1000", "UsageCategory": "calls"})
    assert store.status().active is False


def test_missing_current_value_is_rejected() -> None:
    store = KillSwitchStore("10.00")
    with pytest.raises(UsagePayloadError):
        apply_usage_trigger(store, {"TriggerBy": "price", "UsageCategory": "totalprice"})
    assert store.status().active is False


def test_bad_timestamp_is_rejected() -> None:
    with pytest.raises(UsagePayloadError):
        normalize_triggered_at("not-a-timestamp")
    with pytest.raises(UsagePayloadError):
        normalize_triggered_at("2026-12-02")
