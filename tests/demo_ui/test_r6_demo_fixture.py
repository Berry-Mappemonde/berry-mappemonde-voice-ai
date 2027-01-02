"""The packaged /demo film is the 2027 route, with a separate 2026 simulation."""

from __future__ import annotations

import itertools
import json
import re

import pytest
from starlette.testclient import TestClient

from voice_ai.demo_ui.app import create_demo_app, packaged_snapshot_dir
from voice_ai.narration.anchors import condense_chapters, ms, sentence_starts, sentences
from voice_ai.narrative.calendar import OFFICIAL_LEG_COUNT, official_legs
from voice_ai.persona.film import FilmNarration
from voice_ai.persona.framing import frame_spoken_film

PACKAGED = packaged_snapshot_dir()
_FORBIDDEN = ("naviguide.fr", "escales.naviguide.fr", "blueintelligence.online")
_LEG_IDS = tuple(f"leg-{index}" for index in range(20))


@pytest.fixture
def demo_app(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("VOICE_AI_CALLER_SALT", raising=False)
    return create_demo_app()


def _document(name: str) -> dict:
    return json.loads((PACKAGED / name).read_text(encoding="utf-8"))


def _chapters(name: str) -> list[dict]:
    payload = _document(name)["payload"]
    chapters = payload["chapters"]
    assert isinstance(chapters, list)
    return chapters


def test_packaged_files_state_the_official_2027_route() -> None:
    for name in ("film_chapters.en.json", "film_chapters.fr.json"):
        text = (PACKAGED / name).read_text(encoding="utf-8")
        lowered = text.lower()
        for host in _FORBIDDEN:
            assert host not in lowered
        assert "http://" not in lowered
        assert "https://" not in lowered
        document = json.loads(text)
        payload = document["payload"]
        assert document["stale"] is False
        assert payload["departure_date"] == "2027-05-15"
        assert payload["route_nm"] == 38747
        assert payload["official_legs"] == 20
        assert payload["crew_count"] == 6
        assert payload["simulation_year"] == 2026
        assert payload["simulated_approach_nm"] == 39384
        assert payload["simulated_approach_is_official_route"] is False
        assert "15 May 2026" not in text
        assert "15 mai 2026" not in text
        assert "2026-05-15" not in text
        assert len(payload["chapters"]) == 20
        assert [chapter["id"] for chapter in payload["chapters"]] == list(_LEG_IDS)


def test_spoken_lines_keep_the_simulation_apart_from_the_route() -> None:
    english = " ".join(chapter["text"] for chapter in _chapters("film_chapters.en.json"))
    french = " ".join(chapter["text"] for chapter in _chapters("film_chapters.fr.json"))
    assert "Departure is envisaged from 15 May 2027, once the boat is financed." in english
    leftover_en = english.replace(
        "Departure is envisaged from 15 May 2027, once the boat is financed.",
        "",
    )
    assert "15 May 2027" not in leftover_en
    assert "2027-05-15" not in leftover_en
    assert "38,747 nautical miles" in english
    assert "20 official legs" in english
    assert "crew of 6" in english
    assert "2026 virtual simulation" in english
    assert "39,384 nautical miles" in english
    assert "not the official route" in english
    assert (
        "Le départ est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé."
        in french
    )
    leftover_fr = french.replace(
        "Le départ est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé.",
        "",
    )
    assert "15 mai 2027" not in leftover_fr
    assert "2027-05-15" not in leftover_fr
    assert "38 747 milles nautiques" in french
    assert "20 étapes officielles" in french
    assert "équipage de 6" in french
    assert "simulation virtuelle de 2026" in french
    assert "39 384 milles nautiques" in french
    assert "n'est pas la route officielle" in french
    assert "route officielle fait 39384" not in french
    assert "official route is 39384" not in english
    assert "official route is 39,384" not in english


def test_film_tells_the_official_legs_of_the_calendar() -> None:
    legs = official_legs()
    for language in ("en", "fr"):
        payload = _document(f"film_chapters.{language}.json")["payload"]
        assert payload["official_legs"] == len(legs) == OFFICIAL_LEG_COUNT == 20
        assert [
            (row["fromName"], row["toName"], row["transport"], row["tA"], row.get("tB"))
            for row in payload["chapters"]
        ] == [
            (
                leg[f"from_{language}"],
                leg[f"to_{language}"],
                leg["transport"],
                leg["depart_official"],
                leg["arrive_official"],
            )
            for leg in legs
        ]


def test_first_and_last_legs_go_by_road_without_an_invented_figure() -> None:
    claims = {
        "en": ("first official leg", "last official leg"),
        "fr": ("première étape officielle", "dernière étape officielle"),
    }
    for language, (first, last) in claims.items():
        chapters = _chapters(f"film_chapters.{language}.json")
        assert [row["id"] for row in chapters if first in row["text"]] == ["leg-0"]
        assert [row["id"] for row in chapters if last in row["text"]] == ["leg-19"]
        roads = [row for row in chapters if row["transport"] == "road"]
        assert [row["id"] for row in roads] == ["leg-0", "leg-19"]
        for row in roads:
            # No source gives the arrival time or the road distance, so the film states neither.
            assert "tB" not in row
            assert [anchor["kind"] for anchor in row["anchors"]] == ["depart"]
            assert not any(character.isdigit() for character in sentences(row["text"])[-1])


def test_each_stop_has_one_sourced_position() -> None:
    positions: dict[str, list[tuple[float, float, str]]] = {}
    for language in ("en", "fr"):
        chapters = _chapters(f"film_chapters.{language}.json")
        stops: dict[str, tuple[float, float, str]] = {}
        for row in chapters:
            position = (row["latitude"], row["longitude"], row["coordinatesSource"])
            assert re.fullmatch(r"GeoNames \d+|Wikidata Q\d+", position[2])
            assert stops.setdefault(row["fromName"], position) == position
        assert {row["toName"] for row in chapters} == set(stops)
        end = chapters[-1]
        assert end["toName"] == "Saint-Maur"
        assert (
            end["toLatitude"],
            end["toLongitude"],
            end["toCoordinatesSource"],
        ) == stops["Saint-Maur"]
        positions[language] = list(stops.values())
    assert positions["en"] == positions["fr"]


def test_every_position_is_written_with_three_decimals() -> None:
    for language in ("en", "fr"):
        text = (PACKAGED / f"film_chapters.{language}.json").read_text(encoding="utf-8")
        # Read as text: a parsed number loses a final zero, as in -22.350.
        written = re.findall(r'"(?:latitude|longitude|toLatitude|toLongitude)": ([^,\n]+)', text)
        assert len(written) == 2 * (OFFICIAL_LEG_COUNT + 1)
        assert [value for value in written if not re.fullmatch(r"-?\d+\.\d{3}", value)] == []


def test_two_minute_window_still_ends_in_saint_maur() -> None:
    for language in ("en", "fr"):
        chapters = _chapters(f"film_chapters.{language}.json")
        shortened = condense_chapters(chapters, "2")
        assert [row["text"] for row in shortened] == [row["text"] for row in chapters]


def test_chapter_anchors_are_monotonic_and_match_spoken_sentences() -> None:
    previous = None
    for name, language in (("film_chapters.en.json", "en"), ("film_chapters.fr.json", "fr")):
        document = _document(name)
        film = FilmNarration.from_payload(document["payload"], language=language)
        spoken: dict[str, list[str]] = {}
        for line in film:
            spoken.setdefault(line.chapter_id, []).append(line.text)
        assert film.chapter_ids == _LEG_IDS
        for chapter in document["payload"]["chapters"]:
            text = chapter["text"]
            parts = sentences(text)
            assert chapter["sentenceCharIdx"] == sentence_starts(text, parts)
            assert len(spoken[chapter["id"]]) == len(parts)
            for part in parts:
                assert len(part) <= 160
                assert frame_spoken_film(part, language) == part
            indexes = [int(anchor["charIdx"]) for anchor in chapter["anchors"]]
            instants = [ms(anchor["t"]) for anchor in chapter["anchors"]]
            assert all(instant is not None for instant in instants)
            assert all(left < right for left, right in itertools.pairwise(indexes))
            assert instants == sorted(instants)
            assert ms(chapter["tA"]) == instants[0]
            if "tB" in chapter:
                assert ms(chapter["tB"]) == instants[-1]
            if previous is not None:
                assert instants[0] >= previous
            previous = instants[-1]
        previous = None


def test_events_open_on_the_official_departure(demo_app) -> None:
    with TestClient(demo_app) as client:
        response = client.post("/demo/run/captain-speaking")
        events = client.get("/events", params={"once": "true"})
    assert response.status_code == 200
    body = response.json()
    started = next(event for event in body["events"] if event["type"] == "chapter_started")
    assert started["chapter_id"] == "leg-0"
    assert started["sentence_index"] == 0
    assert started["charIdx"] == 0
    assert started["t"] == "2027-05-15T08:00:00Z"
    clocks = [ms(event["t"]) for event in body["events"] if event.get("t")]
    assert clocks
    assert clocks == sorted(clocks)
    assert "event: chapter_started" in events.text
    assert "2027-05-15T08:00:00Z" in events.text
    assert '"charIdx":0' in events.text.replace(" ", "")
    for host in _FORBIDDEN:
        assert host not in events.text
        assert host not in response.text
