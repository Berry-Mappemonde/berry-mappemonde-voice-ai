"""Maritime glossary transforms. Numbers are copied, not recalculated."""

from __future__ import annotations

import re

import pytest

from voice_ai.voice import apply_maritime_glossary
from voice_ai.voice.glossary import STT_HINTS, stt_hints

_NUMBERS = re.compile(r"[+-]?\d+(?:[.,]\d+)?")

_CASES = (
    (
        "en",
        "Berry-Mappemonde left La Rochelle for Mayotte, then Mata-Utu and Nouméa.",
        "Berry Map-uh-mond left Lah Roh-shell for Mah-yot, then Mah-tah Oo-too and Noo-may-ah.",
    ),
    (
        "fr",
        "Berry-Mappemonde a quitté La Rochelle pour Mayotte, puis Mata-Utu et Nouméa.",
        "Bé-ri Mappemonde a quitté La Ro-chelle pour Ma-yotte, puis Ma-ta Ou-tou et Nou-mé-a.",
    ),
    (
        "en",
        "38747 nm at 7.5 knots, Beaufort 6, near 46°09'N 1°09'W.",
        (
            "38747 nautical miles at 7.5 knots, Beaufort force 6, "
            "near 46 degrees 09 minutes north 1 degree 09 minutes west."
        ),
    ),
    (
        "fr",
        "38747 nm à 7,5 kn, BF 6, près de 12°45.5'S 45°16'E.",
        (
            "38747 milles nautiques à 7,5 nœuds, force 6 Beaufort, "
            "près de 12 degrés 45.5 minutes sud 45 degrés 16 minutes est."
        ),
    ),
    (
        "en",
        'Call 2027: 38747 nmi, 12.0 kt, Bft 4, 46°09\'30.5"N 001°09\'02"W, Noumea.',
        (
            "Call 2027: 38747 nautical miles, 12.0 knots, Beaufort force 4, "
            "46 degrees 09 minutes 30.5 seconds north "
            "001 degrees 09 minutes 02 seconds west, "
            "Noo-may-ah."
        ),
    ),
    (
        "en",
        "1 nm, 1 kn, 1° N, Beaufort scale",
        "1 nautical mile, 1 knot, 1 degree north, Beaufort scale",
    ),
    (
        "fr",
        "1 nm, 1 kn, 1° N, Beaufort scale",
        "1 mille nautique, 1 nœud, 1 degré nord, échelle de Beaufort",
    ),
    (
        "en",
        "46.1581° N, 1.1514° W",
        "46.1581 degrees north, 1.1514 degrees west",
    ),
    (
        "fr",
        "berry mappemonde, la rochelle, mata utu, noumea, mayotte",
        "Bé-ri Mappemonde, La Ro-chelle, Ma-ta Ou-tou, Nou-mé-a, Ma-yotte",
    ),
    (
        "en-US",
        "12 kts and 3 nautical miles, force 5 Beaufort, BF. 2",
        "12 knots and 3 nautical miles, Beaufort force 5, Beaufort force 2",
    ),
    (
        "fr-FR",
        "12 knots et 3 milles nautiques, Beaufort force 5",
        "12 nœuds et 3 milles nautiques, force 5 Beaufort",
    ),
    (
        "en",
        "The crew is 6. Departure year 2027. Route 38747.",
        "The crew is 6. Departure year 2027. Route 38747.",
    ),
    (
        "en",
        "-12.5° S and 12 known nmoles near XBerry-Mappemonde",
        "-12.5 degrees south and 12 known nmoles near XBerry-Mappemonde",
    ),
)


@pytest.mark.parametrize(("lang", "text", "expected"), _CASES)
def test_maritime_glossary_rewrites_pronunciation(lang: str, text: str, expected: str):
    assert apply_maritime_glossary(text, lang) == expected


@pytest.mark.parametrize(("lang", "text", "expected"), _CASES)
def test_glossary_is_idempotent_and_keeps_every_number(lang: str, text: str, expected: str):
    spoken = apply_maritime_glossary(text, lang)
    assert apply_maritime_glossary(spoken, lang) == spoken
    assert _NUMBERS.findall(text) == _NUMBERS.findall(expected)
    assert _NUMBERS.findall(text) == _NUMBERS.findall(spoken)


def test_hints_list_the_place_names_without_changing_them():
    hints = stt_hints()
    for name in ("Berry-Mappemonde", "La Rochelle", "Mayotte", "Mata-Utu", "Nouméa"):
        assert name in hints


def test_hints_hold_the_words_callers_were_not_heard_saying():
    for words in ("escale", "oubliez-moi", "forget me"):
        assert words in STT_HINTS


def test_hints_stay_inside_the_provider_limits():
    """Over 500 tokens, Deepgram refuses the stream and the Captain hears nothing.

    A token is at least one byte, so fewer than 500 bytes is always under it.
    Twilio gives no limit for Conversation Relay. Its speech page for <Gather>
    gives 500 entries of 100 characters, separated by commas.
    https://developers.deepgram.com/docs/keyterm
    https://www.twilio.com/docs/voice/twiml/gather#hints
    """
    assert len(stt_hints().encode()) < 500
    assert len(set(STT_HINTS)) == len(STT_HINTS) <= 50
    for hint in STT_HINTS:
        assert hint == hint.strip()
        assert 0 < len(hint) <= 100
        assert "," not in hint


@pytest.mark.parametrize("lang", ["", "es", "english", "de-DE"])
def test_unknown_language_is_rejected(lang: str):
    with pytest.raises(ValueError, match="en or fr"):
        apply_maritime_glossary("Mayotte", lang)


def test_non_strings_are_rejected():
    with pytest.raises(TypeError):
        apply_maritime_glossary(None, "en")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        apply_maritime_glossary("Mayotte", None)  # type: ignore[arg-type]
