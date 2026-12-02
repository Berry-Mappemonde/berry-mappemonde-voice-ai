"""Tests for the Captain's spoken-text guard (vendor/naviguide/spoken_guard.py)."""
import json
from pathlib import Path

from voice_ai.naviguide.spoken_guard import (
    expand_spoken_units,
    filter_numbers,
    spelled_numbers_to_digits,
    split_short_sentences,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "naviguide"


def test_invented_numbers_are_dropped():
    facts = {"leg": "Ajaccio -> Fort-de-France", "distanceNm": 5153}
    text = "We sailed 5153 miles to Martinique. We saw 42 dolphins."
    out, dropped = filter_numbers(text, facts)
    assert out == "We sailed 5153 miles to Martinique."
    assert dropped == 1


def test_spelled_numbers_are_checked_too():
    assert spelled_numbers_to_digits("cent soixante-dix-sept milles") == "177 milles"
    out, dropped = filter_numbers("Nous avons fait cent soixante-dix-sept milles.", {"nm": 120}, spelled=True)
    assert out == "" and dropped == 1


def test_units_are_spoken():
    assert expand_spoken_units("12 nm to go", "en") == "12 nautical miles to go"
    assert expand_spoken_units("12 nm", "fr") == "12 milles nautiques"


def test_short_sentences_keep_whole_sentences():
    out = split_short_sentences("Short one. " + "word " * 50, max_len=60)
    assert out.startswith("Short one.")


def test_film_fixture_contract():
    film = json.loads((FIXTURES / "film_150_raw_2026-10-29.json").read_text(encoding="utf-8"))
    assert film["chapters"], "film fixture must have chapters"
    for ch in film["chapters"]:
        assert {"id", "tA", "tB", "text"} <= set(ch)
        # Every chapter text passes the number guard against itself plus its metadata.
        _kept, dropped = filter_numbers(ch["text"], ch)
        assert dropped == 0, ch["id"]
