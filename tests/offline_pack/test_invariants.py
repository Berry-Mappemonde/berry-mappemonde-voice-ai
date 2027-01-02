"""P0-3 figures, vendored stopovers, and the simulation frame."""

from __future__ import annotations

import re

from voice_ai.offline_pack import (
    OFFICIAL_CREW_COUNT,
    OFFICIAL_DEPARTURE_DATE,
    OFFICIAL_ROUTE_NM,
    SIMULATED_APPROACH_NM,
    SIMULATION_YEAR,
    official_facts,
    speech_base_facts,
)
from voice_ai.offline_pack.facts import MARITIME_DEPARTURE
from voice_ai.tools.catalog import (
    CREW_COUNT,
    DEPARTURE_DATE,
    ROUTE_NM,
    load_expedition,
)
from voice_ai.tools.catalog import (
    SIMULATED_APPROACH_NM as VENDORED_SUM,
)
from voice_ai.tools.catalog import (
    SIMULATION_YEAR as VENDORED_YEAR,
)

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_MONEY_BANS = (
    "enter your card",
    "your card number",
    "please donate",
    "send a donation",
    "entrez votre carte",
    "faites un don",
    "envoyez un paiement",
)


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE.split(text.strip()) if part.strip()]


def test_official_record_matches_the_vendored_plan():
    plan = load_expedition()
    record = official_facts()
    assert plan.departure_date == DEPARTURE_DATE == OFFICIAL_DEPARTURE_DATE == "2027-05-15"
    assert plan.route_nm == ROUTE_NM == OFFICIAL_ROUTE_NM == 38747
    assert plan.crew_count == CREW_COUNT == OFFICIAL_CREW_COUNT == 6
    assert plan.simulated_approach_nm == VENDORED_SUM == SIMULATED_APPROACH_NM == 39384
    assert VENDORED_YEAR == SIMULATION_YEAR == 2026
    assert record["departure_date"] == "2027-05-15"
    assert record["route_nm"] == 38747
    assert record["crew_count"] == 6
    assert record["simulated_approach_nm"] == 39384
    assert record["simulation_year"] == 2026
    assert record["route_nm"] != record["simulated_approach_nm"]
    assert record["payment_by_phone"] is False
    base = speech_base_facts()
    assert base["route_nm"] == 38747
    assert base["crew_count"] == 6
    assert base["departure_date"] == "2027-05-15"
    assert "simulated_approach_nm" not in base
    assert "2026" not in str(base)
    assert "39384" not in str(base)


def test_stop_cards_match_the_vendored_calls(knowledge):
    plan = load_expedition()
    cards = {
        item.facts["stop_id"]: item
        for item in knowledge.passages
        if item.topic == "stopover" and "stop_id" in item.facts
    }
    assert set(cards) == {stop.id for stop in plan.stops}
    assert len(cards) == 19
    approaches: list[int] = []
    for stop in plan.stops:
        card = cards[stop.id]
        assert stop.name_en in card.text_en
        assert stop.name_fr in card.text_fr
        assert card.facts["transport"] == stop.transport
        assert card.facts["role"] == stop.role
        if stop.berth_en:
            assert stop.berth_en in card.text_en
        if stop.berth_fr:
            assert stop.berth_fr in card.text_fr
        if stop.approach_nm is None:
            assert "approach_nm" not in card.facts
            continue
        assert card.facts["approach_nm"] == stop.approach_nm
        approaches.append(stop.approach_nm)
        assert "2026 virtual simulation" in card.text_en
        assert "simulation virtuelle de 2026" in card.text_fr
        assert "not the official route" in card.text_en
        assert "pas la route officielle" in card.text_fr
    assert sum(approaches) == 39384
    assert sum(approaches) != 38747


