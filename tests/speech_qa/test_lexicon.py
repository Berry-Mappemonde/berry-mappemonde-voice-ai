"""Pronunciation lexicon lookup and Eleven v4 rule rows."""

from __future__ import annotations

from voice_ai.speech_qa import (
    LEXICON,
    apply_pronunciation,
    lookup_pronunciation,
    pronunciation_rules,
)

_REQUIRED = (
    "Berry-Mappemonde",
    "escale",
    "Brest",
    "Ushuaia",
    "Cap Horn",
    "Azores",
    "Açores",
    "La Rochelle",
)


def test_required_names_exist_in_both_languages() -> None:
    for language in ("en", "fr"):
        for grapheme in _REQUIRED:
            hint = lookup_pronunciation(grapheme, language)
            assert hint is not None
            assert hint.language == language
            assert hint.alphabet == "ipa"
            assert hint.ipa.startswith("/") and hint.ipa.endswith("/")
            assert not any(character.isdigit() for character in hint.alias)
            assert "<" not in hint.alias
            assert "/" not in hint.alias


def test_lookup_ignores_case_hyphens_and_punctuation() -> None:
    assert lookup_pronunciation("  Ushuaia, ", "en").alias == "Oo-swah-ya"
    assert lookup_pronunciation("USHUAIA", "fr").alias == "Ouchouaïa"
    assert lookup_pronunciation("AÇORES", "en").alias == "Azores"
    assert lookup_pronunciation("açores", "fr").grapheme == "Açores"
    assert lookup_pronunciation("Berry Mappemonde", "en").alias == "Berry Map-monde"
    assert lookup_pronunciation("Berry–Mappemonde", "fr").alias == "Berry Mappemonde"
    assert lookup_pronunciation("la   rochelle", "en").alias == "La Roh-shell"
    assert lookup_pronunciation("cap horn", "fr").ipa == "/kap ɔʁn/"
    assert lookup_pronunciation("Ajaccio", "fr") is None
    assert lookup_pronunciation("Cape Horn", "en") is None
    assert lookup_pronunciation("Oo-swah-ya", "en") is None


def test_apply_is_deterministic_and_keeps_digits() -> None:
    text = "Call Ushuaia, then 12 nm to Cap Horn and escales at Brest."
    first = apply_pronunciation(text, "en")
    second = apply_pronunciation(first, "en")
    assert first == second
    assert "Oo-swah-ya" in first
    assert "Cape Horn" in first
    assert "ess-kal" in first
    assert "12" in first
    assert apply_pronunciation("ESCALES", "fr") == "ESCALES"


def test_rules_are_offline_eleven_v4_rows() -> None:
    rows = pronunciation_rules()
    assert len(LEXICON) == 18
    assert len(rows) == 36
    assert {row["type"] for row in rows} == {"alias", "phoneme"}
    assert {row["model"] for row in rows} == {"eleven_v4"}
    english = pronunciation_rules("en-US")
    assert len(english) == 18
    assert all(row["language"] == "en" for row in english)
    blob = " ".join(str(value) for row in rows for value in row.values())
    assert "http" not in blob
    assert "<phoneme" not in blob
