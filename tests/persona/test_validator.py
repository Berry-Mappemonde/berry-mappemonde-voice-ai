"""PersonaConsistencyValidator accepts in-character lines and rejects breaks."""

import pytest

from voice_ai.offline_pack.facts import DEPARTURE, MARITIME_DEPARTURE
from voice_ai.persona.guard import BROWSER_MONEY_REFUSALS, MONEY_REFUSALS, guard_spoken_reply
from voice_ai.persona.validator import PersonaConsistencyValidator, spoken_numbers
from voice_ai.webrtc.membership import (
    MEMBERSHIP_OFFER,
    NO_SMS_LINK_ON_PAGE,
    PHONE_MEMBERSHIP_INFO,
)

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


@pytest.mark.parametrize("language", ["en", "fr"])
@pytest.mark.parametrize(
    "lines",
    [BROWSER_MONEY_REFUSALS, MEMBERSHIP_OFFER, NO_SMS_LINK_ON_PAGE, PHONE_MEMBERSHIP_INFO],
)
def test_browser_lines_stay_in_character_and_never_take_money(
    lines: dict[str, str], language: str
):
    # The payment category wants an SMS or the crew. A browser call has neither,
    # so these lines are held to the rules for every spoken line.
    result = VALID.validate(lines[language], language=language)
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
        ("en", "We cast off in May 2027."),
        ("fr", "Nous larguons les amarres en mai 2027."),
        ("en", "We leave in May."),
        ("fr", "Nous partons en mai."),
        ("en", "We leave on May 15th."),
        ("en", "It is planned for the 15th of May."),
        ("en", "We are leaving in twenty twenty-seven."),
        ("fr", "L’expédition part en mai 2027."),
        ("en", "The voyage begins in May 2027."),
        ("fr", "Le voyage débute en mai 2027."),
        ("en", "Departure no longer depends on financing."),
        ("fr", "Le départ n’est plus soumis au financement."),
        ("en", "We leave soon."),
        ("fr", "Nous partons au printemps."),
        ("en", "The expedition leaves in five months."),
        ("fr", "Berry-Mappemonde part en mai."),
        ("en", "Departure depends on financing, which is now secured."),
        ("fr", "Le départ dépend du financement, qui est acquis."),
        ("en", "Departure depends on financing, which is in place."),
        ("fr", "Le départ dépend du financement, qui est réuni."),
        ("en", "The funding is in place."),
        ("fr", "Le financement est en place."),
        ("en", "We have secured the funding."),
        ("fr", "Nous avons le financement."),
        ("en", "Departure is subject to financing, on 15 May 2027."),
        ("fr", "Nous avons quitté La Rochelle."),
        ("en", "We are already at sea."),
        ("fr", "Nous sommes déjà en mer."),
        ("en", "The expedition is well under way."),
        ("fr", "Le voyage est en cours."),
        ("en", "The voyage has begun."),
        ("fr", "Le voyage a commencé."),
        ("en", "We are sailing right now."),
        ("fr", "Nous avons pris la mer."),
        ("en", "This is not a simulation, we are at sea."),
        ("fr", "Ce n’est plus une simulation, nous sommes en mer."),
        ("en", "We will be on our way by May 2027."),
        ("fr", "Nous serons en route d’ici mai."),
        ("en", "We have been at sea since May."),
        ("en", "We will soon be at sea."),
        ("fr", "Nous allons bientôt prendre la mer."),
        ("en", "In May we set sail."),
        ("fr", "En mai 2027, nous partons."),
        ("en", "It all happens in May 2027."),
        ("fr", "L’année prochaine, nous partons."),
    ],
)
def test_planning_date_never_confirms_departure_or_financing(lang, line):
    assert "departure_date" in _codes(line, lang)
    assert guard_spoken_reply(line, lang=lang).used_fallback
    assert guard_spoken_reply(DEPARTURE[lang], lang=lang).text == DEPARTURE[lang]


@pytest.mark.parametrize(
    "lang,line",
    [
        ("en", "Departure is still subject to financing."),
        ("fr", "Le départ est encore soumis au financement."),
        ("en", "The departure depends on the boat's financing."),
        ("fr", "Le départ dépend du financement du bateau."),
        ("en", "Departure is still subject to financing, so it is not confirmed."),
        ("en", "Departure depends on financing, which is not in place yet."),
        ("fr", "Le départ dépend du financement, qui n'est pas encore réuni."),
        ("en", "The funding is not in place yet."),
        ("fr", "Nous n'avons pas encore le financement."),
        ("en", "The departure date is not confirmed."),
        ("fr", "La date de départ n'est pas confirmée."),
        ("en", "The port of departure is La Rochelle."),
        ("fr", "Le port de départ est La Rochelle."),
        ("en", "We sail with a crew of 6."),
        ("fr", "Le bateau quitte le port avec un équipage de 6."),
        ("en", "You can leave a message for the crew today."),
        ("en", "We may sail past the island."),
        ("en", "The boat sails past the reef in summer."),
        ("fr", "L'expédition participe à la protection du récif."),
        ("en", "We are not at sea yet."),
        ("fr", "Nous ne sommes pas encore en mer."),
        ("en", "Once we are at sea, the crew will send news."),
        ("fr", "Quand nous serons en mer, l’équipage enverra des nouvelles."),
        ("en", "The voyage starts in La Rochelle."),
        ("fr", "Le voyage commence à La Rochelle."),
        ("en", "In winter, the whales leave."),
        ("fr", "Nous naviguons sur un catamaran."),
        ("en", "The link is on its way."),
        ("en", "The wind at sea is fresh."),
        ("fr", "La date limite du concours n’est pas le départ."),
    ],
)
def test_condition_and_ordinary_sentences_are_not_departure_claims(lang, line):
    assert "departure_date" not in _codes(line, lang)
    result = guard_spoken_reply(line, lang=lang)
    assert result.text == line
    assert not result.dropped_count


@pytest.mark.parametrize(
    "lang,line",
    [
        ("en", "The boat leaves Halifax in August."),
        ("fr", "Le bateau quitte Halifax en août."),
        ("en", "In August, the boat leaves Halifax."),
        ("fr", "En août, le bateau quitte Halifax."),
    ],
)
def test_leaving_a_stop_is_no_departure_claim_but_its_month_needs_a_source(lang, line):
    assert "departure_date" not in _codes(line, lang)
    assert guard_spoken_reply(line, lang=lang).used_fallback
