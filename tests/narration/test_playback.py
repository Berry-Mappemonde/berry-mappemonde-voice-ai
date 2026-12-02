"""Full-chapter playback and chapter jumps. No language model and no network."""

from __future__ import annotations

import ast
import json
import urllib.request
from pathlib import Path

import pytest

import voice_ai.narration as narration_pkg
from voice_ai.narration import EVENT_TYPES, LiveNarration, NarrationState
from voice_ai.persona import film as film_module

FIXTURES = Path(__file__).resolve().parent / "fixtures"
PERSONA_EN = Path(__file__).resolve().parents[1] / "persona" / "fixtures" / "film_chapters.en.json"
_REQUIRED = {"type", "chapter_id", "sentence_index", "lang"}


def _positions(lines) -> list[tuple[str, int, str]]:
    return [(line.chapter_id, line.sentence_index, line.text) for line in lines]


def _boundary_events(lines) -> list[tuple[str, str, int]]:
    events: list[tuple[str, str, int]] = []
    for index, line in enumerate(lines):
        started = index == 0 or lines[index - 1].chapter_id != line.chapter_id
        if started:
            events.append(("chapter_started", line.chapter_id, line.sentence_index))
        ended = index + 1 == len(lines) or lines[index + 1].chapter_id != line.chapter_id
        if ended:
            events.append(("chapter_completed", line.chapter_id, line.sentence_index))
    return events


def test_package_does_not_import_a_network_client():
    root = Path(narration_pkg.__file__).resolve().parent
    banned = {
        "httpx",
        "urllib",
        "requests",
        "aiohttp",
        "socket",
        "openai",
        "twilio",
        "websockets",
        "http",
    }
    for path in sorted(root.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module.split(".")[0]]
            assert not (set(modules) & banned), path.name
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                lowered = node.value.lower()
                assert "http://" not in lowered
                assert "https://" not in lowered
                assert "naviguide.fr" not in lowered
                assert "blueintelligence.online" not in lowered


