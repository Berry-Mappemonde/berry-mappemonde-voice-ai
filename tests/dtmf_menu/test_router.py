"""DTMF menu keys, both languages, and redacted multi-digit refusals."""

from __future__ import annotations

import logging

import pytest

from voice_ai.dtmf_menu.facts import (
    CREW_COUNT,
    DEPARTURE_DATE,
    DEPARTURE_EN,
    DEPARTURE_FR,
    FILM_CHAPTER,
    FILM_FRAMING_EN,
    FILM_FRAMING_FR,
    ROUTE_DISPLAY_EN,
    ROUTE_DISPLAY_FR,
    ROUTE_NM,
)
from voice_ai.dtmf_menu.redact import redact_text
from voice_ai.dtmf_menu.router import (
    ACTION_BRIEFING,
    ACTION_FILM,
    ACTION_HANDOFF,
    ACTION_REFUSED,
    ACTION_STOPS,
    MENU,
    REASON_INVALID,
    REASON_MULTI_DIGIT,
    DtmfMenuRouter,
)

KEYS = (
    ("1", ACTION_BRIEFING),
    ("2", ACTION_FILM),
    ("3", ACTION_STOPS),
    ("0", ACTION_HANDOFF),
)


def _blobs(route) -> str:
    payload = route.to_json()
    return "\n".join(
        (payload, route.to_markdown() if hasattr(route, "to_markdown") else "", repr(route))
    )


def test_menu_order_is_briefing_film_stops_handoff() -> None:
    assert MENU == KEYS
    assert [key for key, _action in MENU] == ["1", "2", "3", "0"]


@pytest.mark.parametrize("language", ["en", "fr"])
@pytest.mark.parametrize(("key", "action"), KEYS)
def test_each_menu_key_routes_in_english_and_french(language: str, key: str, action: str) -> None:
    route = DtmfMenuRouter().route(key, language=language)
    assert route.accepted is True
    assert route.key == key
    assert route.action == action
    assert route.language == language
    assert route.refusal is None
    assert route.prompt_en
    assert route.prompt_fr
    assert route.prompt_en != route.prompt_fr
    assert route.spoken == (route.prompt_en if language == "en" else route.prompt_fr)
    assert redact_text(route.prompt_en) == route.prompt_en
    assert redact_text(route.prompt_fr) == route.prompt_fr
    again = DtmfMenuRouter().route(key, language=language)
    assert again.to_dict() == route.to_dict()


@pytest.mark.parametrize("language", ["en", "fr", "en-US", "fr_FR", "EN", "Fr"])
def test_language_aliases_and_briefing_facts(language: str) -> None:
    route = DtmfMenuRouter().route("1", language=language)
    assert route.language == ("fr" if language.lower().startswith("fr") else "en")
    assert route.facts is not None
    assert route.facts["departure_date"] == DEPARTURE_DATE == "2027-05-15"
    assert route.facts["departure_spoken_en"] == DEPARTURE_EN
    assert "from 15 May 2027, once the boat is financed." in DEPARTURE_EN
    assert route.facts["departure_spoken_fr"] == DEPARTURE_FR
    assert "à partir du 15 mai 2027, lorsque le bateau sera financé." in DEPARTURE_FR
    assert route.facts["route_nm"] == ROUTE_NM == 38747
    assert route.facts["route_nm_display_en"] == ROUTE_DISPLAY_EN == "38,747"
    assert route.facts["route_nm_display_fr"] == ROUTE_DISPLAY_FR == "38 747"
    assert route.facts["crew_count"] == CREW_COUNT == 6
    assert route.facts["film_year"] == 2026
    assert route.facts["film_framing"] == FILM_FRAMING_EN
    assert DEPARTURE_DATE not in route.prompt_en
    assert DEPARTURE_DATE not in route.prompt_fr
    assert DEPARTURE_EN in route.prompt_en
    assert DEPARTURE_FR in route.prompt_fr
    assert str(ROUTE_NM) in route.prompt_en
    assert str(ROUTE_NM) in route.prompt_fr
    assert ROUTE_DISPLAY_EN in route.prompt_en
    assert ROUTE_DISPLAY_FR in route.prompt_fr
    assert FILM_FRAMING_EN in route.prompt_en
    assert FILM_FRAMING_FR in route.prompt_fr
    assert "The crew is 6." in route.prompt_en
    assert "6 personnes" in route.prompt_fr
    assert route.handoff_requested is False
    assert route.film_chapter is None
    assert route.stops == ()


