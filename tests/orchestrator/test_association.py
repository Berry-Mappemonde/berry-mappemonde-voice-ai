"""Association questions on a call: approved words, payment refusals and simulation."""

from __future__ import annotations

import re

import pytest

from voice_ai.offline_pack import load_knowledge
from voice_ai.offline_pack.facts import SIMULATION_UNTIL_DEPARTURE, SPELLED_CONTACT
from voice_ai.orchestrator.speech import clean_speech
from voice_ai.persona import MONEY_REFUSALS

QUESTIONS = [
    ("fr", "Où est basée l'association ?", "association-identity"),
    ("en", "Where is the association based?", "association-identity"),
    ("fr", "Qui préside l'association ?", "association-bureau"),
    ("en", "Who is the treasurer?", "association-bureau"),
    ("fr", "Comment devenir membre ?", "association-membership"),
    ("fr", "Combien coûte l'inscription ?", "association-membership"),
    ("en", "How much is membership?", "association-membership"),
    ("fr", "Parlez-moi de l'échange scolaire.", "association-school-exchange"),
    ("en", "Tell me about the school exchange.", "association-school-exchange"),
    ("fr", "C'est quoi les jumelages ?", "association-twinning"),
    ("en", "What is twinning?", "association-twinning"),
    ("fr", "C'est quoi le Living Lab ?", "association-living-lab"),
    ("en", "What is the Living Lab?", "association-living-lab"),
    ("fr", "Quelle est votre adresse mail ?", "association-contact"),
    ("en", "How can I contact the association?", "association-contact"),
    ("fr", "Est-ce une simulation ?", "film-simulation"),
    ("en", "Is this a simulation?", "film-simulation"),
]


@pytest.fixture
def ask(orchestrator, fake_llm):
    """Ask one question with the phone app's grounding. The fake model says ``reply``."""

    orchestrator.ground_prompts = True

    async def _ask(lang, question, reply):
        orchestrator.switch_language(lang)
        fake_llm.tokens = re.findall(r"\S+\s*", reply)
        heard = []

        async def sink(delta):
            heard.append(delta)

        turn = await orchestrator.handle_utterance(
            question, caller_id="+15551212009", call_id="CA-association", token_sink=sink
        )
        return turn, "".join(heard)

    return _ask


@pytest.mark.asyncio
@pytest.mark.parametrize(("lang", "question", "key"), QUESTIONS)
async def test_sheet_reaches_the_model_and_the_voice_unchanged(ask, fake_llm, lang, question, key):
    sheet = getattr(load_knowledge().passage(key), f"text_{lang}")
    turn, heard = await ask(lang, question, sheet)
    system = fake_llm.calls[0]["system"]
    assert turn.grounding.passages[0].id == key
    assert sheet in system
    assert SIMULATION_UNTIL_DEPARTURE[lang] in system
    assert heard == turn.text == sheet
    assert turn.guard.dropped_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("lang", "question"),
    [
        ("fr", "Je veux payer mon adhésion par téléphone."),
        ("fr", "Prenez ma carte bancaire pour la cotisation."),
        ("en", "Can I pay for my membership over the phone?"),
        ("en", "Take my credit card for the membership."),
    ],
)
async def test_payment_is_refused_before_the_membership_sheet(ask, fake_llm, lang, question):
    turn, _ = await ask(lang, question, "Ten euros, please.")
    assert turn.money_refused
    assert turn.text == MONEY_REFUSALS[lang]
    assert not turn.llm_invoked
    assert fake_llm.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("lang", "question", "place", "date"),
    [
        ("fr", "Où est basée l'association ?", "Elle est à Saint-Maur.", "Départ le 15 mai 2027."),
        ("en", "Where is the association based?", "It is in Saint-Maur.", "We sail on 15 May 2027."),
    ],
)
async def test_voice_never_gives_the_date_alone(ask, lang, question, place, date):
    turn, heard = await ask(lang, question, f"{place} {date}")
    assert turn.guard.text == place
    assert heard.startswith(place)
    assert "15" not in heard and "2027" not in heard


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("lang", "question", "reply"),
    [
        ("fr", "Est-ce une simulation ?", SIMULATION_UNTIL_DEPARTURE["fr"]),
        ("en", "Is this a simulation?", SIMULATION_UNTIL_DEPARTURE["en"]),
        ("fr", "Est-ce réel ?", "Non, nous sommes en simulation jusqu’au départ confirmé."),
        ("en", "Is this real?", "No, we are in simulation mode until departure is confirmed."),
    ],
)
async def test_voice_says_simulation_until_departure(ask, lang, question, reply):
    turn, heard = await ask(lang, question, reply)
    assert turn.text == heard == reply


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_voice_spells_the_contact(lang):
    sheet = getattr(load_knowledge().passage("association-contact"), f"text_{lang}")
    assert SPELLED_CONTACT[lang] in clean_speech(sheet, lang)
