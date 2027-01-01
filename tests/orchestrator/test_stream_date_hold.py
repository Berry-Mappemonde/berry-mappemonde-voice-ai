"""A streamed reply never starts a date that the guard has not judged.

The model is a fake one and no socket is opened.
"""

from __future__ import annotations

import re

import pytest

from voice_ai.app.llm import FakeLLMProvider
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.persona.guard import DATE_REFUSAL
from voice_ai.persona.stream_hold import releasable_prefix

INVENTED = {
    "en": (
        "We will be in Nova Scotia on 19 August 2027.",
        "We will be in Nova Scotia on the nineteenth of August.",
        "We will be in Nova Scotia on August 19th.",
        "The stop is planned from 15 to 19 August.",
        "We arrive on Aug. 19.",
    ),
    "fr": (
        "Nous serons en Corse le premier juin.",
        "Nous serons en Nouvelle-Écosse le dix-neuf août 2027.",
        "L’escale est prévue entre le 15 et le 19 août.",
        "Nous arrivons le 6 févr. à Halifax.",
    ),
}
YEARLESS_FIGURES = (
    ("en", "We leave 15/05."),
    ("en", "We leave 15-05."),
    ("en", "We leave on 15-05."),
    ("fr", "Nous partons 15/05."),
    ("en", "Departure 15/05."),
    ("en", "We leave 05/15."),
    ("en", "We leave 15 / 05."),
    ("en", "We leave 15 - 05."),
    ("en", "We leave on 15 / 05."),
    ("en", "We leave by 15 - 05."),
    ("fr", "Nous partons le 15 / 05."),
    ("fr", "Nous partons le 15 - 05."),
    ("en", "We leave 15/ 05."),
    ("en", "We leave 15 /05."),
    ("en", "We leave 15–05."),
    ("en", "We leave 15—05."),
    ("en", "We leave 15⁄05."),
    ("en", "We leave 15／05."),
    ("en", "We leave 15. 05."),
    ("en", "We leave 15 . 05."),
    ("en", "We leave on 15 . 05."),
    ("en", "We leave 15 .05."),
    ("fr", "Nous partons 15. 05."),
    ("fr", "Nous partons 15 . 05."),
    ("fr", "Nous partons le 15 . 05."),
    ("fr", "Nous partons 15 .05."),
    ("en", "We leave 15∕05."),
    ("en", "We leave 15\u00a0/\u00a005."),
    ("en", "We leave 15 05."),
    ("en", "We leave 15 5."),
    ("en", "We leave 5 15."),
    ("en", "We leave 05 15."),
    ("en", "We leave on 15 05."),
    ("en", "Departure 15 05."),
    ("en", "We sail on 15 05 from La Rochelle."),
    ("en", "We leave 15, 05."),
    ("en", "We leave 15 , 05."),
    ("en", "We leave 15\u00a005."),
    ("en", "We leave 15\u202f05."),
    ("en", "We leave 15\u200905."),
    ("en", "We leave fifteen oh five."),
    ("en", "We leave fifteen zero five."),
    ("en", "We leave fifteen 05."),
    ("en", "We leave the fifteenth of the fifth."),
    ("fr", "Nous partons 15 05."),
    ("fr", "Nous partons le 15 05."),
    ("fr", "Nous partons le 05 15."),
    ("fr", "Nous partons le 15, 05."),
    ("fr", "Nous partons le quinze zéro cinq."),
    ("fr", "Nous partons le quinze du cinq."),
)
WHEN = {"en": "When will you be in Nova Scotia?", "fr": "Quand serez-vous en Nouvelle-Écosse ?"}
OTHER = {"en": "Tell me about life on board.", "fr": "Parlez-moi de la vie à bord."}
_PART_OF_A_DATE = re.compile(
    r"\d|nineteen|fifteen|dix-neuf|quinze|premier|aug|june|ao[uû]|juin|f[ée]v", re.IGNORECASE
)


