"""Kill-switch latch, cap compare, and file record."""

from __future__ import annotations

import errno
import subprocess
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.cost_guard.conftest import StateDisk, eventually, watches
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


@pytest.mark.parametrize("refusal", [errno.ENOSPC, errno.EROFS])
def test_a_trip_that_the_disk_refuses_applies_and_is_written_later(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
    refusal: int,
) -> None:
    path = tmp_path / "state.json"
    disk = StateDisk(monkeypatch)
    store = KillSwitchStore("10.00", path=path)
    disk.refusal = refusal
    tripped = store.observe("10.00", triggered_at="2026-12-02T16:00:00Z")
    assert tripped.active is True
    assert tripped.trigger_count == 1
    assert store.status() == tripped
    assert store.observe("0.00") == tripped
    assert not path.exists()
    assert "cost guard trip not written" in caplog.text

    disk.refusal = None
    assert store.status() == tripped
    other = KillSwitchStore("10.00", path=path)
    assert other.status() == tripped
    other.reset()
    assert store.status().active is False, "the trip came back after a reset"


def test_refused_trips_are_added_to_the_record(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "state.json"
    disk = StateDisk(monkeypatch)
    store = KillSwitchStore("10.00", path=path)
    store.observe("10.00", triggered_at="2026-12-02T16:00:00Z")
    store.reset()
    disk.refusal = errno.ENOSPC
    store.observe("10.00", triggered_at="2026-12-03T16:00:00Z")
    store.observe("11.00", triggered_at="2026-12-04T16:00:00Z")
    disk.refusal = None
    store.status()
    assert KillSwitchStore("10.00", path=path).status().as_dict() == {
        "active": True,
        "cap_usd": "10.00",
        "last_triggered_at": "2026-12-04T16:00:00Z",
        "trigger_count": 3,
    }


def test_a_reset_that_the_disk_refuses_leaves_the_trip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    disk = StateDisk(monkeypatch)
    store = KillSwitchStore("10.00", path=tmp_path / "state.json")
    disk.refusal = errno.ENOSPC
    store.observe("10.00", triggered_at="2026-12-02T16:00:00Z")
    with pytest.raises(CostGuardStateError):
        store.reset()
    assert store.status().active is True

    disk.refusal = None
    cleared = store.reset()
    assert cleared.active is False
    assert cleared.trigger_count == 1
    assert cleared.last_triggered_at == "2026-12-02T16:00:00Z"
    assert store.status() == cleared


def test_a_trip_received_while_the_file_is_corrupt_is_written_once_it_is_deleted(
    tmp_path: Path,
) -> None:
    path = tmp_path / "state.json"
    path.write_text("{", encoding="utf-8")
    store = KillSwitchStore("10.00", path=path)
    with pytest.raises(CostGuardStateError):
        store.observe("9.99")
    assert store.observe("10.00").active is True
    assert store.status().active is True
    with pytest.raises(CostGuardStateError):
        store.reset()
    assert path.read_text(encoding="utf-8") == "{"

    path.unlink()
    assert store.status().active is True
    assert KillSwitchStore("10.00", path=path).status().active is True


@pytest.fixture
def watched(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[KillSwitchStore]:
    monkeypatch.setattr("voice_ai.cost_guard.store._WATCH_SECONDS", 0.01)
    store = KillSwitchStore("10.00", path=tmp_path / "state.json")
    store.start_watching()
    yield store
    store.stop_watching()


def _is_unreadable(store: KillSwitchStore) -> bool:
    try:
        store.status()
    except CostGuardStateError:
        return True
    return False


def test_a_watched_file_changed_by_another_process_is_seen(
    watched: KillSwitchStore, tmp_path: Path
) -> None:
    path = tmp_path / "state.json"
    other = KillSwitchStore("10.00", path=path)
    assert watched.status().active is False
    other.observe("10.00", triggered_at="2026-12-02T16:00:00Z")
    assert eventually(lambda: watched.status().active)
    other.reset()
    assert eventually(lambda: not watched.status().active)
    path.write_text("{", encoding="utf-8")
    assert eventually(lambda: _is_unreadable(watched))
    path.unlink()
    assert eventually(lambda: not _is_unreadable(watched))
    assert watched.status().trigger_count == 0


def test_a_watched_store_sees_its_own_writes_before_the_next_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("voice_ai.cost_guard.store._WATCH_SECONDS", 60)
    store = KillSwitchStore("10.00", path=tmp_path / "state.json")
    store.start_watching()
    try:
        store.observe("10.00")
        assert store.status().active is True
        store.reset()
        assert store.status().active is False
    finally:
        store.stop_watching()


def test_a_watched_store_applies_a_refused_trip_before_the_next_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("voice_ai.cost_guard.store._WATCH_SECONDS", 60)
    disk = StateDisk(monkeypatch)
    store = KillSwitchStore("10.00", path=tmp_path / "state.json")
    store.start_watching()
    try:
        disk.refusal = errno.ENOSPC
        store.observe("10.00")
        assert store.status().active is True
    finally:
        store.stop_watching()


def test_the_watch_ends_and_status_reads_the_file_again(
    watched: KillSwitchStore, tmp_path: Path
) -> None:
    assert eventually(lambda: watches() == 1)
    watched.stop_watching()
    assert eventually(lambda: watches() == 0)
    (tmp_path / "state.json").write_text("{", encoding="utf-8")
    assert _is_unreadable(watched)


def test_a_store_without_a_file_has_nothing_to_watch(store: KillSwitchStore) -> None:
    store.start_watching()
    assert eventually(lambda: watches() == 0)
    store.observe("10.00")
    assert store.status().active is True


def test_a_slow_disk_shows_in_the_server_log(tmp_path: Path) -> None:
    # In a new process, with the logging of uvicorn: pytest adds handlers of its own.
    script = f"""
import logging.config
import uvicorn.config
from voice_ai.cost_guard import store
logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
store._SLOW_ANSWER_SECONDS = -1
store.KillSwitchStore("10.00", path={str(tmp_path / "state.json")!r}).start_watching()
"""
    server = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert "to give the cost guard state" in server.stderr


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
