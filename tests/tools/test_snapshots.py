"""Fresh and stale local snapshots for weather and film."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests.tools.conftest import BROKEN, FRESH, HARNESS, STALE
from voice_ai.tools import get_boat_position_and_weather, get_film_chapter_info
from voice_ai.worker.snapshot import (
    FILM_EN_NAME,
    GRIB_SUMMARY_NAME,
    SEA_STATE_NAME,
    read_snapshot,
)

# An hour after the "fresh" fixtures and the harness fixtures were fetched.
NOW = "2026-12-02T07:00:00Z"


def _envelope(stale: bool, payload, fetched_at: str = "2026-12-02T06:00:00Z") -> dict:
    return {
        "source": "fixture",
        "fetched_at": fetched_at,
        "naviguide_cycle": fetched_at,
        "cycle": fetched_at,
        "stale": stale,
        "payload": payload,
    }


def test_fresh_fixture_reports_position_and_weather(grounded):
    result = get_boat_position_and_weather(snapshot_dir=FRESH, now=NOW)
    assert result.ok is True
    assert result.facts["stale"] is False
    assert result.facts["sea_state"]["stale"] is False
    assert result.facts["grib"]["stale"] is False
    assert result.facts["position"] == {"latitude": 14.6, "longitude": -61.05}
    assert result.facts["wave"]["height_m"] == 1.8
    assert result.facts["wave"]["period_s"] == 8
    assert result.facts["wind"]["speed_kn"] == 12
    assert result.facts["pressure_hpa"] == 1013
    assert result.spoken["en"] == (
        "The boat is near Fort-de-France. "
        "The waves are about 1.8 metres high, and the wind is about 12 knots."
    )
    assert result.spoken["fr"] == (
        "Le bateau est près de Fort-de-France. "
        "Les vagues font environ 1,8 mètre, et le vent souffle à environ 12 nœuds."
    )
    grounded(result)


def test_stale_fixture_keeps_the_old_reading_and_says_so(grounded):
    result = get_boat_position_and_weather(snapshot_dir=STALE)
    assert result.ok is True
    assert result.facts["stale"] is True
    assert result.facts["sea_state"]["stale"] is True
    assert result.facts["grib"]["stale"] is True
    assert result.facts["sea_state"]["error_type"] == "UpstreamError"
    assert result.facts["wave"]["height_m"] == 3.3
    assert result.facts["wind"]["speed_kn"] == 21
    assert result.facts["position"]["latitude"] == 16.2
    assert result.spoken["en"].startswith("My weather report is old")
    assert result.spoken["fr"].startswith("Mon relevé météo est ancien")
    assert "3.3" in result.spoken["en"]
    assert "21" in result.spoken["en"]
    assert "503" not in result.spoken["en"]
    assert "503" not in json.dumps(result.facts)
    grounded(result)


def test_mixed_freshness_is_not_called_fresh(tmp_path: Path, grounded):
    shutil.copy(FRESH / "sea_state.json", tmp_path / "sea_state.json")
    shutil.copy(STALE / "grib_summary.json", tmp_path / "grib_summary.json")
    result = get_boat_position_and_weather(snapshot_dir=tmp_path, now=NOW)
    assert result.ok is True
    assert result.facts["stale"] is True
    assert result.facts["sea_state"]["stale"] is False
    assert result.facts["grib"]["stale"] is True
    assert result.spoken["en"].startswith("My wind report is old")
    assert result.spoken["fr"].startswith("Mon relevé de vent est ancien")
    assert "sea report" not in result.spoken["en"]
    grounded(result)


def test_null_payload_does_not_invent_weather(tmp_path: Path, grounded):
    for name in (SEA_STATE_NAME, GRIB_SUMMARY_NAME):
        document = _envelope(True, None, "2026-11-01T00:00:00Z")
        (tmp_path / name).write_text(json.dumps(document), encoding="utf-8")
    result = get_boat_position_and_weather(snapshot_dir=tmp_path)
    assert result.ok is True
    assert result.facts["stale"] is True
    assert result.facts["wave"] is None
    assert result.facts["wind"] is None
    assert result.facts["position"] is None
    assert result.spoken["en"] == (
        "My weather report is old, so things may have changed. "
        "I don't have the boat's position. "
        "I don't have the wave height. I don't have the wind speed."
    )
    assert not any(character.isdigit() for character in result.spoken["fr"])
    grounded(result)


def test_unreadable_snapshot_is_not_fresh(grounded):
    result = get_boat_position_and_weather(snapshot_dir=BROKEN)
    assert result.ok is False
    assert result.facts["stale"] is True
    assert result.facts["sea_state"]["readable"] is False
    assert result.facts["grib"]["present"] is False
    assert result.spoken["en"] == (
        "I can't read my sea report. I have no wind report right now. "
        "I don't have the boat's position."
    )
    assert result.spoken["fr"] == (
        "Je n'arrive pas à lire mon relevé de mer. "
        "Je n'ai pas de relevé de vent pour le moment. "
        "Je n'ai pas la position du bateau."
    )
    grounded(result)


def test_harness_fixtures_have_weather_without_a_position(grounded):
    result = get_boat_position_and_weather(snapshot_dir=HARNESS, now=NOW)
    assert result.ok is True
    assert result.facts["stale"] is False
    assert result.facts["position"] is None
    assert result.facts["wave"]["height_m"] == 1.8
    assert result.facts["wind"]["speed_kn"] == 12
    assert result.facts["pressure_hpa"] == 1013
    assert "I don't have the boat's position" in result.spoken["en"]
    assert "position du bateau" in result.spoken["fr"]
    grounded(result)


def test_snapshot_dir_env_and_explicit_override(monkeypatch, tmp_path: Path, grounded):
    monkeypatch.setenv("SNAPSHOT_DIR", str(tmp_path))
    missing = get_boat_position_and_weather()
    assert missing.ok is False
    assert missing.facts["snapshot_dir_set"] is True
    grounded(missing)

    fresh = get_boat_position_and_weather(snapshot_dir=FRESH, now=NOW)
    assert fresh.facts["stale"] is False
    grounded(fresh)

    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)
    unset = get_boat_position_and_weather()
    assert unset.ok is False
    assert unset.facts["snapshot_dir_set"] is False
    assert unset.spoken["en"] == (
        "I have no weather report right now. I don't have the boat's position."
    )
    assert unset.spoken["fr"] == (
        "Je n'ai pas de relevé météo pour le moment. Je n'ai pas la position du bateau."
    )
    grounded(unset)


def test_weather_reads_through_the_worker(monkeypatch, grounded):
    calls: list[tuple[Path, str]] = []

    def spy(directory, name):
        calls.append((Path(directory), name))
        return read_snapshot(directory, name)

    monkeypatch.setattr("voice_ai.tools.snapshots.read_snapshot", spy)
    result = get_boat_position_and_weather(snapshot_dir=FRESH, now=NOW)
    assert {name for _, name in calls} == {SEA_STATE_NAME, GRIB_SUMMARY_NAME}
    assert all(path == FRESH for path, _ in calls)
    grounded(result)


def test_film_chapter_in_english_and_french(grounded):
    english = get_film_chapter_info(
        snapshot_dir=FRESH,
        language="en-US",
        chapter_id="leg-4",
    )
    assert english.ok is True
    assert english.facts["stale"] is False
    assert english.facts["found"] is True
    assert english.facts["language"] == "en"
    assert english.facts["chapter"]["distance_nm"] == 41
    assert english.facts["chapter"]["to_name"] == "Marigot"
    assert "41" in english.spoken["en"]
    assert "fresh" in english.spoken["en"]
    grounded(english)

    french = get_film_chapter_info(
        snapshot_dir=FRESH,
        language="fr_FR",
        chapter_id="leg-0",
    )
    assert french.facts["chapter"]["to_name"] == "Ajaccio (Corse)"
    assert "41" not in french.spoken["fr"]
    assert "nautical" not in french.spoken["en"]
    assert french.facts["chapter"]["t_start"] == "2026-05-15T08:00:00Z"
    grounded(french)

    overview = get_film_chapter_info(snapshot_dir=FRESH, language="fr")
    assert overview.facts["chapter_count"] == 2
    assert "2" in overview.spoken["en"]
    assert overview.facts["chapters"][0]["id"] == "leg-0"
    grounded(overview)


def test_stale_film_still_returns_the_chapter(grounded):
    result = get_film_chapter_info(
        snapshot_dir=STALE,
        language="en",
        chapter_id="leg-4",
    )
    assert result.ok is True
    assert result.facts["stale"] is True
    assert result.facts["film"]["error_type"] == "UpstreamError"
    assert "stale" in result.spoken["en"]
    assert "fresh" not in result.spoken["en"]
    assert "périmé" in result.spoken["fr"]
    assert "41" in result.spoken["fr"]
    grounded(result)


def test_harness_film_chapter(grounded):
    result = get_film_chapter_info(
        snapshot_dir=HARNESS,
        language="en",
        chapter_id="leg-1",
    )
    assert result.facts["stale"] is False
    assert result.facts["chapter"]["distance_nm"] == 5153
    assert "5153" in result.spoken["en"]
    assert "5153" in result.spoken["fr"]
    grounded(result)

    french = get_film_chapter_info(snapshot_dir=HARNESS, language="fr", chapter_id="leg-1")
    assert french.facts["chapter"]["text"].startswith("Le bateau")
    grounded(french)


def test_missing_chapter_and_missing_directory(monkeypatch, grounded):
    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)
    missing = get_film_chapter_info(chapter_id="leg-1")
    assert missing.ok is False
    assert missing.facts["stale"] is True
    assert missing.facts["snapshot_dir_set"] is False
    grounded(missing)

    unknown = get_film_chapter_info(snapshot_dir=FRESH, chapter_id="leg-99")
    assert unknown.ok is True
    assert unknown.facts["found"] is False
    assert unknown.facts["stale"] is False
    assert "do not have that chapter" in unknown.spoken["en"]
    grounded(unknown)


def test_snapshot_urls_are_not_copied(tmp_path: Path, grounded):
    marker = "https://example.test/marine"
    sea = _envelope(
        False,
        {
            "position": {"latitude": 1.5, "longitude": 2.5},
            "wave": {"height_m": 1.1, "period_s": 4, "direction_deg": 10},
        },
    )
    sea["source"] = marker
    grib = _envelope(
        False,
        {
            "position": {"latitude": 1.5, "longitude": 2.5},
            "wind": {"speed_kn": 9, "direction_deg": 11, "gusts_kn": 13},
            "pressure_hpa": 1002,
        },
    )
    grib["source"] = marker
    film = _envelope(
        False,
        {
            "lang": "en",
            "style": "spoken",
            "chapters": [
                {
                    "id": "leg-2",
                    "fromName": "Ajaccio",
                    "toName": marker,
                    "text": f"See {marker} for 77 miles.",
                    "distanceNm": 192,
                }
            ],
        },
    )
    (tmp_path / SEA_STATE_NAME).write_text(json.dumps(sea), encoding="utf-8")
    (tmp_path / GRIB_SUMMARY_NAME).write_text(json.dumps(grib), encoding="utf-8")
    (tmp_path / FILM_EN_NAME).write_text(json.dumps(film), encoding="utf-8")

    weather = get_boat_position_and_weather(snapshot_dir=tmp_path)
    chapter = get_film_chapter_info(
        snapshot_dir=tmp_path,
        language="en",
        chapter_id="leg-2",
    )
    for result in (weather, chapter):
        blob = json.dumps(result.to_dict())
        assert "://" not in blob
        assert "example.test" not in blob
        grounded(result)
    assert "to_name" not in chapter.facts["chapter"]
    assert "text" not in chapter.facts["chapter"]
    assert chapter.facts["chapter"]["distance_nm"] == 192
    assert "192" in chapter.spoken["en"]


@pytest.mark.parametrize("language", ["es", "de", ""])
def test_film_language_must_be_english_or_french(language):
    with pytest.raises(ValueError):
        get_film_chapter_info(snapshot_dir=FRESH, language=language)
