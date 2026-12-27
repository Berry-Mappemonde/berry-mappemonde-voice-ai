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
from voice_ai.compliance.opt_out import asks_about_deletion, mentions_erasing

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
        ("Oubliez-moi !", "forget_me", "fr"),
        ("SUPPRIME MES DONNÉES", "delete_data", "fr"),
        ("Effacez mes données personnelles", "delete_data", "fr"),
        ("efface mon historique", "erase_history", "fr"),
        ("supprimez mon historique", "erase_history", "fr"),
        ("droit à l'oubli", "opt_out", "fr"),
    ],
)
def test_close_variants_opt_out(phrase: str, intent: str, language: str):
    decision = detect_opt_out(phrase)
    assert decision.opted_out is True
    assert decision.intent == intent
    assert decision.language == language


# The short list of clear requests. Only these delete.
REQUESTS_EN = (
    "Forget me.",
    "Please FORGET ME.",
    "Captain, please forget me",
    "Yes, forget me now, thank you.",
    "OK, just forget me",
    "Hey Captain, forget me",
    "Yeah, forget me",
    "Forget me, bye",
    "Forget me. Forget me.",
    "Forget me, please forget me",
    "Can you please forget me?",
    "Can you forget me, please?",
    "Forget me, please?",
    "Could you please forget me now?",
    "Can you... please forget me?",
    "I want you to forget me",
    "I'd like you to forget me",
    "Delete my data",
    "Please delete all of my personal data",
    "Hello Captain, could you please delete my data? Thank you!",
    "Can you please delete my data?",
    "Please remove all my info",
    "I want to delete my data",
    "Erase my data",
    "Remove my personal information",
    "Clear my data",
    "Erase my number",
    "Delete my phone number",
    "Wipe my history",
    "Delete everything you have on me",
    "Please delete everything you know about me",
    "Erase everything about me",
    "Opt-out",
    "I want to opt out",
    "I have a right to be forgotten",
    "I want to be forgotten",
)
REQUESTS_FR = (
    "Oubliez-moi.",
    "Oublie-moi s'il te plaît",
    "Capitaine, oubliez-moi maintenant",
    "Oui, oubliez-moi, merci.",
    "Simplement oubliez-moi",
    "Oubliez-moi. Oubliez-moi.",
    "Oublier moi",
    "Peux-tu m'oublier s'il te plaît ?",
    "Est-ce que vous pouvez m'oublier s'il vous plaît ?",
    "Pouvez-vous, s'il vous plaît, m'oublier ?",
    "Je veux que vous m'oubliiez",
    "J'aimerais que tu m'oublies",
    "Merci de m'oublier",
    "Veuillez m'oublier",
    "SUPPRIMEZ TOUTES MES DONNÉES",
    "Effacez mes données personnelles",
    "Supprimez mes infos",
    "Effacer mes données",
    "Bonjour, pouvez-vous supprimer mes données s'il vous plaît ? Merci !",
    "Je voudrais supprimer mes données",
    "Je veux que vous effaciez mes données",
    "Effacez mon numéro",
    "Supprimez mon numéro de téléphone",
    "Efface mon historique",
    "Effacez tout ce que vous savez sur moi",
    "Supprimez tout ce que vous avez sur moi",
    "Droit à l'oubli",
    "J'ai droit à l'oubli",
    "Je veux être oublié",
)

