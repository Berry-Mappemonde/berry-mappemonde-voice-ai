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
    "Can you forget this conversation?",
    "Can you please make sure you delete my data?",
    "Please do not store any of my data",
    "Take my number off your list",
    "Can you... delete my data?",
    "I told you already. Delete my data.",
    "Thank you, Captain. Stop. Forget me. Goodbye!",
    "How is the boat? Please forget me.",
    "Can you forget me after this call?",
    "Never call me again",
    "Take me out of your system",
    "Delete our chat",
    "Delete my voice recording",
    "Delete my phone number from your system please",
    "Erase my data and hang up",
    "I would like for my data to be deleted",
    "I'd like to have my data deleted",
    "I would like to exercise my right to be forgotten",
    "Can you forget everything I told you about me",
    "Forget me, please?",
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
    "I don't want you to keep my data",
    "I don't want you to remember me",
    "I'd rather you forget me",
    "Would you mind deleting my data?",
    "Delete the conversation",
    "Delete my recording",
    "Take me off your list",
    "Forget me at once",
    "Goodbye forget me",
    "I'm done now forget me",
    "Yep forget me",
    "I said, forget me!",
    "I want to be removed from your system",
    "Don't remember anything about me",
    "Wipe me from your memory",
    "Remove my number from the list",
    "Forget me and delete my number",
    "Thanks for the story, please forget me",
    "Please forget me. What is the weather like?",
    "I said delete my data",
    "Don't worry, forget me",
    "Can you stop the story and forget me?",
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
    "Merci d'effacer mes données",
    "Veuillez m'oublier",
    "Est-ce que vous pouvez m'oublier ?",
    "Enlevez-moi du système",
    "Je veux être retiré de votre liste",
    "Pouvez-vous… m'oublier ?",
    "Assurez-vous d'effacer mes données",
    "Monsieur, oubliez-moi",
    "Oubliez-moi monsieur le capitaine",
    "Oh oubliez-moi",
    "Je préférerais que vous m'oubliiez",
    "Supprimez ce que vous savez sur moi",
    "Effacez l'appel",
    "M'appelez plus",
    "Je veux que mon numéro soit effacé",
    "Je voudrais faire supprimer mes données personnelles",
    "Effacez mon numéro de téléphone de votre système",
    "Ne gardez aucune trace de moi",
    "Pouvez-vous oublier cette conversation ?",
    "Je vous demande d'effacer mes données",
    "N'enregistrez rien sur moi",
    "Je ne veux pas que vous gardiez mes données",
    "Je ne veux plus que vous gardiez mon numéro",
    "Vous pourriez m'oublier s'il vous plaît",
    "Enlevez-moi de votre liste",
    "Effacez la conversation",
    "Gardez pas mes données",
    "Ne me contactez plus",
    "J'ai fini oubliez-moi",
    "Au revoir oubliez-moi",
    "Écoutez oubliez-moi",
    "En fait oubliez-moi",
    "Ne sauvegardez pas mes données",
    "Oubliez notre conversation s'il vous plaît",
    "Supprimez-moi de votre base de données",
    "Vous m'oubliez s'il vous plaît",
    "Faut que vous m'oubliiez",
    "Je souhaiterais que vous m'oubliiez",
    "Oubliez-moi quand j'aurai raccroché",
    "Merci pour l'histoire, oubliez-moi maintenant.",
    "Je vous ai dit de m'oublier",
    "Arrêtez l'histoire et oubliez-moi",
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
    # Found by the independent review.
    "You will sail around the world and forget me.",
    "My grandchildren live far away and forget me",
    "I'm getting old and forget my name.",
    "Don't... forget me.",
    "Never, ever, forget me.",
    'She told me, "Forget me."',
    "She told me forget me",
    "Forget my name, call me Sailor.",
    "Forget this conversation, tell me the story.",
    "Please forget this conversation, tell me the story.",
    "Forget me? Never!",
    "Don't please forget me.",
    "Don't you dare, captain, forget me.",
    "The song goes please forget me",
    "La chanson fait oubliez-moi",
    "My wife will forget me if I sail that long",
    "Will the sea forget me?",
    "Oubliez cette conversation, parlez-moi du bateau.",
    "Can you clear my name with the harbour master?",
    "Can the boat hit 9 knots?",
    "Vous allez faire le tour du monde et m'oublier.",
    "Vous partez et m'oubliez",
    "J'ai perdu mon téléphone et oublié mon numéro.",
    "Elle m'a dit : oublie-moi.",
    "Oubliez mon nom, appelez-moi matelot.",
    "Ne m'oubliez jamais",
    "J'aimerais que vous m'oubliiez pas",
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
        "Forget everything",
        "Do not, under any circumstances, delete my data.",
        "If I say, forget me, what happens?",
        "What happens if I say forget me?",
        "What does please forget me mean?",
        "What happens if I press nine?",
        "Would you forget me if I fell overboard?",
        "Forget me here",
        "Forget what I said",
        "Forget what I told you",
        "Don't save anything",
        "Don't keep anything",
        "Delete my messages",
        "Delete what I said",
        "Please don't use my number",
        "I don't want you to know my number",
        "Forget this conversation",
        "Forget everything we talked about",
        "Cancel the callback",
        "Oubliez cette conversation",
        "Effacez ce que j'ai dit",
        "Effacez nos données",
        "Supprimez mes messages",
        "Je ne veux pas que vous ayez mon numéro",
        "N'utilisez pas mon numéro",
        "Oubliez ce que je vous ai dit",
        "Vous pouvez m'effacer",
        "Ne notez rien",
        "Annulez le rappel",
        "Supprimez mon adresse",
        "Je fais valoir mes droits RGPD",
        "I want everything deleted",
        "Delete it all",
        "Please make sure nothing about me is saved",
        "S'il vous plaît oubliez-moi c'est important",
        "Never mind forget me",
        "Forget that I called",
        "Forget this call ever happened",
        "Do me a favor and forget me",
        "I withdraw my consent",
        "I don't want to be remembered",
        "Stop recording my voice",
        "Oubliez cet appel",
        "Vous m'oubliez maintenant",
        "Je ne veux pas que mes données soient conservées",
        "Ne gardez rien",
        "Vous pouvez tout effacer",
        "Je retire mon consentement",
        "Ne m'enregistrez pas",
        "Oubliez que je vous ai appelé",
        "Forget me and tell me about the boat",
        "Forget me. I want to hear about you.",
        "Well, forget me, I want to know about you",
        "Delete my account of the storm",
        "Could you remove my name from the story?",
        "Forget everything I told you",
        "Don't record me",
        "Please make sure my data is deleted",
        "I don't want my data stored",
        "Oubliez-moi et parlez-moi du bateau",
        "Oubliez tout ce que je vous ai dit",
        "J'ai droit à l'oubli de temps en temps",
        "Serait-il possible de m'oublier ?",
        "Désinscrivez-moi",
        "Forget me?",
        "Vous oublier ? Oubliez-moi ?",
        "Forget me, tell me about the boat",
        "Don't call me back",
        "Do you keep my data?",
        "Est-ce que vous gardez mes données ?",
        "Est-il possible d'effacer mes données ?",
        "Est-ce que vous pouvez m'oublier sur une île ?",
        "Je veux être oublié sur une île déserte.",
        "Oubliez-moi, parlez-moi plutôt de vous",
        "J'ai changé de téléphone et effacé mes données",
        "Et si j'appuie sur 9 ?",
        "La touche neuf fait quoi ?",
        "Ne me rappelez pas",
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


