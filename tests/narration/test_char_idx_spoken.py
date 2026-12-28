"""Map-sync charIdx points at the sentence the relay is speaking.

``charIdx`` counts characters in the written chapter ``text``, the string the
anchors index. The relay speaks ``clean_speech`` of each line, which is longer,
so these tests pin sentence ``i`` of the event to spoken line ``i`` through its
written source rather than through spoken offsets.
"""

from __future__ import annotations

import json

import pytest

from voice_ai.demo_ui.app import packaged_snapshot_dir
from voice_ai.narration.anchors import ms, resolve_t_for_char_idx
from voice_ai.narration.events import NarrationEvent, location_fields, sync_event
from voice_ai.naviguide_ext import NO_NUMBER_FILTER, guard_spoken_reply
from voice_ai.orchestrator.speech import clean_speech
from voice_ai.persona.film import FilmNarration

_LEG_0_STARTS = {"en": [0, 68, 168, 257], "fr": [0, 80, 195, 294]}
# Example value, for this test only. The packaged film gives leg-0 no arrival
# time, because no source has one, and a moving clock needs two instants.
_EXAMPLE_ARRIVAL = "2027-05-15T18:00:00Z"
_OPENING = {
    "en": "Departure is envisaged from fifteen May twenty twenty-seven, once the boat is financed.",
    "fr": (
        "Le départ est envisagé à partir du quinze mai deux mille vingt-sept, "
        "lorsque le bateau sera financé."
    ),
}


def _payload(lang: str) -> dict:
    path = packaged_snapshot_dir() / f"film_chapters.{lang}.json"
    return json.loads(path.read_text(encoding="utf-8"))["payload"]


def _with_example_arrival(chapter: dict) -> None:
    """Arrive at the last sentence of the chapter, at the example time."""

    assert "tB" not in chapter
    chapter["tB"] = _EXAMPLE_ARRIVAL
    chapter["anchors"].append(
        {
            "charIdx": chapter["sentenceCharIdx"][-1],
            "t": _EXAMPLE_ARRIVAL,
            "place": chapter["toName"],
            "kind": "arrive",
        }
    )


def _relay_speech(text: str, lang: str) -> str:
    """What ``CaptainRelaySession`` sends for one narration line."""

    guarded = guard_spoken_reply(text, NO_NUMBER_FILTER, lang=lang).text
    return clean_speech(guarded, lang) if guarded else ""


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_char_idx_starts_each_spoken_sentence_of_leg_0(lang: str) -> None:
    payload = _payload(lang)
    chapter = next(item for item in payload["chapters"] if item["id"] == "leg-0")
    _with_example_arrival(chapter)
    text = chapter["text"]
    lines = [
        line
        for line in FilmNarration.from_payload({"body": payload}, language=lang)
        if line.chapter_id == "leg-0"
    ]
    spoken = [_relay_speech(line.text, lang) for line in lines]
    assert spoken[0] == _OPENING[lang]

    events = []
    for line in lines:
        waypoint, coordinates = location_fields(line.metadata)
        event = NarrationEvent(
            type="chapter_resumed",
            chapter_id=line.chapter_id,
            sentence_index=line.sentence_index,
            lang=lang,
            waypoint=waypoint,
            coordinates=coordinates,
        )
        # The bus event and the frame /events sends agree.
        synced = sync_event(event, chapter)
        assert (synced.char_idx, synced.t) == (event.char_idx, event.t)
        events.append(event)

    starts = [event.char_idx for event in events]
    assert starts == _LEG_0_STARTS[lang]
    ends = [*starts[1:], len(text)]
    for start, end, line, said in zip(starts, ends, lines, spoken, strict=True):
        written = text[start:end].strip()
        assert written == line.text
        assert _relay_speech(written, lang) == said

    instants = [ms(event.t) for event in events]
    assert instants == sorted(instants)
    assert instants[2] < ms(chapter["tB"]) == instants[3]

    # Counting spoken characters would read the anchor clock ahead of the voice.
    spoken_starts = [sum(len(part) + 1 for part in spoken[:index]) for index in range(len(spoken))]
    for index in (1, 2):
        ahead = resolve_t_for_char_idx(
            chapter["anchors"], spoken_starts[index], t_a=chapter["tA"], t_b=chapter["tB"]
        )
        assert ms(ahead) > instants[index]