# Questions, longer wordings, and requests that are not on the list.
UNCLEAR = (
    "Forget me?",
    "Delete my data?",
    "Forget about me",
    "Don't call me again. Forget me.",
    "I don't want to talk to the crew. Forget me.",
    "I don't want to talk to the crew forget me",
    "Forget me, not interested.",
    "Delete me and don't call me back.",
    "Remove me, don't call me back.",
    "Don't call me back, so forget my number.",
    "Text me the link, then forget my number.",
    "Forget about my number",
    "No, I don't. Forget me.",
    "I'd rather not. Forget me.",
    "No, I don't, forget me",
    "You can forget my number",
    "Text me the link and forget my number",
    "Can you clear my number?",
    "Can you clear my history?",
    "I want to be taken off your list",
    "Get me off your list",
    "Can I be forgotten?",
    "I don't want this call recorded",
    "Yes, delete it",
    "Will the crew forget me?",
    "Did you forget me?",
    "I deleted your message, now delete my number",
    "I've deleted the app, forget me",
    "I'm not interested, please forget me.",
    "I don't like this, forget me.",
    "Don't text me. Please forget me.",
    "Please delete all the personal information you have about me.",
    "Delete all of the information you have about me.",
    "Remove me from your records",
    "Remove me from your files",
    "Take me off this list",
    "I don't want you to have my number",
    "Don't keep my number",
    "What do you do with my data?",
    "I don't want my number in your system",
    "Don't use my number",
    "I don't want you to remember me",
    "I want to be removed",
    "Forget I ever called",
    "Delete my profile",
    "I want to exercise my right to erasure",
    "I want to use my GDPR rights",
    "Unsubscribe me",
    "Can you forget this conversation?",
    "Can you forget me?",
    "can you forget me",
    "Could you forget me, Captain?",
    "Can you delete my data?",
    "Forget my number",
    "I want everything deleted",
    "Don't save anything",
    "I withdraw my consent",
    "Wipe me from your memory",
    "Stop recording me",
    "Don't record me",
    "Pouvez-vous m'oublier ?",
    "pourriez-vous m'oublier",
    "Est-ce que vous pouvez effacer mes données ?",
    "Oubliez mon numéro",
    "Ne m'enregistrez pas",
    "Ne gardez rien",
    "Je retire mon consentement",
    "Je souhaiterais être oublié",
    "Stop the story and forget me",
    "I'm done with the film now please forget me",
    "Please forget me after this call",
    "I said, forget me!",
    "Never mind, forget me.",
    "Don't worry, forget me",
    "Forget me and tell me about the boat",
    "Forget me here",
    "Forget everything you know about me",
    "Forget this conversation",
    "Forget what I told you",
    "Forget what you know about me",
    "Forget that I called",
    "Please forget me, I am only joking.",
    "Don't forget me, but delete my data",
    "How is the boat? Please forget me.",
    "You can forget me now",
    "Can you make sure you delete my data?",
    "Would you delete my data?",
    "I'd like to have my data deleted",
    "I request the deletion of my data",
    "Delete the information you have about me",
    "Delete this conversation",
    "Delete my voice recording",
    "Delete everything",
    "Delete me",
    "Please remove me from your system",
    "Take my number off your list",
    "Get rid of my data",
    "Please do not store any of my data",
    "Don't keep anything about me",
    "I don't want my data stored",
    "Do you keep my data?",
    "Do you delete my data?",
    "How do I delete my data?",
    "Can I delete my data?",
    "Is my data deleted?",
    "Don't delete my data",
    "I did not say delete my data",
    "How do I opt out?",
    "Opt me out",
    "What is the right to be forgotten?",
    "Will you forget me after this call?",
    "What happens if I say forget me?",
    "What happens if I press 9?",
    "Should I press nine?",
    "Oubliez-moi ?",
    "Ne m'appelez plus. Oubliez-moi.",
    "Oubliez-moi, pas besoin de me rappeler.",
    "Oubliez-moi. Pas de rappel s'il vous plaît.",
    "Je veux que vous m'oubliiez, pas de rappel",
    "Vous pouvez oublier mon numéro s'il vous plaît",
    "Tu peux oublier mon numéro",
    "Effacez-moi, je ne veux pas parler à l'équipage.",
    "Je ne veux pas parler à l'équipage, donc oubliez mon numéro.",
    "Vous devez oublier mon numéro",
    "Oubliez toutes mes informations",
    "Oubliez mon numéro et envoyez-moi le lien",
    "Je ne veux pas être enregistré",
    "Je ne veux pas que mon numéro soit gardé",
    "Oui, supprimez-les",
    "L'équipage va m'oublier",
    "J'ai effacé l'application, oubliez-moi",
    "Ça ne m'intéresse pas, oubliez-moi.",
    "Allez, oubliez-moi.",
    "Non ça va, oubliez-moi.",
    "Supprimez toutes les informations que vous avez sur moi.",
    "Effacez toutes les données que vous avez sur moi.",
    "Effacez toutes les données me concernant",
    "Supprimez-moi de vos fichiers",
    "Retirez-moi de vos listes",
    "Rayez-moi de votre liste",
    "Je veux qu'on m'oublie",
    "Oublis-moi",
    "Effacez mes donnés",
    "Supprimez mon dossier",
    "N'utilisez pas mon numéro",
    "Oubliez que j'ai appelé",
    "Je demande le droit à l'effacement",
    "Désinscrivez-moi",
    "Ne gardez pas mon numéro",
    "Je ne veux pas que vous gardiez mon numéro",
    "Je ne veux pas que vous ayez mon numéro",
    "Vous pouvez m'oublier",
    "Arrêtez l'histoire et oubliez-moi",
    "J'ai fini oubliez-moi",
    "Oubliez-moi et parlez-moi du bateau",
    "S'il vous plaît oubliez-moi c'est important",
    "Je vous ai dit de m'oublier",
    "Oubliez cette conversation",
    "Oubliez tout ce que je vous ai dit",
    "Oubliez ce que je vous ai dit",
    "Oubliez que je vous ai appelé",
    "Supprimez tout ce qui me concerne",
    "Supprimez les informations que vous avez sur moi",
    "Je veux que mes données soient supprimées",
    "Je demande la suppression de mes données",
    "Efface notre conversation",
    "Supprimez mes messages",
    "Supprimez-moi",
    "Effacez-moi de votre système",
    "Je veux être retiré de votre liste",
    "Vous pouvez tout effacer",
    "Ne gardez pas mes données",
    "Ne gardez rien sur moi",
    "N'enregistrez rien sur moi",
    "Est-ce que vous gardez mes données ?",
    "Vous supprimez mes données ?",
    "Comment supprimer mes données ?",
    "Puis-je supprimer mes données ?",
    "Ne supprimez pas mes données",
    "Je veux exercer mon droit à l'oubli",
    "C'est quoi le droit à l'oubli ?",
    "Et si j'appuie sur 9 ?",
    "La touche neuf fait quoi ?",
)

