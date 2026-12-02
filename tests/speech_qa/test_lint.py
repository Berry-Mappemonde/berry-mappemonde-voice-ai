"""EN and FR lint, sanitizing, numbers, and the turn budget."""

from __future__ import annotations

import pytest

from voice_ai.speech_qa import (
    SpeechQualityLinter,
    number_tokens,
    sanitize_for_tts,
)


def _subsequence(source: str, output: str) -> None:
    remaining = list(number_tokens(source))
    for token in number_tokens(output):
        assert token in remaining, token
        remaining = remaining[remaining.index(token) + 1 :]


def test_markdown_links_and_urls_become_plain_speech() -> None:
    text = "**Cap Horn** is `near` the [Azores](https://example.com/path)."
    lint = SpeechQualityLinter().lint(text, "en")
    codes = {issue.code for issue in lint.issues}
    assert codes == {"markdown", "url"}
    assert all(issue.message in {"raw markdown", "raw URL"} for issue in lint.issues)
    assert "example.com" not in " ".join(issue.message for issue in lint.issues)
    out = sanitize_for_tts(text, "en")
    assert out == "Cape Horn is near the Azores."
    assert sanitize_for_tts(out, "en") == out
    assert "http" not in out
    assert "/" not in out
    assert "<" not in out


def test_heading_list_and_code_keep_numbers() -> None:
    text = "# Weather\n1. Leave Brest.\n`5153` **nm**"
    out = sanitize_for_tts(text, "en")
    assert out == "Weather 1 Leave Brest. 5153 nautical miles."
    assert number_tokens(out) == ("1", "5153")
    assert _subsequence(text, out) is None


def test_url_digits_are_removed_and_spoken_digits_stay() -> None:
    text = "Leg 5153 nm. See https://example.com/99. Wind 12 kn."
    out = sanitize_for_tts(text, "en")
    assert out == "Leg 5153 nautical miles. See. Wind 12 knots."
    assert number_tokens(out) == ("5153", "12")
    assert "99" not in out
    _subsequence(text, out)
    assert SpeechQualityLinter().lint(out, "en").ok


def test_english_units_and_singular() -> None:
    text = "Wind 1 kn, then 12 KN, sea 1 NM and 2 nm, air 18°C and -3°F. Bare NM."
    out = sanitize_for_tts(text, "en-US")
    assert out == (
        "Wind 1 knot, then 12 knots, sea 1 nautical mile and 2 nautical miles, "
        "air 18 degrees Celsius and -3 degrees Fahrenheit. Bare nautical miles."
    )
    assert number_tokens(out) == number_tokens(text)
    assert "unknown" in sanitize_for_tts("The unknown boat stays.", "en")


def test_french_units_and_singular() -> None:
    text = "Vent 1 kn, puis 12 kts, mer 1 nm et 2 NM, air 1°C et 18 °F."
    out = sanitize_for_tts(text, "fr_FR")
    assert out == (
        "Vent 1 nœud, puis 12 nœuds, mer 1 mille nautique et 2 milles nautiques, "
        "air 1 degré Celsius et 18 degrés Fahrenheit."
    )
    assert number_tokens(out) == ("1", "12", "1", "2", "1", "18")


def test_grouped_decimals_and_ordinals_are_not_rewritten() -> None:
    text = "Arrivée le 1er juin, 1 819 milles, puis 5,153 et 12,5 kn et -3°C."
    out = sanitize_for_tts(text, "fr")
    assert "1er" in out
    assert "1 819" in out
    assert "5,153" in out
    assert "12,5 nœuds" in out
    assert "-3 degrés Celsius" in out
    assert "1819" not in out
    assert "12.5" not in out
    assert number_tokens(out) == ("1", "1 819", "5,153", "12,5", "-3")
    assert sanitize_for_tts(out, "fr") == out


def test_names_are_aliased_without_touching_figures() -> None:
    english = (
        "Berry-Mappemonde left La Rochelle for Ushuaia, Cap Horn, the Azores "
        "and Açores, with an escale at Brest after 1 819 nm at 12 kn and 18°C."
    )
    spoken = sanitize_for_tts(english, "en")
    assert "Berry Map-monde" in spoken
    assert "La Roh-shell" in spoken
    assert "Oo-swah-ya" in spoken
    assert "Cape Horn" in spoken
    assert "ess-kal" in spoken
    assert "1 819" in spoken
    assert "12 knots" in spoken
    assert "18 degrees Celsius" in spoken
    assert number_tokens(spoken) == ("1 819", "12", "18")
    assert "/" not in spoken

    french = (
        "Berry–Mappemonde quitte La Rochelle pour Ushuaia, le Cap Horn et les Açores. "
        "Escale à Brest. 1 819 milles, 12 kn, 18°C."
    )
    fr = sanitize_for_tts(french, "fr")
    assert "Berry Mappemonde" in fr
    assert "Ouchouaïa" in fr
    assert "Cap Orne" in fr
    assert "Açores" in fr
    assert "Escale à Brest" in fr
    assert "La Rochelle" in fr
    assert number_tokens(fr) == ("1 819", "12", "18")
    assert sanitize_for_tts(fr, "fr") == fr


def test_turn_budget_drops_whole_numeric_tokens() -> None:
    assert sanitize_for_tts("Alpha 5153. Beta 12. Gamma 7.", "en", max_words=2) == "Alpha 5153."
    assert sanitize_for_tts("Wind is 12 kn today.", "en", max_words=3) == "Wind is 12."
    assert sanitize_for_tts("Wind is 12 kn today.", "en", max_words=2) == "Wind is."
    trimmed = sanitize_for_tts("Wind 12 kn today, then 4 kn more.", "en", max_words=4)
    assert trimmed == "Wind 12 knots today."
    assert "4" not in trimmed
    assert sanitize_for_tts("1 819 milles", "fr", max_words=1, max_chars=400) == ""
    assert sanitize_for_tts("1 819 milles", "fr", max_words=2, max_chars=400) == "1 819."
    assert sanitize_for_tts("5153", "en", max_chars=3, max_words=10) == ""
    long = ("word " * 200) + "5153 nm"
    shortened = sanitize_for_tts(long, "en", max_words=10, max_chars=80)
    assert shortened == "word word word word word word word word word word."
    assert "5153" not in shortened
    assert SpeechQualityLinter(max_words=10, max_chars=80).lint(shortened, "en").ok


def test_length_issue_uses_the_configured_budget() -> None:
    text = "one two three"
    lint = SpeechQualityLinter(max_words=2, max_chars=400).lint(text, "en")
    assert [issue.code for issue in lint.issues] == ["length"]
    assert lint.word_count == 3
    assert lint.ok is False
    assert SpeechQualityLinter().lint("  ", "en").ok is True
    assert sanitize_for_tts("   ", "fr") == ""


def test_rejects_bad_inputs() -> None:
    with pytest.raises(TypeError):
        sanitize_for_tts(None, "en")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        sanitize_for_tts("Hello.", "de")
    with pytest.raises(ValueError):
        SpeechQualityLinter(max_words=0)
    with pytest.raises(ValueError):
        sanitize_for_tts("Hello.", "en", max_chars=True)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        number_tokens(12)  # type: ignore[arg-type]
