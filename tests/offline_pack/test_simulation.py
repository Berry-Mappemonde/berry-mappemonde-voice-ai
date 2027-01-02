"""The Captain says that it is in simulation until departure is confirmed."""

from __future__ import annotations

import pytest

from voice_ai.offline_pack.facts import SIMULATION_UNTIL_DEPARTURE, unsafe_departure
from voice_ai.persona import system_prompt
from voice_ai.persona.guard import guard_spoken_reply


@pytest.mark.parametrize(
    ("lang", "sentence"),
    [
        ("en", SIMULATION_UNTIL_DEPARTURE["en"]),
        ("fr", SIMULATION_UNTIL_DEPARTURE["fr"]),
        ("en", "We are in simulation mode until departure is confirmed."),
        ("fr", "Nous sommes en simulation jusqu’au départ confirmé."),
        ("en", "In the simulation, we are at sea."),
        ("fr", "Dans la simulation, nous sommes en mer."),
    ],
)
def test_guard_keeps_the_simulation_sentence(lang, sentence):
    result = guard_spoken_reply(sentence, lang=lang)
    assert result.text == sentence
    assert result.dropped_count == 0


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_system_prompt_has_the_same_sentence(lang):
    assert SIMULATION_UNTIL_DEPARTURE[lang] in system_prompt(lang)


@pytest.mark.parametrize(
    "claim",
    [
        "Jusqu’au départ confirmé du 15 mai 2027, nous sommes en simulation.",
        "Until departure on 15 May 2027 we are in simulation mode.",
        "Jusqu’au départ, le bateau est financé.",
        "Until departure, the departure is set.",
        "Le départ est confirmé.",
        "Departure is confirmed.",
        "In the simulation, we leave in May 2027.",
        "Dans la simulation, nous serons en mer en mai 2027.",
    ],
)
def test_simulation_wording_hides_no_departure_claim(claim):
    assert unsafe_departure(claim)
