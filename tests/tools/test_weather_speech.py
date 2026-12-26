"""The weather answer sounds like a person and still says only what the files hold."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from voice_ai.demo_ui import packaged_snapshot_dir
from voice_ai.orchestrator.speech import clean_speech
from voice_ai.tools import captain_registry, get_boat_position_and_weather
from voice_ai.tools.catalog import load_expedition
from voice_ai.tools.grounding import GroundingError, make_result
from voice_ai.tools.weather import MAX_REPORT_AGE
from voice_ai.worker.snapshot import GRIB_SUMMARY_NAME, SEA_STATE_NAME

LA_ROCHELLE = (46.15, -1.15)
# Cannes: on the coast, and more than a hundred miles from any stop on the route.
OFF_ROUTE = (43.5528, 7.0174)
FETCHED_AT = "2026-12-26T06:00:00Z"
NOW = "2026-12-26T07:00:00Z"
_ABSENT = object()


def _write(
    directory: Path,
    name: str,
    payload: object,
    *,
    stale: bool = False,
    fetched_at: object = FETCHED_AT,
) -> None:
    document = {"source": "fixture", "stale": stale, "payload": payload}
    if fetched_at is not _ABSENT:
        document["fetched_at"] = fetched_at
    (directory / name).write_text(json.dumps(document), encoding="utf-8")


def _weather(
    directory: Path,
    *,
    position: tuple[float, float] | None = LA_ROCHELLE,
    wave: object = 0.98,
    wind: object = 12.4,
    pressure: object = 1030.5,
    sea_stale: bool = False,
    wind_stale: bool = False,
    sea_fetched_at: object = FETCHED_AT,
    wind_fetched_at: object = FETCHED_AT,
    now: str | None = NOW,
    **arguments: object,
):
    place = {}
    if position is not None:
        place = {"position": {"latitude": position[0], "longitude": position[1]}}
    if wave is not _ABSENT:
        payload = {**place, "wave": {"height_m": wave, "period_s": 7.35, "direction_deg": 280}}
        _write(
            directory, SEA_STATE_NAME, payload, stale=sea_stale, fetched_at=sea_fetched_at
        )
    if wind is not _ABSENT:
        payload = {
            **place,
            "wind": {"speed_kn": wind, "direction_deg": 41, "gusts_kn": 18.7},
            "pressure_hpa": pressure,
        }
        _write(
            directory, GRIB_SUMMARY_NAME, payload, stale=wind_stale, fetched_at=wind_fetched_at
        )
    return get_boat_position_and_weather(snapshot_dir=directory, now=now, **arguments)


def test_the_live_call_question_gets_a_short_human_answer(tmp_path: Path, grounded) -> None:
    result = _weather(tmp_path)
    assert result.spoken["en"] == (
        "The boat is near La Rochelle. "
        "The waves are about 1 metre high, and the wind is about 12 knots."
    )
    assert result.spoken["fr"] == (
        "Le bateau est près de La Rochelle. "
        "Les vagues font environ 1 mètre, et le vent souffle à environ 12 nœuds."
    )
    grounded(result)


def test_the_exact_readings_stay_in_the_facts(tmp_path: Path) -> None:
    facts = _weather(tmp_path).facts
    assert facts["position"] == {"latitude": 46.15, "longitude": -1.15}
    assert facts["wave"]["height_m"] == 0.98
    assert facts["wind"]["speed_kn"] == 12.4
    assert facts["pressure_hpa"] == 1030.5
    assert facts["near_stop"]["id"] == "la-rochelle"


def test_away_from_every_stop_it_gives_rounded_coordinates(tmp_path: Path, grounded) -> None:
    result = _weather(tmp_path, position=OFF_ROUTE)
    assert result.facts["near_stop"] is None
    assert result.spoken["en"].startswith(
        "The boat is at about 43.6 degrees north, 7 degrees east. The waves"
    )
    assert result.spoken["fr"].startswith(
        "Le bateau est à environ 43,6 degrés de latitude nord et 7 degrés de longitude est. Les vagues"
    )
    grounded(result)


def test_southern_and_western_coordinates_are_named_without_a_minus_sign(
    tmp_path: Path, grounded
) -> None:
    result = _weather(tmp_path, position=(-30.04, -120.26))
    assert "30 degrees south, 120.3 degrees west" in result.spoken["en"]
    assert "30 degrés de latitude sud et 120,3 degrés de longitude ouest" in result.spoken["fr"]
    grounded(result)


def test_one_degree_is_singular(tmp_path: Path, grounded) -> None:
    result = _weather(tmp_path, position=(1.02, -1.3))
    assert "about 1 degree north, 1.3 degrees west." in result.spoken["en"]
    assert "environ 1 degré de latitude nord et 1,3 degré de longitude ouest." in result.spoken["fr"]
    grounded(result)


@pytest.mark.parametrize(
    ("sea_stale", "wind_stale", "place", "elsewhere"),
    [
        (True, False, "Ajaccio", ("My sea report", "Mon relevé de mer")),
        (False, True, "La Rochelle", ("My wind report", "Mon relevé de vent")),
        (True, True, "La Rochelle", ("My wind report", "Mon relevé de vent")),
        (False, False, "La Rochelle", ("My wind report", "Mon relevé de vent")),
    ],
)
def test_the_boat_is_where_the_fresh_report_puts_it(
    tmp_path: Path, grounded, sea_stale: bool, wind_stale: bool, place: str, elsewhere
) -> None:
    """The worker keeps the old sea report when only the marine fetch fails."""

    stop = load_expedition().stop("ajaccio")
    _weather(tmp_path, position=(stop.latitude, stop.longitude), wave=_ABSENT, wind_stale=wind_stale)
    result = _weather(tmp_path, wind=_ABSENT, sea_stale=sea_stale)
    assert f"The boat is near {place}." in result.spoken["en"]
    assert f"{elsewhere[0]} was taken at a different position." in result.spoken["en"]
    assert f"{elsewhere[1]} a été pris à une autre position." in result.spoken["fr"]
    grounded(result)


def test_between_two_old_reports_the_later_reading_places_the_boat(tmp_path: Path) -> None:
    stop = load_expedition().stop("ajaccio")
    _weather(tmp_path, sea_stale=True)
    _weather(tmp_path, position=(stop.latitude, stop.longitude), wave=_ABSENT, wind_stale=True)
    for name, time in (
        (SEA_STATE_NAME, "2027-05-20T06:00:00Z"),
        (GRIB_SUMMARY_NAME, "2027-06-02T06:00:00Z"),
    ):
        document = json.loads((tmp_path / name).read_text(encoding="utf-8"))
        document["payload"]["time"] = time
        (tmp_path / name).write_text(json.dumps(document), encoding="utf-8")
    result = get_boat_position_and_weather(snapshot_dir=tmp_path, now=NOW)
    assert "The boat is near Ajaccio." in result.spoken["en"]
    assert "My sea report was taken at a different position." in result.spoken["en"]


def test_with_no_readable_report_the_position_is_said_to_be_unknown(tmp_path: Path, grounded) -> None:
    result = get_boat_position_and_weather(snapshot_dir=tmp_path)
    assert result.spoken["en"] == (
        "I have no weather report right now. I don't have the boat's position."
    )
    assert result.spoken["fr"] == (
        "Je n'ai pas de relevé météo pour le moment. Je n'ai pas la position du bateau."
    )
    grounded(result)


@pytest.mark.parametrize(
    ("miles_north", "named"),
    [(9.5, True), (10.5, False)],
)
def test_a_stop_is_named_only_within_ten_nautical_miles(
    tmp_path: Path, miles_north: float, named: bool
) -> None:
    stop = load_expedition().stop("la-rochelle")
    result = _weather(tmp_path, position=(stop.latitude + miles_north / 60, stop.longitude))
    assert ("La Rochelle" in result.spoken["en"]) is named
    assert ("degrees north" in result.spoken["en"]) is not named


def test_stops_across_the_date_line_are_still_found(tmp_path: Path) -> None:
    stop = load_expedition().stop("mata-utu")
    result = _weather(tmp_path, position=(stop.latitude, stop.longitude + 360))
    assert "near Mata-Utu." in result.spoken["en"]


def test_french_contracts_before_a_vowel(tmp_path: Path) -> None:
    stop = load_expedition().stop("ajaccio")
    result = _weather(tmp_path, position=(stop.latitude, stop.longitude))
    assert result.spoken["en"].startswith("The boat is near Ajaccio.")
    assert result.spoken["fr"].startswith("Le bateau est près d'Ajaccio.")


def test_every_stop_position_is_the_sourced_one_from_the_film() -> None:
    """The tool names a place only from positions the project already documents."""

    film = json.loads(
        (packaged_snapshot_dir() / "film_chapters.en.json").read_text(encoding="utf-8")
    )
    sourced = {
        row["fromName"]: (row["latitude"], row["longitude"])
        for row in film["payload"]["chapters"]
    }
    for stop in load_expedition().stops:
        assert (stop.latitude, stop.longitude) == sourced[stop.name_en], stop.id
        # Adding figures here would let other tools say them past the number guard.
        assert not {"latitude", "longitude"} & set(stop.to_dict())


@pytest.mark.parametrize(
    ("wave", "wind", "english", "french"),
    [
        (
            1.8,
            1.2,
            "The waves are about 1.8 metres high, and the wind is about 1 knot.",
            "Les vagues font environ 1,8 mètre, et le vent souffle à environ 1 nœud.",
        ),
        (
            2.04,
            21,
            "The waves are about 2 metres high, and the wind is about 21 knots.",
            "Les vagues font environ 2 mètres, et le vent souffle à environ 21 nœuds.",
        ),
        (
            0.04,
            0.3,
            "There are almost no waves, and there is almost no wind.",
            "Il n'y a presque pas de vagues, et il n'y a presque pas de vent.",
        ),
        (
            None,
            12,
            "The wind is about 12 knots. I don't have the wave height.",
            "Le vent souffle à environ 12 nœuds. Je n'ai pas la hauteur des vagues.",
        ),
        (
            0.98,
            None,
            "The waves are about 1 metre high. I don't have the wind speed.",
            "Les vagues font environ 1 mètre. Je n'ai pas la vitesse du vent.",
        ),
    ],
)
def test_waves_and_wind_are_rounded_or_said_to_be_missing(
    tmp_path: Path, grounded, wave, wind, english: str, french: str
) -> None:
    result = _weather(tmp_path, wave=wave, wind=wind)
    assert result.spoken["en"] == f"The boat is near La Rochelle. {english}"
    assert result.spoken["fr"] == f"Le bateau est près de La Rochelle. {french}"
    grounded(result)


def test_fresh_reports_say_nothing_about_freshness(tmp_path: Path) -> None:
    spoken = _weather(tmp_path).spoken
    for word in ("fresh", "report", "snapshot", "old"):
        assert word not in spoken["en"].split()
    for word in ("relevé", "jour", "ancien"):
        assert word not in spoken["fr"].split()


@pytest.mark.parametrize(
    ("sea_stale", "wind_stale", "english", "french"),
    [
        (True, True, "My weather report is old", "Mon relevé météo est ancien"),
        (True, False, "My sea report is old", "Mon relevé de mer est ancien"),
        (False, True, "My wind report is old", "Mon relevé de vent est ancien"),
    ],
)
def test_an_old_report_is_announced_before_its_figures(
    tmp_path: Path, grounded, sea_stale: bool, wind_stale: bool, english: str, french: str
) -> None:
    result = _weather(tmp_path, sea_stale=sea_stale, wind_stale=wind_stale)
    assert result.spoken["en"].startswith(f"{english}, so things may have changed. The boat")
    assert result.spoken["fr"].startswith(f"{french}, la situation a pu changer. Le bateau")
    assert result.spoken["en"].count("report") == 1
    grounded(result)


@pytest.mark.parametrize(
    ("now", "old"),
    [
        ("2026-12-26T06:00:00Z", False),
        ("2026-12-26T12:00:00Z", False),  # The next update is starting.
        ("2026-12-26T12:15:00Z", False),  # The last moment it may still be running.
        ("2026-12-26T12:15:01Z", True),
        ("2026-12-28T06:00:00Z", True),
    ],
)
def test_a_report_is_old_once_the_next_update_is_overdue(
    tmp_path: Path, grounded, now: str, old: bool
) -> None:
    """The updater may have stopped: nothing then marks its last report as old."""

    result = _weather(tmp_path, now=now)
    english, french = result.spoken["en"], result.spoken["fr"]
    assert english.startswith("My weather report is old, so things may have changed. ") is old
    assert french.startswith("Mon relevé météo est ancien, la situation a pu changer. ") is old
    assert "The boat is near La Rochelle. The waves are about 1 metre high" in english
    assert result.facts["stale"] is old
    assert result.facts["sea_state"]["stale"] is old
    assert result.facts["grib"]["stale"] is old
    grounded(result)


def test_the_limit_follows_the_updater_schedule() -> None:
    script = (Path(__file__).resolve().parents[2] / "scripts" / "start.sh").read_text("utf-8")
    step = timedelta(seconds=int(re.search(r"step=(\d+)", script).group(1)))
    assert step < MAX_REPORT_AGE < step * 2


@pytest.mark.parametrize(
    "fetched_at",
    [
        _ABSENT,
        None,
        "",
        "yesterday",
        1_798_264_800,
        "2026-12-26T06:00:00",  # No time zone.
        "2026-13-45T99:99:99Z",
        "2026-12-26T09:00:00Z",  # Two hours in the future.
    ],
)
def test_a_missing_or_invalid_timestamp_is_not_fresh(
    tmp_path: Path, grounded, fetched_at: object
) -> None:
    result = _weather(tmp_path, sea_fetched_at=fetched_at, wind_fetched_at=fetched_at)
    assert result.spoken["en"].startswith("My weather report is old, so things may have changed.")
    assert result.spoken["fr"].startswith("Mon relevé météo est ancien, la situation a pu changer.")
    assert result.facts["stale"] is True
    grounded(result)


def test_only_the_overdue_report_is_called_old_and_the_other_places_the_boat(
    tmp_path: Path, grounded
) -> None:
    stop = load_expedition().stop("ajaccio")
    _weather(tmp_path, position=(stop.latitude, stop.longitude), wave=_ABSENT)
    result = _weather(tmp_path, wind=_ABSENT, sea_fetched_at="2026-12-25T18:00:00Z")
    assert result.spoken["en"].startswith(
        "My sea report is old, so things may have changed. The boat is near Ajaccio."
    )
    grounded(result)


def test_a_few_seconds_of_clock_difference_do_not_make_a_report_old(tmp_path: Path) -> None:
    result = _weather(tmp_path, now="2026-12-26T05:59:30Z")
    assert result.spoken["en"].startswith("The boat is near La Rochelle.")


def test_without_a_given_time_the_real_clock_decides(tmp_path: Path) -> None:
    old = _weather(tmp_path, now=None, sea_fetched_at="2020-01-01T00:00:00Z",
                   wind_fetched_at="2020-01-01T00:00:00Z")
    assert old.spoken["en"].startswith("My weather report is old")
    just_now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    fresh = _weather(tmp_path, now=None, sea_fetched_at=just_now, wind_fetched_at=just_now)
    assert fresh.spoken["en"].startswith("The boat is near")


def test_a_missing_or_unreadable_report_is_announced(tmp_path: Path, grounded) -> None:
    missing = _weather(tmp_path, wind=_ABSENT)
    assert missing.spoken["en"] == (
        "I have no wind report right now. The boat is near La Rochelle. "
        "The waves are about 1 metre high."
    )
    assert missing.spoken["fr"] == (
        "Je n'ai pas de relevé de vent pour le moment. Le bateau est près de La Rochelle. "
        "Les vagues font environ 1 mètre."
    )
    grounded(missing)
    (tmp_path / GRIB_SUMMARY_NAME).write_text("{", encoding="utf-8")
    unreadable = get_boat_position_and_weather(snapshot_dir=tmp_path, now=NOW)
    assert unreadable.spoken["en"].startswith("I can't read my wind report. The boat")
    assert unreadable.spoken["fr"].startswith("Je n'arrive pas à lire mon relevé de vent. Le")
    grounded(unreadable)


def test_pressure_is_spoken_only_when_asked_for(tmp_path: Path, grounded) -> None:
    quiet = _weather(tmp_path)
    assert "ressure" not in quiet.spoken["en"] + quiet.spoken["fr"]
    asked = _weather(tmp_path, include_pressure=True)
    assert asked.spoken["en"] == (
        f"{quiet.spoken['en']} The air pressure is about 1030 hectopascals."
    )
    assert asked.spoken["fr"] == (
        f"{quiet.spoken['fr']} La pression atmosphérique est d'environ 1030 hectopascals."
    )
    grounded(asked)
    unknown = _weather(tmp_path, pressure=None, include_pressure=True)
    assert unknown.spoken["en"].endswith("I don't have the air pressure.")
    assert unknown.spoken["fr"].endswith("Je n'ai pas la pression atmosphérique.")
    grounded(unknown)


def test_the_registry_accepts_only_a_boolean_for_pressure(tmp_path: Path) -> None:
    _weather(tmp_path)
    registry = captain_registry()
    name = "get_boat_position_and_weather"
    assert registry.get(name).schema()["parameters"]["properties"]["include_pressure"][
        "type"
    ] == "boolean"
    spoken = registry.invoke(name, snapshot_dir=str(tmp_path), include_pressure=True).spoken
    assert "hectopascals" in spoken["en"]
    with pytest.raises(TypeError):
        registry.invoke(name, snapshot_dir=str(tmp_path), include_pressure=1)


def test_only_the_rounded_forms_of_real_readings_join_the_facts(tmp_path: Path) -> None:
    facts = _weather(tmp_path, position=OFF_ROUTE, include_pressure=True).facts
    assert facts["rounded"] == {
        "latitude": 43.6,
        "longitude": 7,
        "wave_height_m": 1,
        "wind_speed_kn": 12,
        "pressure_hpa": 1030,
    }
    unasked = _weather(tmp_path).facts["rounded"]
    assert unasked == {"wave_height_m": 1, "wind_speed_kn": 12}
    for invented in ("The wind is about 13 knots.", "The waves are about 1.1 metres high."):
        with pytest.raises(GroundingError):
            make_result("get_boat_position_and_weather", ok=True, facts=facts, en=[invented],
                        fr=["Le vent souffle."])


def test_the_voice_reads_the_answer_as_words(tmp_path: Path) -> None:
    spoken = _weather(tmp_path, position=OFF_ROUTE, wave=1.8).spoken
    assert clean_speech(spoken["en"], "en") == (
        "The boat is at about forty-three point six degrees north, seven degrees east. "
        "The waves are about one point eight metres high, and the wind is about twelve knots."
    )
    assert clean_speech(spoken["fr"], "fr") == (
        "Le bateau est à environ quarante-trois virgule six degrés de latitude nord "
        "et sept degrés de longitude est. "
        "Les vagues font environ un virgule huit mètre, "
        "et le vent souffle à environ douze nœuds."
    )
