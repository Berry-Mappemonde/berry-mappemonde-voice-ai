"""The Character Bible keeps EN/FR rules and the P0-3 facts in one place."""

from pathlib import Path

import pytest

from voice_ai.app.twiml import WELCOME_GREETING_EN, WELCOME_GREETING_FR
from voice_ai.persona.bible import (
    BIBLE,
    CREW_COUNT,
    DEPARTURE_EN,
    DEPARTURE_FR,
    DEPARTURE_ISO,
    LEXICON_EN,
    LEXICON_FR,
    MAX_SENTENCES,
    PROHIBITED_EN,
    PROHIBITED_FR,
    ROUTE_NM,
    ROUTE_NM_GROUPED_EN,
    ROUTE_NM_GROUPED_FR,
    SENTENCE_BUDGET,
    SIMULATED_APPROACH_NM,
    SIMULATED_APPROACH_NM_GROUPED_EN,
    SIMULATED_APPROACH_NM_GROUPED_FR,
    SIMULATION_YEAR,
    VOICE_RULES_EN,
    VOICE_RULES_FR,
    load_bible,
    official_fact_sentences,
    simulation_sum_sentences,
)
from voice_ai.persona.validator import PersonaConsistencyValidator, fold

DOC = Path(__file__).resolve().parents[2] / "docs" / "VA-33-CHARACTER-BIBLE.md"


def test_p0_3_facts_are_the_official_figures():
    bible = load_bible()
    assert bible is BIBLE
    assert bible.departure_iso == DEPARTURE_ISO == "2027-05-15"
    assert bible.departure_en == DEPARTURE_EN == official_fact_sentences("en")[-1]
    assert bible.departure_fr == DEPARTURE_FR == official_fact_sentences("fr")[-1]
    assert bible.route_nm == ROUTE_NM == 38747
    assert bible.route_nm_grouped_en == ROUTE_NM_GROUPED_EN == "38,747"
    assert bible.route_nm_grouped_fr == ROUTE_NM_GROUPED_FR == "38 747"
    assert bible.crew_count == CREW_COUNT == 6
    assert bible.simulation_year == SIMULATION_YEAR == 2026
    assert bible.simulated_approach_nm == SIMULATED_APPROACH_NM == 39384
    assert bible.simulated_approach_nm_grouped_en == "39,384"
    assert bible.simulated_approach_nm_grouped_fr == "39 384"
    assert SIMULATED_APPROACH_NM != ROUTE_NM
    assert bible.sentence_budget == SENTENCE_BUDGET == 160
    assert bible.max_sentences == MAX_SENTENCES == 4


def test_voice_rules_exist_in_both_languages():
    assert len(VOICE_RULES_EN) >= 8
    assert len(VOICE_RULES_FR) >= 8
    english = " ".join(VOICE_RULES_EN)
    french = " ".join(VOICE_RULES_FR)
    assert "15 May 2027" in english
    assert "38,747" in english
    assert "crew as 6" in english
    assert "virtual simulation" in english
    assert "39,384" in english
    assert "payment" in english.casefold()
    assert "15 mai 2027" in french
    assert "38 747" in french
    assert "6 personnes" in french
    assert "simulation virtuelle" in french
    assert "39 384" in french
    assert "paiement" in french.casefold()
    assert BIBLE.voice_rules("en") == VOICE_RULES_EN
    assert BIBLE.voice_rules("fr") == VOICE_RULES_FR
    assert BIBLE.lexicon("en") == LEXICON_EN
    assert BIBLE.lexicon("fr") == LEXICON_FR
    assert BIBLE.prohibited("en") == PROHIBITED_EN
    assert BIBLE.prohibited("fr") == PROHIBITED_FR


