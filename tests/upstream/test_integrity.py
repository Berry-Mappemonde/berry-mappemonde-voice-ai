"""Offline integrity checks: freshness, bounds, and provenance."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from tests.upstream.recorded import CYCLE, LATITUDE, LONGITUDE, NOW, STAMP, load
from voice_ai.upstream import OpenMeteoMarineAdapter, SnapshotIntegrityChecker
from voice_ai.upstream.schema import GRIB_SUMMARY_NAME, SEA_STATE_NAME

MARINE = load("marine.json")
FORECAST = load("forecast_kn.json")


def _store(directory: Path, now: datetime = NOW) -> None:
    OpenMeteoMarineAdapter().store(
        directory,
        MARINE,
        FORECAST,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=now,
    )


def _codes(report, name: str) -> set[str]:
    match = next(item for item in report.files if item.name == name)
    return {finding.code for finding in match.findings}


def test_a_fresh_directory_passes(tmp_path: Path) -> None:
    _store(tmp_path)
    before = (tmp_path / SEA_STATE_NAME).read_bytes()
    report = SnapshotIntegrityChecker(now=NOW).check_dir(tmp_path)
    assert report.ok is True
    assert report.checked_at == STAMP
    assert report.max_age_hours == 6
    assert [item.name for item in report.files] == [SEA_STATE_NAME, GRIB_SUMMARY_NAME]
    for item in report.files:
        assert item.fresh is True
        assert item.stale is False
        assert item.findings == ()
        assert item.cycle == CYCLE
        assert item.fetched_at == STAMP
    assert report.files[0].provider == "open-meteo-marine"
    assert report.files[0].source_host == "marine-api.open-meteo.com"
    assert report.files[1].provider == "open-meteo-forecast"
    assert report.files[1].source_host == "api.open-meteo.com"
    assert (tmp_path / SEA_STATE_NAME).read_bytes() == before


def test_worker_style_observation_time_is_accepted(tmp_path: Path) -> None:
    _store(tmp_path)
    path = tmp_path / SEA_STATE_NAME
    document = json.loads(path.read_text(encoding="utf-8"))
    document["payload"]["time"] = "2026-12-02T07:00"
    path.write_text(json.dumps(document), encoding="utf-8")
    report = SnapshotIntegrityChecker(now=NOW).check_dir(tmp_path)
    assert report.ok is True


def test_age_budget_is_one_gfs_cycle(tmp_path: Path) -> None:
    _store(tmp_path)
    almost = SnapshotIntegrityChecker(now=NOW + timedelta(hours=6) - timedelta(seconds=1)).check_dir(
        tmp_path
    )
    assert almost.ok is True
    expired = SnapshotIntegrityChecker(now=NOW + timedelta(hours=6)).check_dir(tmp_path)
    assert expired.ok is False
    assert _codes(expired, SEA_STATE_NAME) == {"stale_age"}
    assert expired.files[0].stale is False
    assert expired.files[0].fresh is False


def test_stale_flag_fails_the_check(tmp_path: Path) -> None:
    _store(tmp_path)
    path = tmp_path / GRIB_SUMMARY_NAME
    document = json.loads(path.read_text(encoding="utf-8"))
    document["stale"] = True
    path.write_text(json.dumps(document), encoding="utf-8")
    report = SnapshotIntegrityChecker(now=NOW).check_dir(tmp_path)
    assert report.ok is False
    assert "stale_flag" in _codes(report, GRIB_SUMMARY_NAME)
    assert "stale_flag" not in _codes(report, SEA_STATE_NAME)


def test_numeric_bounds_and_gust_and_speed_consistency(tmp_path: Path) -> None:
    _store(tmp_path)
    sea_path = tmp_path / SEA_STATE_NAME
    sea = json.loads(sea_path.read_text(encoding="utf-8"))
    sea["payload"]["wave"]["height_m"] = 80
    sea["payload"]["current"]["speed_knots"] = 9
    sea_path.write_text(json.dumps(sea), encoding="utf-8")
    wind_path = tmp_path / GRIB_SUMMARY_NAME
    wind = json.loads(wind_path.read_text(encoding="utf-8"))
    wind["payload"]["wind"]["gusts_kn"] = 1
    wind_path.write_text(json.dumps(wind), encoding="utf-8")
    report = SnapshotIntegrityChecker(now=NOW).check_dir(tmp_path)
    assert "out_of_bounds" in _codes(report, SEA_STATE_NAME)
    assert "inconsistent_speed" in _codes(report, SEA_STATE_NAME)
    assert "gust_below_wind" in _codes(report, GRIB_SUMMARY_NAME)
    blob = json.dumps(report.to_dict())
    assert "80" not in blob


def test_denied_and_foreign_sources_stay_out_of_the_report(tmp_path: Path) -> None:
    _store(tmp_path)
    sea_path = tmp_path / SEA_STATE_NAME
    sea = json.loads(sea_path.read_text(encoding="utf-8"))
    sea["source"] = "https://user:secret@naviguide.fr/voyage"
    sea_path.write_text(json.dumps(sea), encoding="utf-8")
    wind_path = tmp_path / GRIB_SUMMARY_NAME
    wind = json.loads(wind_path.read_text(encoding="utf-8"))
    wind["source"] = "https://example.com/v1/forecast"
    wind_path.write_text(json.dumps(wind), encoding="utf-8")
    report = SnapshotIntegrityChecker(now=NOW).check_dir(tmp_path)
    blob = json.dumps(report.to_dict()).lower()
    assert "naviguide" not in blob
    assert "blueintelligence" not in blob
    assert "example.com" not in blob
    assert "secret" not in blob
    assert "denied_host" in _codes(report, SEA_STATE_NAME)
    assert report.files[0].source_host is None
    assert "provenance_source" in _codes(report, GRIB_SUMMARY_NAME)
    assert report.ok is False


def test_missing_directory_is_not_created(tmp_path: Path) -> None:
    missing = tmp_path / "absent"
    report = SnapshotIntegrityChecker(now=NOW).check_dir(missing)
    assert report.ok is False
    assert not missing.exists()
    assert _codes(report, SEA_STATE_NAME) == {"missing_file"}
    assert _codes(report, GRIB_SUMMARY_NAME) == {"missing_file"}


def test_cycle_window_and_disagreement(tmp_path: Path) -> None:
    _store(tmp_path)
    sea_path = tmp_path / SEA_STATE_NAME
    sea = json.loads(sea_path.read_text(encoding="utf-8"))
    sea["fetched_at"] = "2026-12-02T12:00:00Z"
    sea_path.write_text(json.dumps(sea), encoding="utf-8")
    wind_path = tmp_path / GRIB_SUMMARY_NAME
    wind = json.loads(wind_path.read_text(encoding="utf-8"))
    wind["cycle"] = "2026-12-02T12:00:00Z"
    wind["naviguide_cycle"] = "2026-12-02T12:00:00Z"
    wind["fetched_at"] = "2026-12-02T12:00:00Z"
    wind_path.write_text(json.dumps(wind), encoding="utf-8")
    moment = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
    report = SnapshotIntegrityChecker(now=moment).check_dir(tmp_path)
    assert "cycle_window" in _codes(report, SEA_STATE_NAME)
    assert "cycle_disagreement" in _codes(report, SEA_STATE_NAME)
    assert "cycle_disagreement" in _codes(report, GRIB_SUMMARY_NAME)
    assert report.ok is False


def test_a_non_directory_and_a_huge_file(tmp_path: Path) -> None:
    file_path = tmp_path / "not-a-dir"
    file_path.write_text("{}", encoding="utf-8")
    report = SnapshotIntegrityChecker(now=NOW).check_dir(file_path)
    assert report.ok is False
    assert _codes(report, SEA_STATE_NAME) == {"not_a_directory"}

    _store(tmp_path)
    huge = tmp_path / SEA_STATE_NAME
    huge.write_bytes(b"{" + b" " * 1_000_001)
    oversized = SnapshotIntegrityChecker(now=NOW).check_dir(tmp_path)
    assert "too_large" in _codes(oversized, SEA_STATE_NAME)
    assert oversized.files[0].readable is False
