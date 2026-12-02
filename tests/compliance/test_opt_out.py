"""Voice and DTMF opt-out detection. Decisions never echo the utterance."""

from __future__ import annotations

import json

import pytest

from voice_ai.compliance.consent import OPT_OUT_PHRASES, ConsentPolicyManager, detect_opt_out

PHONE = "+1 555 555 0199"
MANAGER = ConsentPolicyManager()


@pytest.mark.parametrize(("phrase", "intent", "language"), OPT_OUT_PHRASES)
def test_required_phrases_opt_out(phrase: str, intent: str, language: str):
    decision = MANAGER.detect_opt_out(phrase)
    assert decision.opted_out is True
    assert decision.intent == intent
    assert decision.language == language
    assert decision.channel == "voice"
    assert decision.rule_id is not None
    assert phrase not in json.dumps(decision.to_dict())


@pytest.mark.parametrize(
    ("phrase", "intent", "language"),
    [
        ("Please FORGET ME.", "forget_me", "en"),
        ("erase my data", "delete_data", "en"),
        ("wipe my history", "erase_history", "en"),
        ("opt-out", "opt_out", "en"),
        ("I have a right to be forgotten", "opt_out", "en"),
        ("stop calling me", "opt_out", "en"),
        ("Oubliez-moi !", "forget_me", "fr"),
        ("SUPPRIME MES DONNÉES", "delete_data", "fr"),
        ("Effacez mes données personnelles", "delete_data", "fr"),
        ("efface mon historique", "erase_history", "fr"),
        ("supprimez mon historique", "erase_history", "fr"),
        ("droit à l'oubli", "opt_out", "fr"),
        ("ne m'appelez plus", "opt_out", "fr"),
        ("arrêtez de m'appeler", "opt_out", "fr"),
    ],
)
def test_close_variants_opt_out(phrase: str, intent: str, language: str):
    decision = detect_opt_out(phrase)
    assert decision.opted_out is True
    assert decision.intent == intent
    assert decision.language == language


@pytest.mark.parametrize(
    "utterance",
    [
        "",
        "   ",
        "what is the wind on the next leg",
        "bonjour capitaine",
        "play the film",
        "the crew is 6",
        "don't forget me",
        "do not forget me",
        "Don’t forget me",
        "n'oublie pas",
        "n’oublie pas le film",
        "ne m'oublie pas",
        "ne m'oubliez pas",
        "oublie le film",
        "I forget the chapter",
        "19",
        "press 1",
    ],
)
def test_ordinary_speech_and_negation_do_not_opt_out(utterance: str):
    decision = MANAGER.detect_opt_out(utterance)
    assert decision.opted_out is False
    assert decision.channel == "none"
    assert decision.intent == "none"
    assert decision.rule_id is None


def test_negation_does_not_hide_a_real_deletion_request():
    decision = detect_opt_out("don't forget me, but delete my data")
    assert decision.opted_out is True
    assert decision.intent == "delete_data"
    assert decision.language == "en"


@pytest.mark.parametrize("dtmf", ["9", " 9 ", "\t9"])
def test_dtmf_nine_opts_out(dtmf: str):
    decision = MANAGER.detect_opt_out("hello", dtmf=dtmf)
    assert decision.opted_out is True
    assert decision.channel == "dtmf"
    assert decision.intent == "dtmf_9"
    assert decision.rule_id == "dtmf:9"
    assert decision.language is None


def test_bare_nine_and_spoken_keypad_opt_out():
    bare = detect_opt_out("9")
    assert bare.opted_out is True
    assert bare.intent == "dtmf_9"
    spoken = detect_opt_out("press 9")
    assert spoken.intent == "dtmf_9"
    french = detect_opt_out("appuyez sur 9")
    assert french.intent == "dtmf_9"
    touche = detect_opt_out("touche 9")
    assert touche.intent == "dtmf_9"


@pytest.mark.parametrize("dtmf", ["1", "0", "5", "99", "09", "9#", "#", "*", ""])
def test_other_digits_do_not_opt_out(dtmf: str):
    decision = MANAGER.detect_opt_out("the route is long", dtmf=dtmf)
    assert decision.opted_out is False


def test_voice_and_dtmf_together_keep_the_voice_intent():
    decision = detect_opt_out("oublie-moi", dtmf="9")
    assert decision.opted_out is True
    assert decision.channel == "voice+dtmf"
    assert decision.intent == "forget_me"
    assert decision.language == "fr"


def test_decision_does_not_echo_a_phone_number_or_a_name():
    utterance = f"Please forget me, I am Jane Doe, call {PHONE}"
    decision = detect_opt_out(utterance)
    assert decision.opted_out is True
    assert decision.intent == "forget_me"
    blob = json.dumps(decision.to_dict())
    assert PHONE not in blob
    assert "555" not in blob
    assert "Jane" not in blob
    assert "Doe" not in blob
    assert utterance not in blob


def test_detector_rejects_non_strings():
    with pytest.raises(TypeError):
        detect_opt_out(None)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        detect_opt_out("forget me", dtmf=9)  # type: ignore[arg-type]
