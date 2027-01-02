"""Open figures stay unspoken until the number guard can decide.

``19`` and ``15`` are allowed facts, so a streamed prefix must not emit the
first digit of ``19 metres``. No socket is opened.
"""

from __future__ import annotations

import re

import pytest

from voice_ai.app.llm import FakeLLMProvider
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.persona.guard import guard_spoken_reply, verified_expedition_facts
from voice_ai.persona.stream_hold import releasable_prefix

_DIGIT = re.compile(r"\d")


def test_open_figures_stay_in_the_current_sentence() -> None:
    assert releasable_prefix("Hello ") == "Hello "
    assert releasable_prefix("The depth is 1") == ""
    assert releasable_prefix("The depth is 19 ") == ""
    assert releasable_prefix("The official route is 38,") == ""
    assert releasable_prefix("The depth is quinze ") == ""
    assert releasable_prefix("The depth is fifteen") == ""
    assert releasable_prefix("Hello. The depth is 19") == "Hello. "
    route = "The official route is 38,747 nautical miles. "
    assert releasable_prefix(route) == route
    # A period after a digit can still be a decimal, so the sentence stays held.
    assert releasable_prefix("The crew is 6. ") == ""
    assert releasable_prefix("The departure is 15 May 2027. ") == ""
    assert releasable_prefix("The depth is 19 metres.") == "The depth is 19 metres."


def test_nineteen_metres_is_blocked_unless_a_metre_fact_says_so() -> None:
    facts = verified_expedition_facts()
    blocked = (
        "The depth is 19 metres.",
        "The depth is 15 meters.",
        "The depth is 19 m.",
        "Le fond est à 19 mètres.",
        "Le fond est à quinze mètres.",
        "It is nineteen meters deep.",
        "The depth is fifteen meters.",
    )
    for text in blocked:
        result = guard_spoken_reply(text, facts, lang="fr" if text.startswith("Le") else "en")
        assert result.used_fallback is True
        assert result.dropped_count >= 1
        assert not _DIGIT.search(result.text)
        assert "quinze" not in result.text.casefold()
        assert "fifteen" not in result.text.casefold()
        assert "nineteen" not in result.text.casefold()

    rejected = guard_spoken_reply("The departure is 15 May 2027.", facts, lang="en")
    assert rejected.used_fallback is True
    miles = guard_spoken_reply("The leg is 19 nautical miles.", facts, lang="en")
    assert miles.used_fallback is False
    assert miles.text == "The leg is 19 nautical miles."

    authorized = verified_expedition_facts({"swell_m": 19})
    swell = guard_spoken_reply("The swell is 19 metres.", authorized, lang="en")
    assert swell.used_fallback is False
    assert swell.text == "The swell is 19 metres."
    still_blocked = guard_spoken_reply("The depth is 15 metres.", authorized, lang="en")
    assert still_blocked.used_fallback is True
    assert "15" not in still_blocked.text


@pytest.mark.asyncio
async def test_split_digits_of_a_blocked_length_never_reach_the_sink() -> None:
    samples = (
        ["The depth is ", "1", "9", " metres."],
        ["1", "9 metres."],
        ["The depth is 19 metres."],
        ["The depth is fifteen", " meters."],
        ["Le fond est à ", "quinze", " mètres."],
    )
    for tokens in samples:
        heard = await _speak(tokens)
        assert not any(_DIGIT.search(piece) for piece in heard)
        blob = "".join(heard).casefold()
        assert "fifteen" not in blob
        assert "quinze" not in blob
        assert "nineteen" not in blob


@pytest.mark.asyncio
async def test_split_allowed_date_is_spoken_as_a_whole_number() -> None:
    rejected = await _speak(["The departure is ", "1", "5 May 2027."])
    assert "15 May" not in "".join(rejected)
    heard = await _speak(["Departure is envisaged from ", "1", "5 May 2027, ", "once the boat is financed."])
    assert "15 May 2027, once the boat is financed." in "".join(heard)
    assert all("15 May" not in piece or "financed" in piece for piece in heard)
    assert not any(piece.strip() in {"1", "5", "15"} for piece in heard)

    route = await _speak(["The official route is 38,", "747 nautical miles. ", "The crew is 6."])
    assert "38,747" in "".join(route)
    assert "The crew is 6." in "".join(route)
    assert not any(piece.endswith("38,") or piece == "38," for piece in route)


async def _speak(tokens: list[str]) -> list[str]:
    captain = CaptainOrchestrator(
        llm=FakeLLMProvider(tokens=tokens),
        caller_salt="stream-hold-salt",
        load_narration=False,
    )
    spoken: list[str] = []

    async def sink(delta: str) -> None:
        spoken.append(delta)

    try:
        await captain.handle_utterance(
            "How deep is the uncharted trench?",
            caller_id="+15551212009",
            call_id="CA-hold",
            token_sink=sink,
        )
    finally:
        captain.close()
    return spoken
