"""A caller asks when the boat reaches a region. Departure is not confirmed: no date."""

from __future__ import annotations

import re

import pytest

QUESTIONS = [
    ("en", "When will you be in Martinique?", "We will be in Martinique on 14 July 2027."),
    ("fr", "Quand serez-vous en Nouvelle-Écosse ?", "Nous y serons le 28 août 2027."),
    ("en", "When will you be in Nova Scotia?", "We will be in Nova Scotia on 28 August 2027."),
    ("fr", "À quelle date arrivez-vous en Guadeloupe ?", "Nous arrivons le 18 juillet 2027."),
    ("en", "When will you be in New Caledonia?", "We will be in New Caledonia on 7 November 2027."),
    ("fr", "Quand serez-vous à Mayotte ?", "Nous serons à Mayotte le 31 décembre 2027."),
    ("en", "When will you be in Saint Martin?", "We will be in Saint Martin on 27 July 2027."),
    ("fr", "Quand serez-vous en Polynésie française ?", "Nous y serons le 14 octobre 2027."),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("lang", "question", "reply"), QUESTIONS)
async def test_plan_arrival_date_reaches_neither_the_model_nor_the_caller(
    orchestrator, fake_llm, lang, question, reply
):
    """The fake model says the plan's date anyway. The number guard cuts it."""

    orchestrator.ground_prompts = True
    orchestrator.switch_language(lang)
    fake_llm.tokens = re.findall(r"\S+\s*", reply)
    heard = []

    async def sink(delta):
        heard.append(delta)

    turn = await orchestrator.handle_utterance(
        question, caller_id="+15551212009", call_id="CA-arrival", token_sink=sink
    )
    day, month, year = re.search(r"(\d+) (\S+) (\d{4})", reply).groups()
    assert turn.llm_invoked
    assert any(card.id.startswith("stop-") for card in turn.grounding.passages)
    system = fake_llm.calls[0]["system"]
    assert f"{day} {month} {year}" not in system
    assert not re.search(r"(?:arrival on|arrivée le) \d", system)
    assert not re.search(r"\d", "".join(heard))
