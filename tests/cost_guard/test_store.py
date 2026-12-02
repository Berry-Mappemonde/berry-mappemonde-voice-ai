"""Kill-switch latch, cap compare, and file record."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from voice_ai.cost_guard.errors import CostGuardConfigError, CostGuardStateError, UsagePayloadError
from voice_ai.cost_guard.store import KillSwitchStore, parse_usd


def test_equal_value_trips_and_lower_value_does_not() -> None:
    store = KillSwitchStore("10.00")
    under = store.observe("9.99", triggered_at="2026-12-02T15:00:00Z")
    assert under.active is False
    assert under.trigger_count == 0
    assert under.last_triggered_at is None
    hit = store.observe("10.00", triggered_at="2026-12-02T16:00:00Z")
    assert hit.active is True
    assert hit.trigger_count == 1
    assert hit.last_triggered_at == "2026-12-02T16:00:00Z"
    assert hit.as_dict() == {
        "active": True,
        "cap_usd": "10.00",
        "last_triggered_at": "2026-12-02T16:00:00Z",
        "trigger_count": 1,
    }


def test_value_above_the_cap_increments_again() -> None:
    store = KillSwitchStore("10.00")
    store.observe("10.01", triggered_at="2026-12-02T16:00:00Z")
    second = store.observe("12.00", triggered_at="2026-12-02T17:00:00Z")
    assert second.active is True
    assert second.trigger_count == 2
    assert second.last_triggered_at == "2026-12-02T17:00:00Z"


def test_under_cap_does_not_clear_the_latch() -> None:
    store = KillSwitchStore("10.00")
    store.observe("10.00", triggered_at="2026-12-02T16:00:00Z")
    later = store.observe("0.00")
    assert later.active is True
    assert later.trigger_count == 1
    assert later.last_triggered_at == "2026-12-02T16:00:00Z"


def test_reset_clears_the_flag_and_keeps_history() -> None:
    store = KillSwitchStore("10.00")
    store.observe("10.00", triggered_at="2026-12-02T16:00:00Z")
    cleared = store.reset()
    assert cleared.active is False
    assert cleared.trigger_count == 1
    assert cleared.last_triggered_at == "2026-12-02T16:00:00Z"
    again = store.observe("10.00", triggered_at="2026-12-02T18:00:00Z")
    assert again.active is True
    assert again.trigger_count == 2


def test_memory_stores_do_not_share_a_latch() -> None:
    left = KillSwitchStore("1.00")
    right = KillSwitchStore("1.00")
    left.observe("1.00", triggered_at="2026-12-02T16:00:00Z")
    assert left.status().active is True
    assert right.status().active is False


def test_missing_timestamp_uses_the_injected_clock() -> None:
    moment = datetime(2026, 12, 2, 16, 0, tzinfo=UTC)
    store = KillSwitchStore("3.00", clock=lambda: moment)
    state = store.observe("3.50")
    assert state.last_triggered_at == "2026-12-02T16:00:00Z"


def test_cent_rounding_hits_the_cap() -> None:
    store = KillSwitchStore("10.00")
    assert store.observe("9.994").active is False
    assert store.observe("9.995", triggered_at="2026-12-02T16:00:00Z").active is True


def test_zero_cap_trips_on_zero() -> None:
    store = KillSwitchStore("0.00")
    state = store.observe("0.00", triggered_at="2026-12-02T16:00:00Z")
    assert state.active is True
    assert state.as_dict()["cap_usd"] == "0.00"


def test_bad_cap_is_rejected() -> None:
    with pytest.raises(CostGuardConfigError):
        KillSwitchStore("not-a-cap")
    with pytest.raises(CostGuardConfigError):
        KillSwitchStore("-1.00")
    with pytest.raises(CostGuardConfigError):
        KillSwitchStore(True)  # type: ignore[arg-type]


def test_bad_current_value_does_not_trip() -> None:
    store = KillSwitchStore("10.00")
    with pytest.raises(UsagePayloadError):
        store.observe("10.00.1")
    assert store.status().active is False


def test_file_store_persists_trip_and_reset(tmp_path) -> None:
    path = tmp_path / "nested" / "state.json"
    first = KillSwitchStore("10.00", path=path)
    assert not path.exists()
    first.observe("10.00", triggered_at="2026-12-02T16:00:00Z")
    text = path.read_text(encoding="utf-8")
    assert "test-auth-token" not in text
    second = KillSwitchStore("25.50", path=path)
    loaded = second.status()
    assert loaded.active is True
    assert loaded.trigger_count == 1
    assert loaded.as_dict()["cap_usd"] == "25.50"
    second.reset()
    third = KillSwitchStore("25.50", path=path)
    cleared = third.status()
    assert cleared.active is False
    assert cleared.trigger_count == 1
    assert cleared.last_triggered_at == "2026-12-02T16:00:00Z"


def test_changed_cap_does_not_clear_a_latched_file(tmp_path) -> None:
    path = tmp_path / "state.json"
    KillSwitchStore("1.00", path=path).observe("1.00", triggered_at="2026-12-02T16:00:00Z")
    reopened = KillSwitchStore("50.00", path=path)
    assert reopened.status().active is True
    assert reopened.observe("10.00").trigger_count == 1
    assert reopened.observe("50.00", triggered_at="2026-12-02T17:00:00Z").trigger_count == 2


def test_corrupt_file_is_not_rewritten_as_idle(tmp_path) -> None:
    path = tmp_path / "state.json"
    path.write_text("{", encoding="utf-8")
    store = KillSwitchStore("5.00", path=path)
    with pytest.raises(CostGuardStateError):
        store.status()
    with pytest.raises(CostGuardStateError):
        store.reset()
    assert path.read_text(encoding="utf-8") == "{"


def test_from_env_reads_names_only(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "2.50")
    monkeypatch.setenv("VOICE_AI_COST_GUARD_STATE_PATH", str(tmp_path / "state.json"))
    store = KillSwitchStore.from_env()
    assert store.status().as_dict()["cap_usd"] == "2.50"
    assert store.status().active is False


def test_from_env_requires_a_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VOICE_AI_COST_CAP_USD", raising=False)
    with pytest.raises(CostGuardConfigError):
        KillSwitchStore.from_env()


def test_parse_usd_quantizes_to_cents() -> None:
    assert parse_usd("10") == parse_usd("10.00")
    assert parse_usd("10.5") == parse_usd("10.50")
    assert f"{parse_usd('10.005'):.2f}" == "10.01"