def test_an_open_date_holds_its_sentence() -> None:
    assert releasable_prefix("We will be there in Janu") == "We will be there in "
    assert releasable_prefix("We will be there in January ") == ""
    assert releasable_prefix("We arrive on the nineteenth of ") == ""
    assert releasable_prefix("The stop is planned from 15 to ") == ""
    assert releasable_prefix("Hello. We arrive on Aug. ") == "Hello. "
    assert releasable_prefix("We leave 15. ", whole_sentences=True) == ""
    assert releasable_prefix("We leave 15. 05.", whole_sentences=True) == ""
    assert releasable_prefix("We leave 15 . ", whole_sentences=True) == ""
    assert releasable_prefix("We leave 15 . 05.", whole_sentences=True) == ""
    assert releasable_prefix("We leave 15 ") == ""
    assert releasable_prefix("We leave 15, ") == ""
    assert releasable_prefix("We leave fifteen oh ") == ""
    assert releasable_prefix("We march to the harbour ") == "We march to the harbour "
    assert releasable_prefix("There are 19 stopovers ") == "There are 19 stopovers "
    assert releasable_prefix("We sail on", whole_sentences=True) == ""
    assert releasable_prefix("We sail on. The crew", whole_sentences=True) == "We sail on. "


@pytest.mark.asyncio
@pytest.mark.parametrize("pieces", [r"\S+\s*", r"\s*\S+", r"(?s)."])
@pytest.mark.parametrize("lang", ["en", "fr"])
async def test_no_part_of_an_invented_date_is_spoken(lang, pieces) -> None:
    for reply in INVENTED[lang]:
        tokens = re.findall(pieces, reply)
        assert not _PART_OF_A_DATE.search("".join(await _speak(OTHER[lang], tokens, lang)))
        # After a question about time, the caller hears a whole sentence.
        assert await _speak(WHEN[lang], tokens, lang) == [DATE_REFUSAL[lang]]


@pytest.mark.asyncio
@pytest.mark.parametrize("lang,reply", YEARLESS_FIGURES)
async def test_a_yearless_numeric_date_is_refused_in_the_turn_text(lang, reply) -> None:
    turn = await _turn(OTHER[lang], [reply], lang)
    assert turn.llm_invoked
    assert turn.guard.text == DATE_REFUSAL[lang]
    assert reply not in turn.text
    for written in ("15/05", "15-05", "05/15", "15 / 05", "15 - 05", "15. 05", "15 . 05", "15 .05"):
        assert written not in turn.text


@pytest.mark.asyncio
@pytest.mark.parametrize("pieces", [r"\S+\s*", r"\s*\S+", r"(?s)."])
@pytest.mark.parametrize("lang,reply", YEARLESS_FIGURES)
async def test_a_yearless_numeric_date_is_refused_in_the_stream(lang, reply, pieces) -> None:
    tokens = re.findall(pieces, reply)
    spoken = "".join(await _speak(OTHER[lang], tokens, lang))
    assert not _PART_OF_A_DATE.search(spoken)
    for written in ("15/05", "15-05", "05/15", "15 / 05", "15 - 05", "15. 05", "15 . 05", "15 .05"):
        assert written not in spoken
    # After a question about time, the caller hears a whole sentence.
    assert await _speak(WHEN[lang], tokens, lang) == [DATE_REFUSAL[lang]]


@pytest.mark.asyncio
async def test_only_a_question_about_time_waits_for_whole_sentences() -> None:
    tokens = ["Life ", "on board ", "is calm. ", "We ", "read."]
    assert await _speak(OTHER["en"], tokens, "en") == tokens
    assert await _speak(WHEN["en"], tokens, "en") == ["Life on board is calm. ", "We read."]
    tokens = ["We stop ", "there. ", "We arrive ", "in ", "August."]
    assert await _speak(WHEN["en"], tokens, "en") == ["We stop there. "]


async def _speak(question: str, tokens: list[str], lang: str) -> list[str]:
    spoken: list[str] = []

    async def sink(delta: str) -> None:
        spoken.append(delta)

    await _turn(question, tokens, lang, token_sink=sink)
    return spoken


async def _turn(question: str, tokens: list[str], lang: str, token_sink=None):
    captain = CaptainOrchestrator(
        llm=FakeLLMProvider(tokens=tokens),
        caller_salt="stream-date-salt",
        load_narration=False,
    )
    captain.switch_language(lang)
    try:
        turn = await captain.handle_utterance(
            question,
            caller_id="+15551212009",
            call_id="CA-date-hold",
            token_sink=token_sink,
        )
    finally:
        captain.close()
    assert turn.llm_invoked
    return turn
