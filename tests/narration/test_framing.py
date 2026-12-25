"""Spoken film lines name the 2026 simulation, the last leg at sea, and nautical miles."""

from __future__ import annotations

import json
from pathlib import Path

from voice_ai.persona.film import FilmNarration
from voice_ai.persona.framing import frame_spoken_film
from voice_ai.worker.film_data import chapters


def test_framing_is_idempotent_and_leaves_unrelated_lines() -> None:
    plain = "The expedition left Saint-Maur."
    assert frame_spoken_film(plain, "en") == plain
    assert frame_spoken_film(plain, "fr") == plain
    nautical = "The leg is 192 nautical miles."
    assert frame_spoken_film(nautical, "en") == nautical
    assert frame_spoken_film(frame_spoken_film(nautical, "en"), "en") == nautical


def test_english_distances_and_today_are_the_simulation() -> None:
    spoken = frame_spoken_film(
        "The expedition left on May 15, 2026. The leg is 1,819 miles. "
        "Today, the boat is in La Rochelle.",
        "en",
    )
    assert "May 15, 2026 in the virtual simulation" in spoken
    assert "1,819 nautical miles" in spoken
    assert "In the 2026 virtual simulation, the boat is in La Rochelle." in spoken
    assert "Today, the boat is" not in spoken
    assert " miles" not in spoken.replace(" nautical miles", "")
    assert frame_spoken_film(spoken, "en") == spoken


def test_french_today_line_is_the_simulation() -> None:
    spoken = frame_spoken_film(
        "L'expédition a quitté La Rochelle le 15 mai 2026. Aujourd’hui, le bateau est à La Rochelle.",
        "fr",
    )
    assert "15 mai 2026, dans la simulation virtuelle," in spoken
    assert "Dans la simulation virtuelle de 2026, le bateau est à La Rochelle." in spoken
    assert "Aujourd’hui, le bateau est" not in spoken
    assert frame_spoken_film(spoken, "fr") == spoken


def test_embedded_film_returns_to_la_rochelle_on_the_last_leg_at_sea() -> None:
    returns = {
        "en": (
            "On February 24, for the last leg at sea, "
            "Berry-Mappemonde leaves Europa (TAAF) for La Rochelle."
        ),
        "fr": (
            "Le 24 février, pour la dernière étape en mer, "
            "Berry-Mappemonde quitte Europa (TAAF) pour La Rochelle."
        ),
    }
    for language, line in returns.items():
        film = FilmNarration.from_payload({"chapters": chapters(language)}, language=language)
        spoken = [part.text for part in film if part.chapter_id == "leg-17"]
        assert spoken[0] == line
        assert frame_spoken_film(line, language) == line


def test_film_narration_speaks_the_framed_lines(tmp_path: Path) -> None:
    document = {
        "lang": "en",
        "chapters": [
            {
                "id": "leg-0",
                "text": (
                    "The expedition left on May 15, 2026. "
                    "The leg is 1819 miles. "
                    "Today, the boat is in La Rochelle."
                ),
            }
        ],
    }
    path = tmp_path / "film_chapters.en.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    lines = [line.text for line in FilmNarration.load(path, language="en")]
    assert lines[0] == "The expedition left on May 15, 2026 in the virtual simulation."
    assert lines[1] == "The leg is 1819 nautical miles."
    assert lines[2] == "In the 2026 virtual simulation, the boat is in La Rochelle."
