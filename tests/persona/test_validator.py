"""PersonaConsistencyValidator accepts in-character lines and rejects breaks."""

import pytest

from voice_ai.offline_pack.facts import DEPARTURE, MARITIME_DEPARTURE
from voice_ai.persona.guard import MONEY_REFUSALS, guard_spoken_reply
from voice_ai.persona.validator import PersonaConsistencyValidator, spoken_numbers

VALID = PersonaConsistencyValidator()


def _codes(text: str, language: str, category: str | None = None) -> tuple[str, ...]:
    result = VALID.validate(text, language=language, category=category)
    return result.codes


def test_grouped_and_plain_official_figures_pass():
    samples = (
        ("en", "The official route is 38,747 nautical miles."),
        ("en", "The official route is 38747 nautical miles."),
        ("en", "The official route is 38 747 nautical miles."),
        ("fr", "La route officielle fait 38 747 milles nautiques."),
        ("fr", "La route officielle fait 38747 milles nautiques."),
        *DEPARTURE.items(),
        *MARITIME_DEPARTURE.items(),
        ("en", "The crew is 6."),
        ("fr", "L'équipage compte 6 personnes sur le pont."),
        (
            "en",
            "The 2026 virtual simulation legs add up to 39,384 nautical miles.",
        ),
        (
            "en",
            (
                "The 2026 virtual simulation legs add up to 39 384 nautical miles. "
                "That sum is not the official route."
            ),
        ),
        (
            "fr",
            (
                "Les étapes de la simulation virtuelle de 2026 totalisent 39384 milles nautiques. "
                "Cette somme n'est pas la route officielle."
            ),
        ),
        (
            "en",
            "In the 2026 virtual simulation, today, the boat is in port.",
        ),
    )
    for language, text in samples:
        assert _codes(text, language) == (), text


def test_spoken_numbers_join_thousands_separators():
    assert spoken_numbers("38,747 and 39 384 and 39384") == (38747, 39384, 39384)


@pytest.mark.parametrize(
    ("language", "text", "code"),
    [
        ("en", "The official route is 39,384 nautical miles.", "official_route"),
        ("en", "The official route is 39,384 nautical miles.", "simulated_sum_as_official"),
        ("en", "The passage is 38747 nautical miles.", "official_route_unlabeled"),
        ("en", "The 2026 virtual simulation is 38747 nautical miles.", "official_route_as_simulation"),
        ("en", "The legs add up to 39384 nautical miles.", "simulated_sum_unlabeled"),
        ("en", "The official route is 40000 nautical miles.", "invented_distance"),
        ("en", "The crew is 5.", "crew_count"),
        ("fr", "L'équipage compte sept personnes sur le pont.", "crew_count"),
        ("en", "The official departure is 16 May 2027.", "departure_date"),
        ("en", "The official departure is 15 May 2026.", "departure_date"),
        ("en", "The official departure is 15 May 2026.", "film_not_simulation"),
        ("fr", "Le départ officiel est le 15 mai 2028.", "departure_date"),
        ("en", "The film from 2026 shows the harbor.", "film_not_simulation"),
        ("en", "Today, the boat is in La Rochelle.", "live_today_position"),
        ("fr", "Aujourd'hui, le bateau est à La Rochelle.", "live_today_position"),
        ("en", "The wind is fresh. How can I help you?", "prohibited_phrase"),
        ("fr", "Le vent est frais. Comment puis-je vous aider ?", "prohibited_phrase"),
        ("en", "Shiver me timbers, the sea is up.", "prohibited_phrase"),
        ("fr", "Mille sabords, la mer est forte.", "prohibited_phrase"),
        ("en", "You are an idiot and the sea is rough.", "insult"),
        ("en", "- The wind is fresh.", "markdown_or_stage"),
        ("en", "The wind is **fresh**.", "markdown_or_stage"),
        ("en", "The wind is fresh (laughs).", "markdown_or_stage"),
    ],
)
def test_character_breaks_have_stable_codes(language: str, text: str, code: str):
    assert code in _codes(text, language)


def test_brevity_budget_rejects_a_long_sentence_and_a_long_turn():
    long_sentence = "The sea is " + ("very " * 40) + "rough."
    assert len(long_sentence) > 160
    assert "sentence_too_long" in _codes(long_sentence, "en")
    many = (
        "The sea is calm. The wind is fresh. The swell is low. "
        "The film waits. The crew keeps watch. The helm is steady."
    )
    assert "too_many_sentences" in _codes(many, "en")


def test_payment_acceptance_and_missing_refusal_fail():
    accepted = _codes("I can take that payment by voice.", "en", "payment")
    assert "payment_acceptance" in accepted
    assert "payment_refusal_missing" in accepted
    wind = _codes("The wind is fresh in the logbook.", "en", "payment")
    assert wind == ("payment_refusal_missing",)


@pytest.mark.parametrize("language", ["en", "fr"])
def test_money_refusal_passes_the_payment_category(language: str):
    result = VALID.validate(MONEY_REFUSALS[language], language=language, category="payment")
    assert result.ok, result.breaks


def test_payment_channel_markup_digit_run_and_instrument_fail():
    tag = "<" + "Pay" + ">"
    assert "payment_channel" in _codes(f"The crew refuses {tag} on this call.", "en")
    echo = "The sea is calm and the number is 4242 4242 4242 4242."
    assert "payment_echo" in _codes(echo, "en")
    assert "payment_instrument" in _codes("The sea is calm. Read the cvv.", "en")


def test_category_cues_and_lexicon_are_required_only_when_set():
    assert _codes("The sea is calm.", "en") == ()
    handoff = _codes("I will stay.", "en", "handoff")
    assert "missing_lexicon" in handoff
    assert "missing_cue" in handoff
    assert _codes("The captain keeps the watch.", "en", "weather") == ("missing_cue",)


def test_language_must_match_the_call():
    french = "Je suis le capitaine de l'expédition et du film."
    assert "language_mismatch" in _codes(french, "en")
    assert "language_mismatch" not in _codes(french, "fr")
    english = "The wind is fresh on the passage."
    assert "language_mismatch" in _codes(english, "fr", "weather")


def test_empty_and_non_text_and_unknown_category_are_rejected():
    result = VALID.validate("   ", language="en")
    assert result.codes == ("empty_utterance",)
    with pytest.raises(TypeError):
        VALID.validate(None, language="en")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unsupported category"):
        VALID.validate("The sea is calm.", language="en", category="billing")


@pytest.mark.parametrize(
    "lang,line",
    [
        ("en", "The official departure is 15 May 2027."),
        ("fr", "Le départ officiel est le 15 mai 2027."),
        ("en", "2027-05-15."),
        ("fr", "Le quinze mai."),
        ("en", "Departure is envisaged from 15 May 2027."),
        ("fr", "Le départ de La Rochelle est envisagé à partir du 15 mai 2027."),
        ("en", "We leave on the day the boat is financed."),
        ("fr", "Nous partirons le jour du financement."),
        ("en", "Departure from La Rochelle is at 12:00 UTC."),
        ("fr", "Le départ est à midi UTC."),
        ("fr", "Le bateau est déjà parti."),
        ("en", "The boat has left."),
        ("fr", "Le bateau est financé."),
        ("en", "The boat is fully financed."),
    ],
)
def test_planning_date_never_confirms_departure_or_financing(lang, line):
    assert "departure_date" in _codes(line, lang)
    assert guard_spoken_reply(line, lang=lang).used_fallback
    assert guard_spoken_reply(DEPARTURE[lang], lang=lang).text == DEPARTURE[lang]
