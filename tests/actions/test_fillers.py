"""EN/FR filler rotation, the latency threshold, and the ban on numbers."""

import re
import unicodedata

import pytest

from voice_ai.actions import DEFAULT_FILLER_THRESHOLD_S, FILLER_LINES, FillerLineProvider

# Spoken number words. A filler must not invent a figure by spelling it.
_NUMBER_WORDS = {
    "en": (
        "zero",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "thirteen",
        "fourteen",
        "fifteen",
        "sixteen",
        "seventeen",
        "eighteen",
        "nineteen",
        "twenty",
        "thirty",
        "forty",
        "fifty",
        "sixty",
        "seventy",
        "eighty",
        "ninety",
        "hundred",
        "thousand",
        "million",
        "first",
        "second",
        "third",
        "once",
        "twice",
        "half",
        "quarter",
    ),
    "fr": (
        "zero",
        "un",
        "une",
        "deux",
        "trois",
        "quatre",
        "cinq",
        "six",
        "sept",
        "huit",
        "neuf",
        "dix",
        "onze",
        "douze",
        "treize",
        "quatorze",
        "quinze",
        "seize",
        "vingt",
        "trente",
        "quarante",
        "cinquante",
        "soixante",
        "cent",
        "mille",
        "premier",
        "premiere",
        "première",
        "second",
        "seconde",
        "moitie",
        "moitié",
        "quart",
        "demi",
    ),
}


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")


def test_filler_lines_have_no_digits_or_number_words():
    assert set(FILLER_LINES) == {"en", "fr"}
    for language, lines in FILLER_LINES.items():
        assert len(lines) >= 3
        folded_words = {_fold(word) for word in _NUMBER_WORDS[language]}
        for line in lines:
            assert line
            assert len(line) <= 90
            assert line.endswith(".")
            assert "\n" not in line
            assert not any(unicodedata.category(char) == "Nd" for char in line)
            assert re.search(r"\d", line) is None
            tokens = set(re.findall(r"[a-zà-ÿ]+", _fold(line)))
            overlap = tokens & folded_words
            assert not overlap, f"{language} filler contains a number word: {overlap}"
    assert any("captain" in line.casefold() for line in FILLER_LINES["en"])
    assert any("capitaine" in line.casefold() for line in FILLER_LINES["fr"])


def test_rotation_is_deterministic_and_languages_are_independent():
    provider = FillerLineProvider(threshold_s=0.5)
    again = FillerLineProvider(threshold_s=0.5)
    en_lines = [
        provider.line_for_latency(language="en", elapsed_s=0.51)
        for _ in range(len(FILLER_LINES["en"]) + 1)
    ]
    assert en_lines[0] == again.line_for_latency(language="en-US", elapsed_s=1)
    assert en_lines == [
        *FILLER_LINES["en"],
        FILLER_LINES["en"][0],
    ]
    # A French line does not consume the English cursor, and it starts at the first line.
    assert provider.line_for_latency(language="fr", elapsed_s=2) == FILLER_LINES["fr"][0]
    assert provider.line_for_latency(language="en", elapsed_s=2) == FILLER_LINES["en"][1]


def test_latency_at_or_below_the_threshold_does_not_speak_or_advance():
    provider = FillerLineProvider(threshold_s=2)
    assert provider.threshold_s == 2
    assert provider.line_for_latency(language="fr", elapsed_s=2) is None
    assert provider.line_for_latency(language="fr_FR", elapsed_s=0) is None
    spoken = provider.line_for_latency(language="fr", elapsed_s=2.01)
    assert spoken == FILLER_LINES["fr"][0]
    # The silent calls above did not advance the cursor, so the next line is the second.
    assert provider.line_for_latency(language="fr", elapsed_s=3) == FILLER_LINES["fr"][1]


def test_threshold_is_configurable_and_invalid_latency_is_rejected():
    assert DEFAULT_FILLER_THRESHOLD_S == 1.0
    provider = FillerLineProvider()
    assert provider.line_for_latency(language="en", elapsed_s=1) is None
    assert provider.line_for_latency(language="en", elapsed_s=1.01) == FILLER_LINES["en"][0]
    with pytest.raises(ValueError):
        FillerLineProvider(threshold_s=-0.1)
    with pytest.raises(ValueError):
        provider.line_for_latency(language="en", elapsed_s=float("nan"))
    with pytest.raises(TypeError):
        provider.line_for_latency(language="en", elapsed_s=True)  # type: ignore[arg-type]