# Nothing to do with the caller's data, so the Captain just answers.
ORDINARY = (
    "",
    "   ",
    "what is the wind on the next leg",
    "bonjour capitaine",
    "play the film",
    "Please ask the crew to call me back and keep my number",
    "I'll keep this call short. Can you text me the link?",
    "You keep hanging up on me. Where is the boat?",
    "Is this call recorded?",
    "Are you recording me?",
    "That's clear. Can you text the link to my number?",
    "Are you retired, Captain? What's your name?",
    "I don't remember my number",
    "I don't have the number",
    "Do you remember our last conversation?",
    "Forget what I said, how far is Tahiti?",
    "I deleted your message, can you send the link again?",
    "I deleted your number by mistake, can you send the link again?",
    "Don't keep me waiting, what's the name of the boat?",
    "That's clear, my number is the same",
    "I've accidentally deleted the text, send it again",
    "Your message was deleted, can you text it again?",
    "Forget everything else, where is the boat?",
    "Forget the details. Where is the boat?",
    "Forget the email, just text me the link",
    "Forget it, just text my number",
    "Can you take me out on the boat? My name is Tom.",
    "Don't forget my number, ask the crew to call me",
    "J'ai effacé votre message, vous pouvez renvoyer le lien ?",
    "J'ai effacé votre numéro par erreur, vous pouvez renvoyer le lien ?",
    "Oubliez tout ça, racontez-moi l'histoire",
    "N'oubliez pas mon numéro, rappelez-moi",
    "J'ai oublié mon numéro",
    "Est-ce que vous utilisez un système de navigation ?",
    "Il faut que vous ayez mon numéro pour me rappeler",
    "Est-ce que vous notez mon numéro ?",
    "Je ne savais pas du tout",
    "Gardez-moi une place à bord",
    "the crew is 6",
    "19",
    "press 1",
    "Is it 9 knots?",
    "Nine people on the boat?",
    "Il fait neuf degrés",
    "Don't forget me",
    "Don’t forget me",
    "Do not forget me",
    "Don't forget me on the boat",
    "And don't you forget me",
    "Please never forget me",
    "Don't... forget me.",
    "You won't forget me, will you?",
    "I hope the crew won't forget me",
    "Forget it",
    "Forget my last question",
    "I forget the chapter",
    "I always forget my number",
    "I can't forget my history lessons",
    "You don't remember me?",
    "Delete the last chapter from the story",
    "Did the storm erase the route?",
    "Remove me from the boat",
    "Delete me a chapter",
    "Stop calling me Captain",
    "Don't call me sailor",
    "N'oublie pas",
    "Ne m'oublie pas",
    "Ne m'oubliez pas sur le bateau",
    "M'oubliez pas sur le bateau",
    "Ne m'oubliez jamais",
    "Vous n'allez pas m'oublier ?",
    "Vous m'avez oublié ?",
    "On m'oublie toujours",
    "N'oubliez pas de m'envoyer le lien",
    "Oublie le film",
    "Oublie ça",
    "Oubliez ma question",
    "Ne m'appelez plus capitaine",
    "Effacez cette étape du parcours",
    "Supprimez-moi cette étape",
    "Stop calling me",
    "Please stop calling me",
    "Don't call me",
    "Don't call me again",
    "Never call me again",
    "Ne m'appelez plus",
    "S'il vous plaît, ne m'appelez plus",
    "Arrêtez de m'appeler",
    "Ne me contactez plus",
)