def test_stop_cards_give_no_arrival_date(knowledge):
    """The plan's dates assume a confirmed departure, so no card repeats them."""

    plan = load_expedition()
    assert sum(stop.arrival_utc is not None for stop in plan.stops) == 18
    for stop in plan.stops:
        card = knowledge.passage(f"stop-{stop.id}")
        assert not any(key.startswith("arrival") for key in card.facts)
        for language, text in (("en", card.text_en), ("fr", card.text_fr)):
            rest = text.replace(MARITIME_DEPARTURE[language], "")
            assert "2027" not in rest and "2028" not in rest


def test_conservation_cards_match_the_vendored_projects(knowledge):
    plan = load_expedition()
    seen: set[str] = set()
    for project in plan.projects:
        card = knowledge.passage(f"conservation-{project.stop_id}")
        seen.add(card.id)
        assert project.name_en in card.text_en
        assert project.name_fr in card.text_fr
        assert str(project.distance_nm) in card.text_en
        assert str(project.distance_nm) in card.text_fr
        assert project.distance_nm in card.facts["distances_nm"]
        assert "not the official route" in card.text_en
        assert "ne sont pas la route officielle" in card.text_fr
        assert "2026" not in card.text_en
        assert "39384" not in card.text_en
    assert seen


def test_every_spoken_sentence_frames_p0_3_numbers(knowledge):
    route_ids: set[str] = set()
    for passage in knowledge.passages:
        for text in (passage.text_en, passage.text_fr):
            for sentence in _sentences(text):
                folded = sentence.casefold()
                if "2026" in sentence:
                    assert "virtual simulation" in folded or "simulation virtuelle" in folded
                if "39384" in sentence:
                    assert (
                        "not the official route" in folded
                        or "n'est pas la route officielle" in folded
                    )
                    route_ids.add(passage.id)
                if "38747" in sentence:
                    assert "official route" in folded or "route officielle" in folded
                    route_ids.add(passage.id)
    assert route_ids == {"official-route"}


def test_departure_crew_and_film_use_the_official_wording(knowledge):
    departure = knowledge.passage("official-departure")
    assert departure.title_en == "Planned departure"
    assert departure.title_fr == "Départ envisagé"
    assert departure.text_en == "Departure is envisaged from 15 May 2027, once the boat is financed."
    assert departure.text_fr == (
        "Le départ est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé."
    )
    port = knowledge.passage("stop-la-rochelle")
    assert port.text_en == departure.text_en.replace("Departure", "Departure from La Rochelle")
    assert port.text_fr == departure.text_fr.replace("départ", "départ de La Rochelle")
    assert "2026" not in departure.text_en
    assert "39384" not in departure.text_en
    crew = knowledge.passage("official-crew")
    assert "crew is 6" in crew.text_en
    assert "compte 6 personnes" in crew.text_fr
    assert crew.facts["crew_count"] == 6
    film = knowledge.passage("film-simulation")
    assert "2026 virtual simulation" in film.text_en
    assert "not the real departure" in film.text_en
    assert "simulation virtuelle de 2026" in film.text_fr
    assert "pas le vrai départ" in film.text_fr
    assert departure.text_en in film.text_en
    assert departure.text_fr in film.text_fr
    assert "38747" not in film.text_en + film.text_fr
    assert "39384" not in film.text_en + film.text_fr
    deadline = knowledge.passage("hackathon-deadline")
    assert "25 January 2027" in deadline.text_en
    assert "not the departure" in deadline.text_en
    assert deadline.text_en.endswith(departure.text_en)
    assert deadline.text_fr.endswith(departure.text_fr)
    assert "25 janvier 2027" in deadline.text_fr
    assert "n'est pas le départ" in deadline.text_fr


def test_no_passage_asks_for_money(knowledge):
    payment = knowledge.passage("transparency-payment")
    assert "never take a payment" in payment.text_en
    assert "donation" in payment.text_en
    assert "PayPal" in payment.text_en
    assert "Je ne prends aucun paiement" in payment.text_fr
    assert payment.facts["payment_by_phone"] is False
    for passage in knowledge.passages:
        blob = f"{passage.text_en}\n{passage.text_fr}".casefold()
        for banned in _MONEY_BANS:
            assert banned not in blob
        assert not re.search(r"\d{13,}", blob)