def test_film_key_is_the_2026_virtual_simulation() -> None:
    route = DtmfMenuRouter().route("2", language="en")
    assert route.film_chapter == FILM_CHAPTER == "leg-0"
    assert route.facts is None
    assert "2026 virtual simulation" in route.prompt_en
    assert "not the live voyage" in route.prompt_en
    assert DEPARTURE_EN in route.prompt_en
    assert DEPARTURE_FR in route.prompt_fr
    assert "simulation virtuelle de 2026" in route.prompt_fr
    assert "pas le voyage réel" in route.prompt_fr
    assert "Today, the boat is" not in route.prompt_en
    assert "Aujourd'hui, le bateau est" not in route.prompt_fr
    assert route.spoken.startswith("Film narration.")


def test_stops_key_names_the_first_calls() -> None:
    route = DtmfMenuRouter().route("3", language="fr")
    assert route.stops == ("la-rochelle", "ajaccio", "fort-de-france")
    assert "Departure from La Rochelle is envisaged" in route.prompt_en
    assert "once the boat is financed" in route.prompt_en
    assert "Ajaccio" in route.prompt_en
    assert "Fort-de-France" in route.prompt_en
    assert "Le départ de La Rochelle est envisagé" in route.prompt_fr
    assert "lorsque le bateau sera financé" in route.prompt_fr
    assert "Ajaccio" in route.prompt_fr
    assert "Fort-de-France" in route.prompt_fr
    assert route.language == "fr"
    assert route.spoken == route.prompt_fr
    assert route.handoff_requested is False


def test_zero_requests_crew_handoff() -> None:
    route = DtmfMenuRouter().route("0")
    assert route.action == ACTION_HANDOFF
    assert route.handoff_requested is True
    assert "Crew handoff." in route.prompt_en
    assert "does not move money by phone" in route.prompt_en
    assert "Passage à l'équipage." in route.prompt_fr
    assert "ne déplace pas d'argent" in route.prompt_fr
    assert route.facts is None
    assert route.stops == ()


@pytest.mark.parametrize(
    "wrapped",
    [" 1", "1 ", "\n1\t", " 2\r", "\t0", "3\n"],
)
def test_outer_whitespace_still_selects_the_menu_key(wrapped: str) -> None:
    route = DtmfMenuRouter().route(wrapped)
    assert route.accepted is True
    assert route.key == wrapped.strip()


@pytest.mark.parametrize(
    "digits",
    ["4", "5", "6", "7", "8", "9", "*", "#", "", "   ", "a", "1a", "1-", "w"],
)
def test_invalid_key_is_refused_without_echoing_it(digits: str) -> None:
    route = DtmfMenuRouter().route(digits, language="en")
    assert route.accepted is False
    assert route.key is None
    assert route.action == ACTION_REFUSED
    assert route.refusal is not None
    assert route.refusal.reason == REASON_INVALID
    assert route.handoff_requested is False
    assert route.facts is None
    blob = route.to_json() + repr(route)
    token = digits.strip()
    if token and (len(token) > 1 or token in "456789*#"):
        assert token not in blob
    assert "Press 1, 2, 3, or 0." in route.spoken


