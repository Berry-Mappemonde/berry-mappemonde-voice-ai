"""Voice and DTMF opt-out detection. Decisions never echo the utterance."""

from __future__ import annotations

import json
import time

import pytest

from voice_ai.compliance.consent import (
    OPT_OUT_PHRASES,
    ConsentPolicyManager,
    detect_opt_out,
)
from voice_ai.compliance.opt_out import asks_about_deletion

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


@pytest.mark.parametrize("words", ["9", "nine", "neuf", "press 9", "appuyez sur 9", "touche 9"])
def test_a_spoken_nine_is_not_a_key_press(words: str):
    """Only a real key press counts: "9" can be the answer to a question."""
    assert detect_opt_out(words).opted_out is False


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


REQUESTS_EN = (
    "Forget me.",
    "Captain, please forget me",
    "Can you forget me?",
    "Could you please forget me now?",
    "I want you to forget me",
    "I'd like you to forget me",
    "You can forget me now",
    "Stop the story and forget me",
    "I'm done with the film now please forget me",
    "Please forget me after this call",
    "Forget about me",
    "Delete all my data",
    "Delete all of my personal data, please",
    "Please delete everything you know about me",
    "Forget everything you know about me",
    "Erase everything about me",
    "Erase my number",
    "Delete my phone number",
    "Remove my personal information",
    "Delete the information you have about me",
    "Delete this conversation",
    "Please forget this call",
    "I want to be forgotten",
    "I want my data deleted",
    "I'd like my data to be erased",
    "I request the deletion of my data",
    "Would you delete my data?",
    "Don't keep my data",
    "Do not keep anything about me",
    "I want to opt out",
    "Opt me out",
    "I want to use my right to be forgotten",
    "Please stop calling me",
    "Don't call me again",
    "Yeah I'd like for you to delete my data",
    "Delete me",
    "Please remove me from your system",
    "I want you to erase me",
    "Get rid of my data",
    "Can you remove all records of me?",
    "Can you wipe everything you've got on me",
)
REQUESTS_FR = (
    "Oubliez-moi.",
    "Oublie-moi s'il te plaît",
    "Capitaine, oubliez-moi maintenant",
    "Pouvez-vous m'oublier ?",
    "Peux-tu m'oublier s'il te plaît ?",
    "Vous pouvez m'oublier",
    "Je veux que vous m'oubliiez",
    "J'aimerais que tu m'oublies",
    "Merci de m'oublier",
    "Je veux être oublié",
    "Supprimez toutes mes données",
    "Supprimer mes données",
    "Vous pouvez supprimer mes données ?",
    "Pouvez-vous supprimer mes données personnelles ?",
    "Je voudrais supprimer mes données",
    "Je veux que vous effaciez mes données",
    "Je veux que mes données soient supprimées",
    "Je demande la suppression de mes données",
    "Effacez mon numéro",
    "Effacez tout ce que vous savez sur moi",
    "Effacez tout ce que vous avez enregistré sur moi",
    "Supprimez tout ce qui me concerne",
    "Efface notre conversation",
    "Supprimez les informations que vous avez sur moi",
    "Ne gardez pas mes données",
    "Ne gardez rien sur moi",
    "Je veux exercer mon droit à l'oubli",
    "S'il vous plaît, ne m'appelez plus",
    "Supprimez-moi",
    "Effacez-moi de votre système",
    "J'aimerais bien que vous m'oubliiez",
    "Je veux qu'on m'oublie",
    "Je veux que vous oubliiez tout sur moi",
)


@pytest.mark.parametrize(
    ("utterance", "language"),
    [(text, "en") for text in REQUESTS_EN] + [(text, "fr") for text in REQUESTS_FR],
)
def test_real_requests_opt_out(utterance: str, language: str):
    decision = detect_opt_out(utterance)
    assert decision.opted_out is True
    assert decision.channel == "voice"
    assert decision.language == language


ORDINARY = (
    "Don't forget me on the boat",
    "Please don't forget me on the boat!",
    "And don't you forget me",
    "You won't forget me, will you?",
    "Did you forget me?",
    "I hope the crew won't forget me",
    "Will the crew forget me?",
    "They forget me every time",
    "They leave and forget me",
    "Don't go and forget me",
    "How could you forget me?",
    "You don't have to forget me",
    "I don't want you to forget me",
    "I don't think you should forget me",
    "Please never forget me",
    "Forget me not",
    "Forget-me-nots are my favourite flowers",
    "Forget about me, tell me about the boat",
    "Forget my last question",
    "Forget it",
    "Forget everything I said, let's talk about the boat",
    "I can't forget my history lessons",
    "I always forget my number",
    "You don't remember me?",
    "Stop calling me Captain",
    "Don't call me sailor",
    "Is it 9 knots?",
    "Nine people on the boat?",
    "Delete the last chapter from the story",
    "Did the storm erase the route?",
    "Ne m'oubliez pas sur le bateau",
    "M'oubliez pas sur le bateau",
    "Oubliez-moi pas sur le bateau",
    "Vous n'allez pas m'oublier ?",
    "Vous m'avez oublié ?",
    "L'équipage va m'oublier",
    "Tu vas m'oublier",
    "Je ne veux pas que vous m'oubliiez",
    "Je veux que vous ne m'oubliez pas",
    "Comment pourriez-vous m'oublier ?",
    "N'oubliez pas de m'envoyer le lien",
    "Oublie ça",
    "Oubliez ma question",
    "Ne m'appelez plus capitaine",
    "Il fait neuf degrés",
    "Il y a 9 personnes à bord ?",
    "Effacez cette étape du parcours",
    "It would destroy my call",
    "Delete me a chapter",
    "Remove me from the boat",
    "Supprimez-moi cette étape",
    "On m'oublie toujours",
)


@pytest.mark.parametrize("utterance", ORDINARY)
def test_ordinary_sentences_neither_delete_nor_explain(utterance: str):
    assert detect_opt_out(utterance).opted_out is False
    assert asks_about_deletion(utterance) is False


@pytest.mark.parametrize(
    "utterance",
    [
        "Do you delete my data?",
        "How do I delete my data?",
        "How can you delete my data?",
        "Did you delete my data?",
        "Is my data deleted?",
        "Don't delete my data",
        "I did not say delete my data",
        "What is the right to be forgotten?",
        "How do I opt out?",
        "Should I press 9?",
        "What happens if I press 9?",
        "Will you forget me after this call?",
        "Comment supprimer mes données ?",
        "Est-ce que mes données sont supprimées ?",
        "Vous supprimez mes données ?",
        "Puis-je supprimer mes données ?",
        "Can I delete my data?",
        "Delete everything",
        "Ne supprimez pas mes données",
        "C'est quoi le droit à l'oubli ?",
        "Est-ce que je dois appuyer sur 9 ?",
    ],
)
def test_questions_about_deletion_are_explained_and_delete_nothing(utterance: str):
    assert detect_opt_out(utterance).opted_out is False
    assert asks_about_deletion(utterance) is True


def test_a_long_utterance_is_checked_quickly():
    """Overlapping filler words must not make the search explode."""
    started = time.perf_counter()
    detect_opt_out("please ok so and then well " * 400 + "tell me about the boat")
    asks_about_deletion("s'il vous plaît alors et puis bon " * 400 + "parlez du bateau")
    assert time.perf_counter() - started < 1.0
