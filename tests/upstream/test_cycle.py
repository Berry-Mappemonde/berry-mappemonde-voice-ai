"""Six-hour GFS cycle boundaries, including the worker's cycle id."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from voice_ai.upstream.cycle import GFS_CYCLE_HOURS, gfs_cycle_id, is_cycle_instant
from voice_ai.worker.snapshot import gfs_cycle_id as worker_cycle_id


@pytest.mark.parametrize(
    ("stamp", "cycle"),
    [
        ("2026-12-02T00:00:00+00:00", "2026-12-02T00:00:00Z"),
        ("2026-12-02T05:59:59+00:00", "2026-12-02T00:00:00Z"),
        ("2026-12-02T06:00:00+00:00", "2026-12-02T06:00:00Z"),
        ("2026-12-02T11:59:59+00:00", "2026-12-02T06:00:00Z"),
        ("2026-12-02T12:00:00+00:00", "2026-12-02T12:00:00Z"),
        ("2026-12-02T18:00:00+00:00", "2026-12-02T18:00:00Z"),
        ("2026-12-02T23:59:59+00:00", "2026-12-02T18:00:00Z"),
        ("2026-12-03T00:00:00+00:00", "2026-12-03T00:00:00Z"),
    ],
)
def test_gfs_cycle_boundaries_match_the_worker(stamp: str, cycle: str) -> None:
    moment = datetime.fromisoformat(stamp)
    assert GFS_CYCLE_HOURS == 6
    assert gfs_cycle_id(moment) == cycle
    assert gfs_cycle_id(moment) == worker_cycle_id(moment)
    assert is_cycle_instant(cycle) is True


def test_gfs_cycle_is_computed_in_utc() -> None:
    local = datetime(2026, 12, 2, 2, 30, tzinfo=timezone(timedelta(hours=-5)))
    assert gfs_cycle_id(local) == "2026-12-02T06:00:00Z"


def test_a_timestamp_inside_the_hour_is_not_a_cycle_boundary() -> None:
    assert is_cycle_instant("2026-12-02T07:30:00Z") is False
    assert is_cycle_instant("2026-12-02T06:00") is False
    assert is_cycle_instant("not-a-time") is False