@pytest.mark.asyncio
async def test_full_playback_follows_the_chapter_iterator(monkeypatch: pytest.MonkeyPatch):
    reference = list(
        film_module.FilmNarration.load(FIXTURES / "film_chapters.en.json", language="en")
    )
    seen: list = []
    narration = LiveNarration.load(FIXTURES, language="en")
    narration.bus.add_listener(seen.append)

    def fail_split(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("split_short_sentences was called during playback")

    def fail_open(*_args: object, **_kwargs: object):
        raise AssertionError("urlopen was called during playback")

    monkeypatch.setattr(film_module, "split_short_sentences", fail_split)
    monkeypatch.setattr(urllib.request, "urlopen", fail_open)

    spoken = await narration.play()
    assert narration.state is NarrationState.COMPLETED
    assert narration.cursor is None
    assert _positions(spoken) == _positions(reference)
    assert [line.text for line in spoken] == [
        "The expedition left Saint-Maur.",
        "The same day, the boat sailed for Ajaccio.",
        "On June 4 the boat left Ajaccio.",
        "Arrival at Fort-de-France was on July 14.",
        "The boat then sailed north.",
        "The leg ended at Pointe-a-Pitre.",
    ]
    assert [(event.type, event.chapter_id, event.sentence_index) for event in seen] == (
        _boundary_events(spoken)
    )
    assert {event.type for event in seen} <= set(EVENT_TYPES)
    assert {event.lang for event in seen} == {"en"}
    for event in seen:
        payload = event.to_dict()
        assert _REQUIRED <= set(payload)
        json.dumps(payload)

    opening = seen[0]
    assert opening.type == "chapter_started"
    assert opening.sentence_index == 0
    assert opening.waypoint["fromName"] == "Saint-Maur"
    assert opening.waypoint["toName"] == "Ajaccio"
    assert next(iter(opening.waypoint["anchors"]))["kind"] == "depart"
    assert opening.coordinates["latitude"] == pytest.approx(48.806)
    assert opening.coordinates["longitude"] == pytest.approx(2.485)
    with pytest.raises(TypeError):
        opening.waypoint["fromName"] = "Mutated"
    with pytest.raises(TypeError):
        opening.waypoint["anchors"][0]["kind"] = "mutated"

    leg_1 = next(event for event in seen if event.chapter_id == "leg-1")
    assert leg_1.waypoint["name"] == "Ajaccio"
    assert leg_1.waypoint["fromName"] == "Ajaccio"
    assert leg_1.coordinates == {"latitude": 41.919, "longitude": 8.739}

    leg_2 = next(event for event in seen if event.chapter_id == "leg-2")
    assert leg_2.waypoint["toName"] == "Pointe-a-Pitre"
    assert "coordinates" not in leg_2.to_dict()


@pytest.mark.asyncio
async def test_french_playback_matches_its_own_file():
    reference = list(
        film_module.FilmNarration.load(FIXTURES / "film_chapters.fr.json", language="fr")
    )
    narration = LiveNarration.load(FIXTURES / "film_chapters.fr.json")
    assert narration.language == "fr"
    spoken = await narration.play()
    assert _positions(spoken) == _positions(reference)
    assert spoken[0].text == "L'expédition quitte Saint-Maur."
    assert spoken[-1].text == "L'étape se termine à Pointe-à-Pitre."
    assert all("expedition left" not in line.text.casefold() for line in spoken)


@pytest.mark.asyncio
async def test_next_chapter_skips_the_rest_of_the_current_chapter():
    narration = LiveNarration.load(FIXTURES, language="en")
    seen: list = []
    narration.bus.add_listener(seen.append)

    def jump(live: LiveNarration, _line) -> None:
        if len(live.spoken) == 1:
            assert live.next_chapter() == ("leg-1", 0)

    narration.after_sentence = jump
    spoken = await narration.play()
    started = [
        (event.chapter_id, event.sentence_index)
        for event in seen
        if event.type == "chapter_started"
    ]
    assert started == [
        ("leg-0", 0),
        ("leg-1", 0),
        ("leg-2", 0),
    ]
    assert [event.chapter_id for event in seen if event.type == "chapter_completed"] == [
        "leg-1",
        "leg-2",
    ]
    assert _positions(spoken) == [
        ("leg-0", 0, "The expedition left Saint-Maur."),
        ("leg-1", 0, "On June 4 the boat left Ajaccio."),
        ("leg-1", 1, "Arrival at Fort-de-France was on July 14."),
        ("leg-2", 0, "The boat then sailed north."),
        ("leg-2", 1, "The leg ended at Pointe-a-Pitre."),
    ]


def test_previous_and_next_move_to_sentence_zero():
    narration = LiveNarration.load(FIXTURES, language="en")
    assert narration.cursor == ("leg-0", 0)
    assert narration.previous_chapter() == ("leg-0", 0)
    assert narration.next_chapter() == ("leg-1", 0)
    assert narration.next_chapter() == ("leg-2", 0)
    assert narration.next_chapter() is None
    assert narration.cursor == ("leg-2", 0)
    assert narration.previous_chapter() == ("leg-1", 0)
    assert narration.previous_chapter() == ("leg-0", 0)


@pytest.mark.asyncio
async def test_previous_after_the_film_restarts_the_last_chapter():
    narration = LiveNarration.load(FIXTURES, language="en")
    await narration.play()
    assert narration.next_chapter() is None
    assert narration.previous_chapter() == ("leg-2", 0)
    assert narration.state is NarrationState.IDLE
    replay = await narration.play()
    assert [(line.chapter_id, line.sentence_index) for line in replay] == [
        ("leg-2", 0),
        ("leg-2", 1),
    ]


@pytest.mark.asyncio
async def test_persona_snapshot_has_waypoints_and_no_coordinates():
    narration = LiveNarration.load(PERSONA_EN)
    seen: list = []
    narration.bus.add_listener(seen.append)
    spoken = await narration.play()
    reference = list(film_module.FilmNarration.load(PERSONA_EN, language="en"))
    assert _positions(spoken) == _positions(reference)
    assert seen[0].waypoint["fromName"] == "Saint-Maur"
    assert seen[0].waypoint["toName"] == "Ajaccio (Corsica)"
    assert "coordinates" not in seen[0].to_dict()
    assert seen[0].lang == "en"


def test_only_film_chapter_files_are_read(tmp_path: Path):
    rogue = tmp_path / "notes.json"
    rogue.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="film_chapters"):
        LiveNarration.load(rogue)
    with pytest.raises(FileNotFoundError):
        LiveNarration.load(tmp_path)
    with pytest.raises(ValueError, match="does not match"):
        LiveNarration.load(FIXTURES / "film_chapters.en.json", language="fr")
