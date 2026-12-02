"""Gemini counts as AI-generated; frozen film narration does not."""
import json
from pathlib import Path

import pytest

from voice_ai.naviguide.ai_transparency import (
    is_ai_generated_source as vendor_is_ai_generated_source,
)
from voice_ai.naviguide.ai_transparency import (
    text_is_ai_generated as vendor_text_is_ai_generated,
)
from voice_ai.naviguide.ai_transparency import (
    transparency_fields as vendor_transparency_fields,
)
from voice_ai.naviguide_ext import attach_ai_transparency
from voice_ai.naviguide_ext.transparency import (
    is_ai_generated_source,
    text_is_ai_generated,
    transparency_fields,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "naviguide"

_GEMINI_SOURCES = [
    "gemini",
    "GEMINI",
    "Gemini",
    "gemini-2.5-flash",
    "GEMINI-2.5-FLASH",
    "Gemini-2.5-Flash",
    "gemini-2.0-flash",
]
_FROZEN_FILM_SOURCES = [
    "film",
    "FILM",
    "narration",
    "film-narration",
    "frozen-film",
    "frozen-film-narration",
    "Film Narration",
]
_NON_AI_SOURCES = ["", None, "rules", "budget", "nemotron-super+local"]


@pytest.mark.parametrize("source", _GEMINI_SOURCES)
def test_gemini_sources_are_ai_generated(source: str):
    assert vendor_is_ai_generated_source(source) is False
    assert is_ai_generated_source(source) is True
    fields = transparency_fields(source)
    assert fields["ai_generated"] is True
    assert fields["ai_model"] == source
    assert fields["model"] == source


@pytest.mark.parametrize(
    "source",
    ["claude", "nemotron-ultra", "openrouter", "cache", "nvidia-nim"],
)
def test_upstream_model_sources_stay_ai_generated(source: str):
    assert is_ai_generated_source(source) is True
    assert transparency_fields(source) == vendor_transparency_fields(source)


@pytest.mark.parametrize("source", _NON_AI_SOURCES)
def test_non_ai_sources_stay_false(source):
    assert is_ai_generated_source(source) is False
    assert transparency_fields(source) == {"ai_generated": False}
    assert transparency_fields(source) == vendor_transparency_fields(source)


@pytest.mark.parametrize("source", _FROZEN_FILM_SOURCES)
def test_frozen_film_narration_sources_are_not_ai(source: str):
    assert is_ai_generated_source(source) is False
    turn = {
        "role": "captain",
        "text": "Le 4 juin, départ vers Fort-de-France.",
        "source": source,
    }
    original = dict(turn)
    out = attach_ai_transparency(turn)
    assert turn == original
    assert out["ai_generated"] is False
    assert out["ai_source"] == source
    assert out["ai_model"] is None
    assert out["text"] == turn["text"]


def test_frozen_film_fixture_provenance_is_not_a_live_generation():
    film = json.loads(
        (FIXTURES / "film_integral_written_2026-10-29.json").read_text(encoding="utf-8")
    )
    provenance = film["_source"]
    assert vendor_is_ai_generated_source(provenance) is True
    assert is_ai_generated_source(provenance) is False
    chapter = film["fr"]["chapters"][0]
    turn = {
        "role": "captain",
        "text": chapter["text"],
        "source": provenance,
        "chapter_id": chapter["id"],
    }
    original = dict(turn)
    out = attach_ai_transparency(turn)
    assert turn == original
    assert out["ai_generated"] is False
    assert out["ai_source"] == provenance
    assert out["ai_model"] is None
    assert out["chapter_id"] == chapter["id"]
    assert out["text"] == chapter["text"]


def test_gemini_turn_fields_and_distinct_model_id():
    turn = {
        "role": "captain",
        "text": "The next stop is Fort-de-France.",
        "source": "gemini",
        "model": "gemini-2.5-flash",
    }
    original = dict(turn)
    out = attach_ai_transparency(turn)
    assert turn == original
    assert out["ai_generated"] is True
    assert out["ai_source"] == "gemini"
    assert out["ai_model"] == "gemini-2.5-flash"
    assert out["role"] == "captain"
    assert "model" in out and out["model"] == "gemini-2.5-flash"

    flash = attach_ai_transparency({
        "text": "Ready when you are.",
        "source": "gemini-2.5-flash",
    })
    assert flash["ai_generated"] is True
    assert flash["ai_source"] == "gemini-2.5-flash"
    assert flash["ai_model"] == "gemini-2.5-flash"


def test_local_gemini_and_empty_text_are_not_generated():
    assert is_ai_generated_source("gemini-2.5-flash+local") is False
    assert is_ai_generated_source("gemini+local") is False
    local = {
        "text": "Phrase locale.",
        "source": "gemini-2.5-flash",
        "engine": "gemini-2.5-flash+local",
    }
    assert text_is_ai_generated(local) is False
    assert attach_ai_transparency(local)["ai_generated"] is False
    assert text_is_ai_generated({"text": "  ", "source": "gemini"}) is False
    assert text_is_ai_generated({"text": None, "source": "gemini-2.5-flash"}) is False


def test_cached_gemini_keeps_the_inner_model():
    payload = {
        "text": "Cached line.",
        "source": "cache",
        "engine": "cache:gemini-2.5-flash",
    }
    assert vendor_text_is_ai_generated(payload) is False
    assert text_is_ai_generated(payload) is True
    out = attach_ai_transparency(payload)
    assert out["ai_generated"] is True
    assert out["ai_source"] == "cache"
    assert out["ai_model"] == "gemini-2.5-flash"


def test_upstream_payloads_match_the_vendored_helper():
    samples = [
        {"text": "Hi", "source": "nemotron-ultra"},
        {"text": "Hi", "source": "rules"},
        {"text": "Stay.", "source": "openrouter", "model": "gpt-4o-mini"},
        {"text": "x", "source": "cache", "engine": "cache:nemotron-super"},
        {"text": "x", "source": "cache", "engine": "cache:rules"},
        {"answer": "Stay at the quay.", "source": "claude"},
        {"text": "", "source": "nemotron-super"},
        {"text": "Phrase locale.", "source": "nemotron-super", "engine": "nemotron-super+local"},
    ]
    for payload in samples:
        assert text_is_ai_generated(payload) is vendor_text_is_ai_generated(payload)
    assert transparency_fields("cache", "cache:nemotron-super") == vendor_transparency_fields(
        "cache", "cache:nemotron-super"
    )
    assert transparency_fields("rules", "cache:rules") == vendor_transparency_fields(
        "rules", "cache:rules"
    )


def test_attach_uses_answer_or_content_and_ignores_non_dicts():
    answer = attach_ai_transparency({"answer": "Holding the quay.", "source": "gemini-2.5-flash"})
    assert answer["ai_generated"] is True
    assert answer["ai_model"] == "gemini-2.5-flash"
    content = attach_ai_transparency({"content": "Holding the quay.", "model": "gemini"})
    assert content["ai_generated"] is True
    assert content["ai_source"] == "gemini"
    assert content["ai_model"] == "gemini"
    blank = attach_ai_transparency({"content": "  ", "source": "gemini"})
    assert blank["ai_generated"] is False
    assert blank["ai_model"] is None
    assert attach_ai_transparency(None) == {}


def test_unrelated_names_are_not_gemini():
    for source in ("geminiai", "google-gemini", "not-gemini", "gemini_flash"):
        assert is_ai_generated_source(source) is False
