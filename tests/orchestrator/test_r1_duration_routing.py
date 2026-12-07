"""Requested narration length from French and English caller utterances.

The parser is a closed phrase list. It does not call a model or open a socket,
and it does not change the Track 1 tool choice.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from voice_ai.orchestrator.routing import (
    SHORT_VERSION_MINUTES,
    RequestedDuration,
    normalize_utterance,
    requested_duration,
    select_tool,
    unavailable_topic,
    wants_handoff,
    wants_narration,
    wants_public_link,
)

ROOT = Path(__file__).resolve().parents[2]
ROUTING = ROOT / "voice_ai" / "orchestrator" / "routing.py"


@pytest.mark.parametrize(
    ("utterance", "minutes", "language", "phrase"),
    [
        ("en 2 minutes", 2, "fr", "en 2 minutes"),
        ("en 3 minutes", 3, "fr", "en 3 minutes"),
        ("en 5 minutes", 5, "fr", "en 5 minutes"),
        ("en 10 minutes", 10, "fr", "en 10 minutes"),
        ("En 5 minutes !", 5, "fr", "en 5 minutes"),
        ("in 2 minutes", 2, "en", "in 2 minutes"),
        ("in 3 minutes", 3, "en", "in 3 minutes"),
        ("in 5 minutes", 5, "en", "in 5 minutes"),
        ("in 10 minutes", 10, "en", "in 10 minutes"),
        ("IN 5 MINUTES", 5, "en", "in 5 minutes"),
        ("2 min", 2, None, "2 min"),
        ("5mn", 5, "fr", "5mn"),
        ("5MN", 5, "fr", "5mn"),
        ("5 mn", 5, "fr", "5 mn"),
        ("dix minutes", 10, "fr", "dix minutes"),
        ("trois minutes", 3, "fr", "trois minutes"),
        ("une minute", 1, "fr", "une minute"),
        ("quinze minutes", 15, "fr", "quinze minutes"),
        ("five minutes", 5, "en", "five minutes"),
        ("two minutes", 2, "en", "two minutes"),
        ("ten minutes", 10, "en", "ten minutes"),
        ("fifteen minutes", 15, "en", "fifteen minutes"),
        ("3-minute version", 3, "en", "3-minute version"),
        ("Ten-minute version", 10, "en", "ten-minute version"),
        ("a 5-minute version", 5, "en", "5-minute version"),
        ("3 minute version", 3, "en", "3 minute version"),
        ("version de dix minutes", 10, "fr", "dix minutes"),
        ("about 4 minutes", 4, "en", "about 4 minutes"),
        ("environ 8 minutes", 8, "fr", "environ 8 minutes"),
        ("Raconte-moi le voyage en 5 minutes.", 5, "fr", "en 5 minutes"),
        ("Tell me the voyage in five minutes.", 5, "en", "in five minutes"),
        ("en 2 minutes ou en 10 minutes", 10, "fr", "en 10 minutes"),
        ("next stop in 5 minutes", 5, "en", "in 5 minutes"),
    ],
)
def test_explicit_minutes(
    utterance: str,
    minutes: int,
    language: str | None,
    phrase: str,
) -> None:
    parsed = requested_duration(utterance)
    assert parsed.mode == "minutes"
    assert parsed.target_minutes == minutes
    assert parsed.target_seconds == minutes * 60
    assert parsed.language == language
    assert parsed.matched_phrase == phrase


@pytest.mark.parametrize(
    ("utterance", "language", "phrase"),
    [
        ("short version", "en", "short version"),
        ("version courte", "fr", "version courte"),
        ("quick summary", "en", "quick summary"),
        ("résumé rapide", "fr", "résumé rapide"),
        ("resume rapide", "fr", "resume rapide"),
        ("version brève", "fr", "version brève"),
        ("quick version", "en", "quick version"),
        ("VERSION COURTE", "fr", "version courte"),
        ("Quick summary, please.", "en", "quick summary"),
    ],
)
def test_short_versions_use_the_two_minute_bucket(
    utterance: str,
    language: str,
    phrase: str,
) -> None:
    parsed = requested_duration(utterance)
    assert SHORT_VERSION_MINUTES == 2
    assert parsed.mode == "minutes"
    assert parsed.target_minutes == SHORT_VERSION_MINUTES
    assert parsed.target_seconds == SHORT_VERSION_MINUTES * 60
    assert parsed.language == language
    assert parsed.matched_phrase == phrase


@pytest.mark.parametrize(
    ("utterance", "language", "phrase"),
    [
        ("intégral", "fr", "intégral"),
        ("integral", "fr", "integral"),
        ("en entier", "fr", "en entier"),
        ("version intégrale", "fr", "version intégrale"),
        ("version integrale", "fr", "version integrale"),
        ("tout le voyage", "fr", "tout le voyage"),
        ("Je veux l'intégrale.", "fr", "intégrale"),
        ("La version intégrale du voyage.", "fr", "version intégrale"),
        ("full story", "en", "full story"),
        ("complete story", "en", "complete story"),
        ("entire voyage", "en", "entire voyage"),
        ("whole trip", "en", "whole trip"),
        ("The full story.", "en", "the full story"),
        ("the entire voyage please", "en", "the entire voyage"),
    ],
)
def test_full_story_phrases(utterance: str, language: str, phrase: str) -> None:
    parsed = requested_duration(utterance)
    assert parsed.mode == "full"
    assert parsed.target_minutes is None
    assert parsed.target_seconds is None
    assert parsed.language == language
    assert parsed.matched_phrase == phrase


@pytest.mark.parametrize(
    "utterance",
    [
        "",
        "   ",
        "Raconte le voyage.",
        "Tell me the voyage.",
        "Where is the boat?",
        "38747 milles nautiques",
        "how long is the route",
        "Il a entièrement raison.",
        "Il a intégralement raison.",
        "Humanity is watching.",
        "Use a screwdriver on the hatch.",
        "wait a minute",
        "0 minutes",
        "100 minutes",
    ],
)
def test_utterances_without_a_length_stay_unspecified(utterance: str) -> None:
    parsed = requested_duration(utterance)
    assert parsed == RequestedDuration("unspecified")
    assert parsed.mode == "unspecified"
    assert parsed.target_minutes is None
    assert parsed.target_seconds is None
    assert parsed.matched_phrase is None
    assert parsed.language is None


def test_the_later_length_wins_when_the_caller_corrects() -> None:
    shortened = requested_duration("pas la version intégrale, la version courte")
    assert shortened.mode == "minutes"
    assert shortened.target_minutes == 2
    assert shortened.matched_phrase == "version courte"

    full = requested_duration("short version, no, the full story")
    assert full.mode == "full"
    assert full.matched_phrase == "the full story"

    corrected = requested_duration("en 5 minutes, version intégrale")
    assert corrected.mode == "full"
    assert corrected.matched_phrase == "version intégrale"


def test_duration_does_not_change_track1_routing() -> None:
    assert select_tool("Quelle est la position du bateau ?") == "get_boat_position_and_weather"
    assert select_tool("Quelle est l'escale suivante ?") == "get_next_stops"
    assert select_tool("Tell me about the voyage.") is None
    assert select_tool("Raconte-moi le voyage en 5 minutes.") is None
    assert select_tool("next stop in 5 minutes") == "get_next_stops"
    assert select_tool("Raconte le film en 5 minutes.") == "get_film_chapter_info"
    assert select_tool("how long is the route") == "get_expedition_facts"
    assert wants_narration("Raconte-moi le voyage.")
    assert wants_narration("Raconte le voyage.")
    assert wants_narration("Tell me the voyage.")
    assert wants_narration("Tell me about the voyage.")
    assert wants_narration("Captain, play the expedition film.")
    assert wants_narration("Raconte-moi le voyage en 5 minutes.")
    assert requested_duration("Raconte le voyage.").mode == "unspecified"
    assert wants_handoff("I need a human.") is True
    assert wants_handoff("Humanity is watching the voyage.") is False
    assert unavailable_topic("What is the ETA?")
    assert unavailable_topic("Where is the boat?") is False
    assert wants_public_link("Send me the link.")
    assert wants_public_link("Where is the boat?") is False


def test_normalizer_stays_stable() -> None:
    assert normalize_utterance("Raconte-moi le voyage.") == "raconte-moi le voyage"
    assert normalize_utterance("Où est le bateau ?") == "où est le bateau"


def test_requested_duration_is_frozen_and_rejects_bad_values() -> None:
    parsed = requested_duration("en 2 minutes")
    with pytest.raises(AttributeError):
        parsed.mode = "full"  # type: ignore[misc]
    with pytest.raises(TypeError):
        requested_duration(None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        RequestedDuration("minutes")
    with pytest.raises(ValueError):
        RequestedDuration("full", target_minutes=5, target_seconds=300)
    with pytest.raises(ValueError):
        RequestedDuration("later")  # type: ignore[arg-type]


def test_routing_module_stays_offline() -> None:
    tree = ast.parse(ROUTING.read_text(encoding="utf-8"))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
    assert set(modules) <= {"__future__", "re", "dataclasses", "typing"}
    assert all(not name.startswith("voice_ai") for name in modules)
    text = ROUTING.read_text(encoding="utf-8").lower()
    assert "http://" not in text
    assert "https://" not in text
    assert "naviguide.fr" not in text
    assert "blueintelligence.online" not in text
