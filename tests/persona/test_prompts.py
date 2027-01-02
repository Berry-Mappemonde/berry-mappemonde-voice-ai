"""Captain system prompts stay in character and refuse money in both languages."""

import pytest

from voice_ai.persona import CAPTAIN_SYSTEM_PROMPTS, normalize_language, system_prompt
from voice_ai.persona.prompts import BROWSER_CALL_NOTES

# Ideas the spoken-voice prompt must carry. Checked case-insensitively.
_REQUIRED = {
    "en": (
        "captain",
        "berry-mappemonde",
        "short spoken sentences",
        "payment",
        "pledge",
        "card",
        "paypal",
        "donation",
        "voice",
        "dtmf",
        "sms",
        "crew",
    ),
    "fr": (
        "capitaine",
        "berry-mappemonde",
        "phrases courtes",
        "paiement",
        "promesse",
        "carte",
        "paypal",
        "don",
        "voix",
        "dtmf",
        "sms",
        "équipage",
    ),
}


@pytest.mark.parametrize("language", ["en", "fr"])
def test_system_prompt_is_in_character_and_forbids_money(language: str):
    text = system_prompt(language).casefold()
    assert text == CAPTAIN_SYSTEM_PROMPTS[language].casefold()
    for idea in _REQUIRED[language]:
        assert idea in text, idea
    # The prompt offers an SMS link or the crew instead of taking money.
    assert "sms" in text
    assert "crew" in text or "équipage" in text


def test_prompt_keeps_official_facts_and_frames_the_2026_film():
    english = system_prompt("en")
    french = system_prompt("fr")
    assert "15 May 2027" in english
    assert "38747 nautical miles" in english
    assert "crew of 6" in english
    assert "2026 virtual simulation" in english
    assert "nautical miles" in english
    assert "15 mai 2027" in french
    assert "38747 milles nautiques" in french
    assert "simulation virtuelle de 2026" in french
    assert "aujourd'hui" in french


def test_language_tags_select_the_same_prompt():
    assert system_prompt("en-US") == system_prompt("en")
    assert system_prompt("EN") == system_prompt("en")
    assert system_prompt("fr_FR") == system_prompt("fr")
    assert system_prompt("français") == system_prompt("fr")
    assert normalize_language("en") == "en"


def test_unsupported_language_is_rejected():
    with pytest.raises(ValueError, match="unsupported language"):
        system_prompt("de")


def test_the_model_never_claims_to_have_deleted_caller_data():
    """Deletion is done by the app, not by the model. It may only say how to ask."""
    assert "You cannot delete or forget what is kept about the caller." in system_prompt("en")
    assert "tell them to say forget me" in system_prompt("en")
    assert "Tu ne peux pas effacer ni oublier ce qui est gardé sur l'appelant." in system_prompt("fr")
    assert "dis-lui de dire oubliez-moi" in system_prompt("fr")


@pytest.mark.parametrize(
    ("language", "ideas"),
    [
        ("en", ("web page", "no sms", "no handoff", "membership link is on this page", "no price")),
        ("fr", ("page web", "ni sms", "ni passage", "lien d'adhésion est sur cette page", "prix")),
    ],
)
def test_browser_note_takes_back_sms_and_crew_and_names_the_link(
    language: str, ideas: tuple[str, ...]
):
    note = BROWSER_CALL_NOTES[language]
    for idea in ideas:
        assert idea in note.casefold(), idea
    # A figure here would be repeated by the model, then dropped by the number guard.
    assert not any(char.isdigit() for char in note)
    assert note not in system_prompt(language)