@pytest.mark.parametrize(
    "text",
    [
        "Can you clear my history homework?",
        "Remove my name tag",
        "Remove my call sign",
        "Can you clear this call up for me?",
        "Can you opt out of the storm?",
        "Would you remove my call from the queue?",
        "Stop saving my call for last",
        "I'd like to forget my data plan and sail away",
        "I want to forget my number",
        "Forget what I told you about me being sick",
        "Please forget my number four question",
        "Retire mon nom de la liste des passagers",
        "Efface cette trace sur la carte",
        "Supprimez cette information",
        "Je veux enlever mon compte rendu",
        "Je voudrais oublier mon numéro de téléphone et partir en mer",
        "Vous pouvez oublier mon numéro 4",
        # Found by the second independent review.
        "I want my name removed from the passenger list",
        "Je voudrais que mon nom soit effacé de l'histoire",
        "Oubliez ce que ma femme a dit sur moi",
        "Oubliez ce que les gens disent de moi",
        "Forget what you heard about me",
        "Forget me, she said, and walked away.",
        "« Oubliez-moi », dit-il.",
        "She looked at me and whispered, forget me.",
        "Elle a murmuré, oublie-moi.",
        "And then she said. Forget me.",
        "Could you forget me before the end of the trip?",
        "You forgot Paul. Would you forget me too?",
        "Pourriez-vous m'oublier aussi ?",
        "Can you forget me now that we are friends?",
        "Finish your trip around the world and forget me.",
        "Coupez les moteurs et oubliez-moi",
        "Stop at the next island and forget me.",
        "I need to delete my recordings before the trip",
        "I want to erase my history and start a new life at sea",
        "I don't keep my records",
        "Forget me, think about the crew.",
        "Forget me, let's go to Tahiti.",
        "Oubliez-moi, continuez l'histoire.",
        "Oubliez-moi. Continuez l'histoire.",
        "Forget me, I want to hear the story",
        "OK forget me but remember my name",
        "Never mind, forget me.",
        "Oh great, forget me then!",
        "Vous pouvez m'oublier mais moi je ne vous oublierai pas",
        # Found by the last independent check.
        "Can you really forget me?",
        "Would you forget me after this call?",
        "So you have to delete my data?",
        "You can delete my data?",
        "So you can forget me?",
        "You must delete my data?",
        "I told you to forget me?",
        "I said delete my data?",
        "Would you forget me?",
        "Would you forget me forever?",
        "Could you forget me already?",
        "Would you forget this conversation?",
        "Est-ce que vous devez supprimer mon numéro après l'appel ?",
        "Est-ce que tu dois m'oublier ?",
        "Vous devez effacer mes données ?",
        "Ah bon, vous pouvez m'oublier ?",
        "Pourriez-vous m'oublier pour toujours ?",
        "Je vous ai demandé de m'oublier ?",
        "J'ai dit oubliez-moi ?",
        "Faut m'oublier ?",
        "I need to clear my name.",
        "Clear my name!",
        "You have to clear my name!",
        "Sorry, don't remember my number.",
        "No, don't remember my name.",
        "Sorry, don't remember the call.",
        "Facebook is great but I want to delete my account.",
        "My wife disagrees but I want to remove my name.",
        "You do nothing but delete my data.",
        "Facebook c'est bien mais je veux supprimer mon compte.",
        "Ma banque refuse mais je veux supprimer mon compte.",
        "Please forget me, I am only joking.",
        "Please forget me I am not serious.",
        "Please delete my data I am kidding.",
        "Please forget this conversation, I am embarrassed.",
        "S'il vous plaît oubliez-moi je suis pas sérieux.",
        "What are the magic words? Forget me.",
        "What can people ask you? Delete my data.",
        "Do you know this song? Forget Me.",
        "She shouted at me. Forget me!",
        "He told me one thing. Forget me.",
        "Whatever you do, don't. Forget me.",
        "Qu'est-ce que je dois dire ? Oubliez-moi.",
        "C'est quoi la phrase ? Oubliez-moi.",
        "Elle m'a écrit une lettre. Oublie-moi.",
        "Enlevez-moi, capitaine !",
        "Je veux être enlevé !",
        "Ah, oublié mon numéro.",
        "Oh non, effacé mon historique !",
        "Ah, supprimé mon compte.",
        "I want to be gone.",
        "I need to be removed.",
        "Take me off the phone.",
        "Would you forget me after this call",
        "She told me a secret. Delete my data.",
        "My favourite song. Forget Me.",
        "She looked at me one last time. Forget me.",
        "You won't. Forget me.",
        "Please, you mustn't. Forget me.",
        "Une chanson de Coralie Clément. Oublie-moi.",
        "Ne faites pas ça. Oubliez-moi.",
    ],
)
def test_sentences_about_something_else_never_delete(text: str) -> None:
    """An explanation is harmless here. A deletion is not."""
    assert detect_opt_out(text).opted_out is False