@pytest.mark.parametrize(
    ("digits", "count"),
    [
        ("99", 2),
        ("999", 3),
        ("9" * 4, 4),
        ("8" * 6, 6),
        ("7" * 13, 13),
        ("9" * 16, 16),
        ("6" * 19, 19),
        (" ".join("8" * 4 for _ in range(4)), 16),
        ("-".join("7" * 4 for _ in range(4)), 16),
        (".".join("6" * 4 for _ in range(4)), 16),
        ("9" * 4 + " " + "8" * 4 + "-" + "7" * 4 + " " + "6" * 4, 16),
        ("+33612345678", 11),
        ("+1 202 555 0147", 11),
        ("(415) 555-0134", 10),
        ("06 12 34 56 78", 10),
        ("2027", 4),
        ("38747", 5),
        ("2027-05-15", 8),
        ("1 2", 2),
        ("12", 2),
        ("0123", 4),
    ],
)
def test_multi_digit_sequences_are_rejected_without_storing_digits(
    digits: str,
    count: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    router = DtmfMenuRouter()
    with caplog.at_level(logging.INFO, logger="voice_ai.dtmf_menu"):
        route = router.route(digits, language="fr")
    assert route.accepted is False
    assert route.key is None
    assert route.action == ACTION_REFUSED
    assert route.refusal is not None
    assert route.refusal.reason == REASON_MULTI_DIGIT
    assert route.refusal.digit_count == count
    assert route.refusal.to_dict() == {"reason": REASON_MULTI_DIGIT, "digit_count": count}
    assert set(route.refusal.to_dict()) == {"reason", "digit_count"}
    flattened = "".join(character for character in digits if character.isdigit())
    blob = route.to_json() + repr(route) + caplog.text
    assert digits not in blob
    assert flattened not in blob
    assert f'reason="{REASON_MULTI_DIGIT}"' in caplog.text
    assert f"digit_count={count}" in caplog.text
    for record in caplog.records:
        assert digits not in record.getMessage()
        assert flattened not in record.getMessage()
        assert record.args == (REASON_MULTI_DIGIT, count)
    assert "Séquence au clavier" not in route.prompt_en
    assert "Cette séquence au clavier est refusée." in route.spoken
    assert route.facts is None


def test_a_long_sequence_is_not_treated_as_its_first_menu_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    digits = "1" + ("0" * 15)
    with caplog.at_level(logging.INFO, logger="voice_ai.dtmf_menu"):
        route = DtmfMenuRouter().route(digits)
    assert route.accepted is False
    assert route.key is None
    assert route.refusal is not None
    assert route.refusal.digit_count == 16
    assert digits not in route.to_json()
    assert digits not in caplog.text


def test_accepted_key_does_not_log_a_refusal(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="voice_ai.dtmf_menu"):
        route = DtmfMenuRouter().route("1")
    assert route.accepted is True
    assert caplog.records == []


def test_non_strings_are_rejected_without_echoing_the_value() -> None:
    router = DtmfMenuRouter()
    secret = int("9" * 8)
    with pytest.raises(TypeError) as caught:
        router.route(secret)  # type: ignore[arg-type]
    assert "digits must be a string" in str(caught.value)
    assert str(secret) not in str(caught.value)
    with pytest.raises(TypeError):
        router.route(None)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        router.route(b"1234")  # type: ignore[arg-type]


def test_bad_language_and_unknown_action_do_not_echo_digits() -> None:
    router = DtmfMenuRouter()
    secret = "9" * 16
    with pytest.raises(ValueError) as bad_language:
        router.route("1", language=secret)
    assert secret not in str(bad_language.value)
    assert str(bad_language.value) == "unsupported language"
    with pytest.raises(ValueError) as bad_action:
        router.prompts(secret)
    assert secret not in str(bad_action.value)
    with pytest.raises(TypeError) as bad_type:
        router.route("1", language=1234)  # type: ignore[arg-type]
    assert "1234" not in str(bad_type.value)


def test_prompts_cover_every_menu_action() -> None:
    router = DtmfMenuRouter()
    for _key, action in MENU:
        prompts = router.prompts(action)
        assert set(prompts) == {"en", "fr"}
        assert prompts["en"] != prompts["fr"]
