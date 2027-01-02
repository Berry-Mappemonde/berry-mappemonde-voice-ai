"""Vendored route, stops, and marine projects."""

from __future__ import annotations

import pytest

from voice_ai.offline_pack.facts import DEPARTURE, MARITIME_DEPARTURE
from voice_ai.tools import get_expedition_facts, get_next_stops, get_stop_details
from voice_ai.tools.catalog import (
    CREW_COUNT,
    DEPARTURE_DATE,
    ROUTE_NM,
    SIMULATED_APPROACH_NM,
    load_expedition,
)


def test_expedition_facts_quote_the_official_figures(grounded):
    result = get_expedition_facts()
    assert result.ok is True
    assert result.facts["source"] == "vendored"
    assert result.facts["route_nm"] == ROUTE_NM == 38747
    assert result.facts["crew_count"] == CREW_COUNT == 6
    assert result.facts["departure_date"] == DEPARTURE_DATE == "2027-05-15"
    assert result.facts["departure_day"] == 15
    assert result.facts["departure_month"] == 5
    assert result.facts["departure_year"] == 2027
    assert result.facts["boat"] == "Berry-Mappemonde"
    assert result.facts["vessel"] == "catamaran"
    assert result.facts["stop_count"] == 19
    assert result.facts["project_count"] == 20
    assert result.facts["distance_unit"] == "nautical_miles"
    for text in result.spoken.values():
        assert "38747" in text
        assert "2027" in text
        assert "15" in text
        assert "19" in text
        assert "20" in text
    for lang, sentence in DEPARTURE.items():
        assert sentence in result.spoken[lang]
    assert "The crew is 6." in result.spoken["en"]
    assert "L'équipage compte 6 personnes." in result.spoken["fr"]
    assert (
        "Departure is envisaged from 15 May 2027, once the boat is financed."
        in result.spoken["en"]
    )
    assert (
        "Le départ est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé."
        in result.spoken["fr"]
    )
    leftover_en = result.spoken["en"].replace(
        "Departure is envisaged from 15 May 2027, once the boat is financed.",
        "",
    )
    leftover_fr = result.spoken["fr"].replace(
        "Le départ est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé.",
        "",
    )
    assert "15 May 2027" not in leftover_en
    assert "2027-05-15" not in leftover_en
    assert "15 mai 2027" not in leftover_fr
    assert "2027-05-15" not in leftover_fr
    assert "39384" in result.spoken["en"]
    assert "nautical miles" in result.spoken["en"]
    assert "virtual simulation" in result.spoken["en"]
    assert "not the official route" in result.spoken["en"]
    assert "milles nautiques" in result.spoken["fr"]
    assert "simulation virtuelle" in result.spoken["fr"]
    grounded(result)


def test_vendored_plan_has_stops_and_marine_projects():
    plan = load_expedition()
    ids = [stop.id for stop in plan.stops]
    assert ids[0] == "la-rochelle"
    assert "ajaccio" in ids
    assert "pointe-a-pitre" in ids
    assert "papeete" in ids
    assert "noumea" in ids
    assert ids[-1] == "la-rochelle-return"
    ajaccio = plan.stop("ajaccio")
    assert ajaccio is not None
    assert ajaccio.approach_nm == 1819
    assert ajaccio.arrival_utc == "2027-06-01T22:13:28Z"
    assert ajaccio.stay_days == 3
    projects = {project.id: project for project in plan.projects}
    assert projects["cape-verde-mpa"].stop_id == "fort-de-france"
    assert projects["cape-verde-mpa"].distance_nm == 28
    assert projects["damselfish-corals"].distance_nm == 21
    assert projects["children-for-corals"].distance_nm == 26
    assert all(project.to_dict()["theme"] == "marine-conservation" for project in plan.projects)


