"""Barge-in, a question detour, and resume at the saved sentence."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from voice_ai.narration import LiveNarration, NarrationState

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ANSWER = "The boat is on passage from Saint-Maur to Ajaccio."
SECOND_ANSWER = "The same chapter continues after this question."


@pytest.mark.asyncio
async def test_barge_in_detour_resumes_the_exact_sentence():
    narration = LiveNarration.load(FIXTURES, language="en")
    seen: list = []
    narration.bus.add_listener(seen.append)

    def interrupt(live: LiveNarration, _line) -> None:
        if len(live.spoken) == 1:
            cursor = live.pause()
            assert cursor == ("leg-0", 1)
            turn = live.detour("Where is the boat?", ANSWER)
            assert turn.answer == ANSWER
            assert turn.resume_at == ("leg-0", 1)
            assert live.cursor == ("leg-0", 1)

    narration.after_sentence = interrupt
    spoken = await narration.play()
    assert [line.text for line in spoken] == ["The expedition left Saint-Maur."]
    assert narration.state is NarrationState.DETOUR
    assert narration.cursor == ("leg-0", 1)
    assert narration.detours[0].question == "Where is the boat?"
    assert narration.detours[0].answer == ANSWER

    again = narration.detour("Is the chapter finished?", SECOND_ANSWER)
    assert again.resume_at == ("leg-0", 1)
    assert narration.cursor == ("leg-0", 1)
    assert [event.type for event in seen if event.type == "narration_interrupted"] == [
        "narration_interrupted"
    ]

    paused = next(event for event in seen if event.type == "chapter_paused")
    interrupted = next(event for event in seen if event.type == "narration_interrupted")
    assert (paused.chapter_id, paused.sentence_index, paused.lang) == ("leg-0", 1, "en")
    assert (interrupted.chapter_id, interrupted.sentence_index, interrupted.lang) == (
        "leg-0",
        1,
        "en",
    )
    assert paused.waypoint["fromName"] == "Saint-Maur"
    assert paused.coordinates["latitude"] == pytest.approx(48.806)

    rest = await narration.resume()
    assert narration.detours[0].answer == ANSWER
    assert rest[0].text == "The same day, the boat sailed for Ajaccio."
    assert (rest[0].chapter_id, rest[0].sentence_index) == ("leg-0", 1)
    assert ANSWER not in {line.text for line in narration.spoken}
    assert [line.text for line in narration.spoken] == [
        "The expedition left Saint-Maur.",
        "The same day, the boat sailed for Ajaccio.",
        "On June 4 the boat left Ajaccio.",
        "Arrival at Fort-de-France was on July 14.",
        "The boat then sailed north.",
        "The leg ended at Pointe-a-Pitre.",
    ]
    resumed = next(event for event in seen if event.type == "chapter_resumed")
    assert (resumed.chapter_id, resumed.sentence_index, resumed.lang) == ("leg-0", 1, "en")
    kinds = [event.type for event in seen]
    assert kinds.index("chapter_paused") < kinds.index("narration_interrupted")
    assert kinds.index("narration_interrupted") < kinds.index("chapter_resumed")


@pytest.mark.asyncio
async def test_concurrent_barge_in_stops_before_the_next_sentence():
    narration = LiveNarration.load(FIXTURES, language="en")
    entered = asyncio.Event()
    release = asyncio.Event()

    async def hold(live: LiveNarration, _line) -> None:
        if len(live.spoken) == 1:
            entered.set()
            await release.wait()

    narration.after_sentence = hold
    task = asyncio.create_task(narration.play())
    await asyncio.wait_for(entered.wait(), timeout=2)
    cursor = narration.pause()
    assert cursor == ("leg-0", 1)
    release.set()
    spoken = await asyncio.wait_for(task, timeout=2)
    assert [line.sentence_index for line in spoken] == [0]
    assert narration.state is NarrationState.PAUSED
    assert narration.cursor == ("leg-0", 1)


def test_detour_rejects_blank_text():
    narration = LiveNarration.load(FIXTURES, language="en")
    with pytest.raises(ValueError, match="question"):
        narration.detour("   ", "An answer.")
    with pytest.raises(ValueError, match="answer"):
        narration.detour("Where is the boat?", " ")


@pytest.mark.asyncio
async def test_resume_when_idle_is_refused():
    narration = LiveNarration.load(FIXTURES, language="en")
    with pytest.raises(RuntimeError, match="not paused"):
        await narration.resume()
