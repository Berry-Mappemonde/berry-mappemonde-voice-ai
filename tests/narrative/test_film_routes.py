"""Offline handoff to the existing snapshot adapter, speech iterator and interruption cursor."""

import asyncio
import json
import re

import pytest

from voice_ai.narration import LiveNarration, NarrationState
from voice_ai.narration.anchors import ms
from voice_ai.narrative.film_routes import islands_route, official_route
from voice_ai.narrative.film_selection import generate
from voice_ai.orchestrator.films import open_narration_directory
from voice_ai.persona.film import FilmNarration


@pytest.mark.parametrize("seconds", [120, 150, 180, 0])
def test_official_public_steps_and_anchor_positions(seconds):
    route = official_route()
    for lang, film in generate(route, seconds).items():
        chapters = film["chapters"]
        first, last = chapters[0], chapters[-1]
        assert first["fromName"] == last["toName"] == "Saint-Maur"
        assert last["fromName"] == first["toName"] == "La Rochelle"
        assert [i for i, c in enumerate(chapters) if c["transport"] == "road"] == [0, 19]
        assert [i for i, c in enumerate(chapters) if c["transport"] == "flight"] == [7, 10]
        assert chapters[7]["toName"] == chapters[10]["fromName"] == "Halifax"
        assert chapters[8]["toName"] == chapters[9]["fromName"] == "Saint-Pierre"
        times = []
        for c in chapters:
            if c["transport"] != "sea":
                assert not re.search(r"\b(nm|miles?|milles?|km)\b", c["text"], re.IGNORECASE)
            positions = []
            for a in c["anchors"]:
                assert c["text"].startswith(a["place"], a["charIdx"])
                positions.append(a["charIdx"])
                times.append(ms(a["t"]))
            assert positions == sorted(set(positions))
            assert len(positions) == (1 if c["transport"] == "road" else 2)
        assert times == sorted(times)
        assert all(s.at("dest", lang) == c["toName"] for s, c in zip(route, chapters, strict=True))


def test_approved_witness_has_seven_places_without_a_distance_or_clock():
    route = islands_route()
    assert [route[0].at("origin", "fr")] + [s.at("dest", "fr") for s in route] == [
        "Horta",
        "Angra do Heroísmo",
        "Praia da Vitória",
        "Ponta Delgada",
        "Porto Santo",
        "Caniçal",
        "Funchal",
    ]
    for film in generate(route, 0).values():
        for c in film["chapters"]:
            assert "906" not in c["text"] and "Saint-Maur" not in c["text"]
            assert not c["anchors"] and c["tA"] is None and c["tB"] is None


@pytest.mark.parametrize("lang", ["fr", "en"])
def test_coastal_labels_do_not_turn_into_tracks_or_dated_visits(lang):
    corsica = generate(official_route(), 0)[lang]["chapters"][2]["text"]
    terceira = generate(islands_route(), 0)[lang]["chapters"][1]["text"]
    assert "Calvi" in corsica and ("carte" if lang == "fr" else "chart") in corsica
    assert "Terceira" in terceira and "1994" in terceira
    assert all(word not in terceira for word in ("côte", "coast", "avant notre", "before our"))


@pytest.mark.asyncio
@pytest.mark.parametrize("seconds", [150, 180, 0])
async def test_two_callers_can_pause_switch_and_resume_independently(tmp_path, seconds):
    started = asyncio.Barrier(2)

    async def play(label, route, language, other):
        destination = tmp_path / label
        destination.mkdir()
        docs = generate(route, seconds)
        for lang, plan in docs.items():
            (destination / f"film_chapters.{lang}.json").write_text(
                json.dumps({"payload": plan}), encoding="utf-8"
            )
        real, owner = open_narration_directory(destination)
        assert real and owner
        try:

            async def interrupt(live, line):
                if len(live.spoken) == 1:
                    await asyncio.wait_for(started.wait(), timeout=5)
                    live.detour(f"question-{label}", f"answer-{label}")

            live = LiveNarration.load(real, language=language, after_sentence=interrupt)
            opening = await live.play()
            assert live.state == NarrationState.DETOUR
            cursor = live.cursor
            assert live.switch_language(other) == cursor
            rest = await live.resume()
            expected = list(FilmNarration.from_payload(docs[other], language=other))
            assert len(opening) == 1 and rest and len(expected) == len(rest) + 1
            assert [line.text for line in rest] == [line.text for line in expected[1:]]
            assert (rest[0].chapter_id, rest[0].sentence_index) == cursor
            assert live.state == NarrationState.COMPLETED
            assert [turn.question for turn in live.detours] == [f"question-{label}"]
            assert [turn.answer for turn in live.detours] == [f"answer-{label}"]
            assert await live.play() == ()
        finally:
            owner.cleanup()

    await asyncio.gather(
        play("A", official_route(), "fr", "en"), play("B", islands_route(), "en", "fr")
    )