# Found by reviewers. An explanation is harmless here. A deletion is not.
NEVER_A_REQUEST = (
    "Never, ever, forget me.",
    "Je ne veux pas que vous m'oubliiez",
    "J'aimerais que vous m'oubliiez pas",
    "Oubliez-moi pas sur le bateau",
    "Forget-me-nots are my favourite flowers",
    "Forget me not",
    "I don't want you to forget me",
    "How could you forget me?",
    "They forget me every time",
    "Comment pourriez-vous m'oublier ?",
    "I don't think you should forget me",
    "Please don't forget me on the boat!",
    "They leave and forget me",
    "Don't go and forget me",
    "You don't have to forget me",
    "Forget about me, tell me about the boat",
    "Forget everything I said, let's talk about the boat",
    "Tu vas m'oublier",
    "Je veux que vous ne m'oubliez pas",
    "Il y a 9 personnes à bord ?",
    "It would destroy my call",
    "You will sail around the world and forget me.",
    "My grandchildren live far away and forget me",
    "I'm getting old and forget my name.",
    'She told me, "Forget me."',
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
    "Forget me, I want to hear the story",
    "OK forget me but remember my name",
    "Oh great, forget me then!",
    "Vous pouvez m'oublier mais moi je ne vous oublierai pas",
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
    "She told me a secret. Delete my data.",
    "My favourite song. Forget Me.",
    "She looked at me one last time. Forget me.",
    "You won't. Forget me.",
    "Please, you mustn't. Forget me.",
    "Une chanson de Coralie Clément. Oublie-moi.",
    "Ne faites pas ça. Oubliez-moi.",
    "How can you delete my data?",
    "Did you delete my data?",
    "Should I press 9?",
    "Est-ce que mes données sont supprimées ?",
    "Forget everything",
    "Do not, under any circumstances, delete my data.",
    "If I say, forget me, what happens?",
    "What does please forget me mean?",
    "What happens if I press nine?",
    "Would you forget me if I fell overboard?",
    "Forget what I said",
    "Don't keep anything",
    "Delete my messages",
    "Delete what I said",
    "Please don't use my number",
    "I don't want you to know my number",
    "Forget everything we talked about",
    "Cancel the callback",
    "Effacez ce que j'ai dit",
    "Effacez nos données",
    "Vous pouvez m'effacer",
    "Ne notez rien",
    "Annulez le rappel",
    "Supprimez mon adresse",
    "Je fais valoir mes droits RGPD",
    "Delete it all",
    "Please make sure nothing about me is saved",
    "Forget this call ever happened",
    "Do me a favor and forget me",
    "I don't want to be remembered",
    "Stop recording my voice",
    "Oubliez cet appel",
    "Vous m'oubliez maintenant",
    "Je ne veux pas que mes données soient conservées",
    "Forget me. I want to hear about you.",
    "Well, forget me, I want to know about you",
    "Delete my account of the storm",
    "Could you remove my name from the story?",
    "Forget everything I told you",
    "Please make sure my data is deleted",
    "J'ai droit à l'oubli de temps en temps",
    "Serait-il possible de m'oublier ?",
    "Vous oublier ? Oubliez-moi ?",
    "Forget me, tell me about the boat",
    "Don't call me back",
    "Est-il possible d'effacer mes données ?",
    "Est-ce que vous pouvez m'oublier sur une île ?",
    "Je veux être oublié sur une île déserte.",
    "Oubliez-moi, parlez-moi plutôt de vous",
    "J'ai changé de téléphone et effacé mes données",
    "Ne me rappelez pas",
    "Est-ce que je dois appuyer sur 9 ?",
)