def test_lexicon_and_prohibited_lists_are_bilingual_and_non_empty():
    assert "captain" in LEXICON_EN
    assert "capitaine" in LEXICON_FR
    assert "nautical mile" in LEXICON_EN
    assert "milles nautiques" in LEXICON_FR
    assert "how can i help" in PROHIBITED_EN
    assert "shiver me timbers" in PROHIBITED_EN
    assert "comment puis-je vous aider" in PROHIBITED_FR
    assert "mille sabords" in PROHIBITED_FR
    assert set(LEXICON_EN).isdisjoint(PROHIBITED_EN)


@pytest.mark.parametrize(
    ("language", "greeting", "plain", "cliche"),
    [
        ("en", WELCOME_GREETING_EN, ("I am an AI.", "I'm an AI, and I like the sea."), "As an AI, I watch the sea."),
        ("fr", WELCOME_GREETING_FR, ("Je suis une IA.",), "En tant qu'IA, je regarde la mer."),
    ],
)
def test_the_captain_may_say_that_he_is_an_ai(language, greeting, plain, cliche):
    """The greeting says it on every call. Help-desk phrasing stays out."""

    validator = PersonaConsistencyValidator()
    for line in (greeting, *plain):
        assert validator.validate(line, language=language).ok, line
    assert validator.validate(cliche, language=language).codes == ("prohibited_phrase",)


def test_unsupported_language_is_rejected():
    with pytest.raises(ValueError, match="unsupported language"):
        BIBLE.voice_rules("de")
    with pytest.raises(ValueError, match="unsupported language"):
        official_fact_sentences("de")
    with pytest.raises(ValueError, match="unsupported language"):
        simulation_sum_sentences("es")


def test_spoken_fact_lines_use_the_canonical_figures():
    english = " ".join(official_fact_sentences("en"))
    french = " ".join(official_fact_sentences("fr"))
    assert "38,747 nautical miles" in english
    assert "The crew is 6." in english
    assert "15 May 2027" in english
    assert "2027-05-15" not in english + french
    assert "once the boat is financed" in english
    assert "lorsque le bateau sera financé" in french
    assert "38747 milles nautiques" in french
    assert "compte 6" in french
    assert "15 mai 2027" in french
    simulated_en = " ".join(simulation_sum_sentences("en"))
    simulated_fr = " ".join(simulation_sum_sentences("fr"))
    assert "2026 virtual simulation" in simulated_en
    assert "39,384 nautical miles" in simulated_en
    assert "not the official route" in simulated_en
    assert "simulation virtuelle de 2026" in simulated_fr
    assert "39384 milles nautiques" in simulated_fr
    assert "n'est pas la route officielle" in simulated_fr


def test_character_bible_doc_matches_the_code_contract():
    text = DOC.read_text(encoding="utf-8")
    folded = fold(text)
    for rule in VOICE_RULES_EN + VOICE_RULES_FR:
        assert rule in text
    for phrase in LEXICON_EN + LEXICON_FR:
        assert phrase in text
    for phrase in PROHIBITED_EN + PROHIBITED_FR:
        assert phrase in folded
    # Both ways: a line that the code allows must not stay forbidden in the guide.
    section = folded.split("## prohibited cliches", 1)[1].split("\n## ", 1)[0]
    listed = {line[2:].strip() for line in section.splitlines() if line.startswith("- ")}
    assert listed == {fold(phrase) for phrase in PROHIBITED_EN + PROHIBITED_FR}
    for token in (
        DEPARTURE_ISO,
        DEPARTURE_EN,
        DEPARTURE_FR,
        str(ROUTE_NM),
        ROUTE_NM_GROUPED_EN,
        ROUTE_NM_GROUPED_FR,
        str(SIMULATED_APPROACH_NM),
        SIMULATED_APPROACH_NM_GROUPED_EN,
        SIMULATED_APPROACH_NM_GROUPED_FR,
        str(SENTENCE_BUDGET),
        str(MAX_SENTENCES),
    ):
        assert token in text
    assert "PersonaConsistencyValidator" in text
    assert "python -m voice_ai.persona --check-30" in text
    assert "--format json" in text
    assert "network_calls: 0" in text
    assert "character_breaks: 0" in text
    assert "refuse_money" in text
