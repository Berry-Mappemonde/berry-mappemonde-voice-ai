"""Departure answers must be independent of model output and simulation time."""

import pytest

from voice_ai.offline_pack.facts import DEPARTURE, MARITIME_DEPARTURE


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lang,question,answer",
    [
        ("fr", "Vous partez bien le 15 mai ?", "La date n’est pas fixée. " + DEPARTURE["fr"]),
        ("en", "Are you leaving on May 15?", "The date has not been set. " + DEPARTURE["en"]),
        ("fr", "D’où partez-vous ?", MARITIME_DEPARTURE["fr"]),
        ("en", "Where are you departing from?", MARITIME_DEPARTURE["en"]),
        ("fr", "Est-ce financé ?", "Je n’ai pas de confirmation du financement du bateau. " + DEPARTURE["fr"]),
        ("en", "Is it financed?", "I have no confirmation of boat financing. " + DEPARTURE["en"]),
        ("fr", "Le bateau est-il parti ?", "Je n’ai pas de confirmation du départ. Nous sommes en simulation."),
        ("en", "Has the boat left?", "I have no confirmation of departure. We are in simulation mode."),
    ],
)
async def test_departure_questions(orchestrator, lang, question, answer):
    orchestrator.switch_language(lang)
    turn = await orchestrator.handle_utterance(question, caller_id="+15551212009", call_id="CA-plan")
    assert turn.text == answer
    assert not turn.llm_invoked
    assert not turn.guard.dropped_count