def test_next_stops_follow_the_clock(grounded):
    before = get_next_stops(now="2027-05-01T00:00:00Z", limit=3)
    assert before.ok is True
    assert before.facts["phase"] == "before_departure"
    assert before.facts["current_stop"] is None
    assert [item["id"] for item in before.facts["next_stops"]] == [
        "ajaccio",
        "fort-de-france",
        "pointe-a-pitre",
    ]
    port = get_stop_details(stop_id="la-rochelle")
    for lang, sentence in MARITIME_DEPARTURE.items():
        assert sentence in before.spoken[lang]
        assert sentence in port.spoken[lang]
    grounded(port)
    leftover_en = before.spoken["en"].replace(MARITIME_DEPARTURE["en"], "", 1)
    leftover_fr = before.spoken["fr"].replace(MARITIME_DEPARTURE["fr"], "", 1)
    assert "15 May 2027" not in leftover_en
    assert "2027-05-15" not in leftover_en
    assert "15 mai 2027" not in leftover_fr
    assert "2027-05-15" not in leftover_fr
    assert "1819" in before.spoken["en"]
    grounded(before)

    at_departure = get_next_stops(now="2027-05-15T08:00:00Z", limit=1)
    assert at_departure.facts["phase"] == "underway"
    assert at_departure.facts["next_stops"][0]["id"] == "ajaccio"
    grounded(at_departure)

    alongside = get_next_stops(now="2027-06-01T22:13:28Z", limit=1)
    assert alongside.facts["phase"] == "alongside"
    assert alongside.facts["current_stop"]["id"] == "ajaccio"
    assert alongside.facts["next_stops"][0]["id"] == "fort-de-france"
    assert "5153" in alongside.spoken["en"]
    grounded(alongside)

    done = get_next_stops(now="2028-06-01T00:00:00Z")
    assert done.facts["phase"] == "complete"
    assert done.facts["next_stops"] == []
    assert done.facts["current_stop"]["id"] == "la-rochelle-return"
    assert "La Rochelle" in done.spoken["en"]
    assert "no further stop" in done.spoken["en"]
    grounded(done)

    for result in (before, at_departure, alongside, done):
        en, fr = result.spoken["en"], result.spoken["fr"]
        assert "simulation, not a live position" in en
        assert "simulation, pas d’une position réelle" in fr
        assert "08:00" not in en + fr
        assert "The boat is between stops" not in en and "The current stop is" not in en
        assert "Le bateau est entre" not in fr and "L'escale en cours" not in fr
        if result is not before:
            assert "financed" not in en and "financé" not in fr
            assert "has left" not in en and "est parti" not in fr


def test_after_stop_id_skips_earlier_calls(grounded):
    result = get_next_stops(
        now="2027-05-01T00:00:00Z",
        after_stop_id="ajaccio",
        limit=1,
    )
    assert result.ok is True
    assert result.facts["next_stops"][0]["id"] == "fort-de-france"
    assert "After Ajaccio (Corsica)" in result.spoken["en"]
    grounded(result)

    missing = get_next_stops(now="2027-05-01T00:00:00Z", after_stop_id="no-such-stop")
    assert missing.ok is False
    assert missing.facts["found"] is False
    grounded(missing)


def test_same_clock_is_deterministic():
    kwargs = {"now": "2027-08-20T00:00:00Z", "limit": 2}
    assert get_next_stops(**kwargs).to_dict() == get_next_stops(**kwargs).to_dict()


def test_stop_details_include_projects_and_flight_calls_have_no_distance(grounded):
    guadeloupe = get_stop_details(stop_id="pointe-a-pitre")
    assert guadeloupe.ok is True
    assert guadeloupe.facts["found"] is True
    assert guadeloupe.facts["project_count"] == 3
    assert guadeloupe.facts["closest_project"]["id"] == "damselfish-corals"
    assert guadeloupe.facts["closest_project"]["distance_nm"] == 21
    assert "192" in guadeloupe.spoken["en"]
    assert "21" in guadeloupe.spoken["fr"]
    grounded(guadeloupe)

    halifax = get_stop_details(stop_id="halifax")
    assert halifax.facts["stop"]["transport"] == "flight"
    assert halifax.facts["stop"]["approach_nm"] is None
    assert "flight" in halifax.spoken["en"]
    assert "avion" in halifax.spoken["fr"]
    assert "nautical" not in halifax.spoken["en"]
    grounded(halifax)

    cape_verde = get_stop_details(stop_id="fort-de-france")
    names = [item["name_en"] for item in cape_verde.facts["projects"]]
    assert "Cape Verde Marine Protected Areas Network" in names
    grounded(cape_verde)

    missing = get_stop_details(stop_id="not-a-call")
    assert missing.ok is False
    assert missing.facts["found"] is False
    grounded(missing)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"limit": 0}, "at least 1"),
        ({"limit": True}, "integer"),
        ({"now": ""}, "empty"),
        ({"now": "yesterday"}, "ISO-8601"),
        ({"after_stop_id": ""}, "empty"),
    ],
)
def test_next_stops_rejects_bad_arguments(kwargs, message):
    with pytest.raises((TypeError, ValueError), match=message):
        get_next_stops(**kwargs)


def test_official_route_and_simulated_approaches_stay_distinct():
    plan = load_expedition()
    total = sum(stop.approach_nm or 0 for stop in plan.stops)
    assert plan.route_nm == ROUTE_NM == 38747
    assert plan.crew_count == CREW_COUNT == 6
    assert plan.departure_date == DEPARTURE_DATE == "2027-05-15"
    assert total == plan.simulated_approach_nm == SIMULATED_APPROACH_NM == 39384
    assert total - plan.route_nm == 637
    assert plan.headline()["route_role"] == "official_naviguide_route"
    assert plan.headline()["approach_role"] == "2026_virtual_simulation_legs"
    spoken = get_expedition_facts().spoken["en"]
    assert "38747 nautical miles" in spoken
    assert "39384 nautical miles" in spoken
    assert "miles" not in spoken.replace("nautical miles", "")


def test_stop_details_rejects_a_blank_id():
    with pytest.raises(ValueError):
        get_stop_details(stop_id="  ")
    with pytest.raises(TypeError):
        get_stop_details(stop_id=None)  # type: ignore[arg-type]
