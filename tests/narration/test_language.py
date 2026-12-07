"""Switching the live narration between the English and French chapter files."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from voice_ai.narration import LiveNarration, NarrationState

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _english_only(text: str) -> str:
    payload = {
        "body": {
            "chapters": [
                {
                    "id": "leg-0",
                    "fromName": "Saint-Maur",
                    "toName": "Ajaccio",
                    "text": text,
                }
            ]
        }
    }
    return json.dumps(payload)


@pytest.mark.asyncio
async def test_switch_keeps_the_cursor_and_reads_the_other_file():
    narration = LiveNarration.load(FIXTURES, language="en")
    seen: list = []
    narration.bus.add_listener(seen.append)
    limit = {"count": 1}

    def pause_at(live: LiveNarration, _line) -> None:
        if len(live.spoken) >= limit["count"]:
            live.pause()

    narration.after_sentence = pause_at
    opening = await narration.play()
    assert opening[0].text == "The expedition left Saint-Maur."
    assert narration.cursor == ("leg-0", 1)
    assert narration.state is NarrationState.PAUSED

    switched = narration.switch_language("fr-FR")
    assert switched == ("leg-0", 1)
    assert narration.language == "fr"
    assert narration.cursor == ("leg-0", 1)
    rebound = next(
        event for event in reversed(seen) if event.type == "chapter_started" and event.lang == "fr"
    )
    assert (rebound.chapter_id, rebound.sentence_index) == ("leg-0", 1)
    assert rebound.waypoint["fromName"] == "Saint-Maur"

    limit["count"] = 2
    french = await narration.resume()
    assert len(french) == 1
    assert french[0].text == "Le jour même, le bateau fait route vers Ajaccio."
    assert (french[0].chapter_id, french[0].sentence_index) == ("leg-0", 1)
    assert narration.cursor == ("leg-1", 0)

    narration.switch_language("en")
    assert narration.language == "en"
    assert narration.cursor == ("leg-1", 0)
    limit["count"] = 3
    english = await narration.resume()
    assert english[0].text == "On June 4 the boat left Ajaccio."
    assert (english[0].chapter_id, english[0].sentence_index) == ("leg-1", 0)
    assert {event.lang for event in seen} == {"en", "fr"}
    resumed = [event for event in seen if event.type == "chapter_resumed"]
    assert [(event.lang, event.chapter_id, event.sentence_index) for event in resumed] == [
        ("fr", "leg-0", 1),
        ("en", "leg-1", 0),
    ]


def test_switch_before_playback_uses_the_selected_file():
    narration = LiveNarration.load(FIXTURES / "film_chapters.en.json")
    assert narration.switch_language("en") == ("leg-0", 0)
    assert narration.switch_language("fr") == ("leg-0", 0)
    assert narration.language == "fr"


def test_missing_language_file_is_rejected(tmp_path: Path):
    source = tmp_path / "film_chapters.en.json"
    source.write_text(_english_only("Only the English file is here."), encoding="utf-8")
    narration = LiveNarration.load(source)
    with pytest.raises(ValueError, match="film_chapters.fr.json"):
        narration.switch_language("fr")