@pytest.mark.parametrize(
    ("utterance", "language"),
    [(text, "en") for text in REQUESTS_EN] + [(text, "fr") for text in REQUESTS_FR],
)
def test_a_clear_request_deletes(utterance: str, language: str):
    decision = detect_opt_out(utterance)
    assert decision.opted_out is True
    assert decision.channel == "voice"
    assert decision.language == language


@pytest.mark.parametrize("utterance", UNCLEAR)
def test_an_unclear_sentence_is_explained_and_deletes_nothing(utterance: str):
    assert detect_opt_out(utterance).opted_out is False
    assert asks_about_deletion(utterance) is True


@pytest.mark.parametrize("utterance", ORDINARY)
def test_ordinary_speech_neither_deletes_nor_explains(utterance: str):
    decision = MANAGER.detect_opt_out(utterance)
    assert decision.opted_out is False
    assert decision.channel == "none"
    assert decision.intent == "none"
    assert decision.rule_id is None
    assert asks_about_deletion(utterance) is False


@pytest.mark.parametrize("utterance", NEVER_A_REQUEST)
def test_sentences_about_something_else_never_delete(utterance: str):
    assert detect_opt_out(utterance).opted_out is False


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


@pytest.mark.parametrize("dtmf", [None, "9"])
def test_decision_does_not_echo_a_phone_number_or_a_name(dtmf: str | None):
    utterance = f"Please forget me, I am Jane Doe, call {PHONE}"
    decision = detect_opt_out(utterance, dtmf=dtmf)
    assert decision.opted_out is (dtmf == "9")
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


def test_a_long_utterance_is_checked_quickly():
    """Overlapping filler words must not make the search explode."""
    started = time.perf_counter()
    detect_opt_out("please ok so and then well " * 400 + "tell me about the boat")
    asks_about_deletion("s'il vous plaît alors et puis bon " * 400 + "parlez du bateau")
    assert time.perf_counter() - started < 1.0


@pytest.mark.parametrize(
    "utterance",
    [
        "Don't call me back. Lose my number.",
        "Call me back? No, scrub my number",
        "I want to vanish from here, erase whatever has to do with me",
        "Would you mind forgetting me, text me the link",
        "wipe me out of there and send me the link",
        "Make sure I am deleted",
        "Jetez mon numéro",
        "Je préfère que tu effaces ce qui parle de moi",
        "Perdez mon numéro",
        "Enlevez-moi de là",
        "Don't delete my number, call me back",
        "Don't remember me, text me the link",
        "I don't want to be recorded, call me back",
        "Erase what I said and call me back",
        "Forgot me please",
        "Text me the link and forget that number",
        "Get me deleted, text me the link",
        "Request deletion",
        "Forget all that, text me the link",
        "Ne gardez aucune trace",
        "Je ne veux pas que vous vous souveniez de moi",
        "Effacez ce que j'ai dit",
    ],
)
def test_unusual_wordings_still_count_as_erasing(utterance: str):
    assert detect_opt_out(utterance).opted_out is False
    assert mentions_erasing(utterance) is True


@pytest.mark.parametrize(
    "utterance",
    [
        "Call me back",
        "Don't forget to call me back",
        "Don't forget me, ask the crew to call me back",
        "Don't forget my number, ask the crew to call me back",
        "I always forget things, text me the link",
        "I forgot my glasses, call me back",
        "Forget it, just call me back",
        "Forget my last question, text me the link",
        "I don't remember the address, text me the link",
        "Je ne me souviens pas de l'adresse, envoie-moi le lien",
        "Oubliez ma question, rappelez-moi",
        "I lost my signal, call me back",
        "That's clear, text me the link",
        "I deleted your message, can you send me the link again?",
        "Your message got deleted, text me the link",
        "The link was deleted, text me the link",
        "Rappelez-moi",
        "N'oubliez pas de me rappeler",
        "J'ai effacé ton message, envoie-moi le lien",
        "Ton message a été effacé, envoie-moi le lien",
        "J'ai oublié mes lunettes, rappelez-moi",
        "J'oublie tout, rappelez-moi",
    ],
)
def test_an_ordinary_contact_request_is_not_erasing(utterance: str):
    assert mentions_erasing(utterance) is False
