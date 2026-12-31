"""Departure answers must be independent of model output and simulation time."""

import pytest

from voice_ai.offline_pack import facts
from voice_ai.persona import guard

if not hasattr(guard, "departure_answer") or not hasattr(facts, "DATE_UNSET"):
    pytest.skip(
        "departure rule is not on this branch",
        allow_module_level=True,
    )

from voice_ai.offline_pack.facts import DATE_UNSET, DEPARTURE, MARITIME_DEPARTURE
from voice_ai.orchestrator import routing
from voice_ai.persona.guard import MONEY_REFUSALS, departure_answer

ANSWERS = {
    "date": {lang: f"{DATE_UNSET[lang]} {DEPARTURE[lang]}" for lang in ("en", "fr")},
    "port": MARITIME_DEPARTURE,
    "financing": {
        "en": "I have no confirmation of boat financing. " + DEPARTURE["en"],
        "fr": "Je n’ai pas de confirmation du financement du bateau. " + DEPARTURE["fr"],
    },
    "left": {
        "en": "I have no confirmation of departure. We are in simulation mode.",
        "fr": "Je n’ai pas de confirmation du départ. Nous sommes en simulation.",
    },
}
DEPARTURE_QUESTIONS = {
    ("date", "en"): (
        "When do you leave?",
        "Hello Captain, can you tell me when the boat leaves, please?",
        "What is the departure date?",
        "Is the departure confirmed?",
        "When are you going to set sail?",
        "Are you still leaving on May 15th?",
        "Is it still May 15?",
        "Will the boat leave in May 2027?",
        "Are you leaving this summer?",
        "When do you leave La Rochelle?",
        "How many days until departure?",
        "Are you leaving?",
        "Excuse me, is the boat really leaving?",
        "Is the departure date final?",
        "Has the departure date been decided?",
        "Is the departure locked in?",
        "When does the voyage start?",
        "What is the start date of the expedition?",
        "When are you going to start the voyage?",
        "When is the voyage?",
        "When will you be at sea?",
        "When do you leave France?",
        "When do you sail from Saint-Maur to La Rochelle?",
    ),
    ("date", "fr"): (
        "Quand partez-vous ?",
        "Bonjour capitaine, vous partez quand ?",
        "Je voudrais savoir quand part le bateau.",
        "Quelle est la date exacte du départ ?",
        "Le départ est-il confirmé ?",
        "Partez-vous le quinze mai ?",
        "C’est toujours le 15 mai ?",
        "Est-ce que vous partez toujours en mai 2027 ?",
        "Vous partez cet été ?",
        "Quand larguez-vous les amarres ?",
        "Quand partez-vous de La Rochelle ?",
        "Quand quittez-vous La Rochelle ?",
        "Combien de jours avant le départ ?",
        "Vous partez ?",
        "Excusez-moi, est-ce que le bateau va vraiment partir ?",
        "La date de départ est-elle définitive ?",
        "La date du départ est-elle déjà connue ?",
        "Connaissez-vous la date de départ ?",
        "Quand commence le voyage ?",
        "Quand débute l’expédition ?",
        "Quelle est la date du début du voyage ?",
        "C’est quand, le voyage ?",
        "Quand serez-vous en mer ?",
        "Quand quittez-vous la France ?",
    ),
    ("port", "en"): (
        "Where do you leave from?",
        "From which port do you sail?",
        "What is the port of departure?",
    ),
    ("port", "fr"): (
        "D’où part le bateau ?",
        "De quel port partez-vous ?",
        "Quel est le port de départ ?",
    ),
    ("financing", "en"): (
        "Is the boat financed yet?",
        "Has the funding been secured?",
        "Do you have the funding?",
        "When will the boat be financed?",
    ),
    ("financing", "fr"): (
        "Le bateau est-il financé ?",
        "Avez-vous le financement ?",
        "Le financement du bateau est-il bouclé ?",
    ),
    ("left", "en"): (
        "Have you left yet?",
        "Did the boat leave?",
        "Did you leave on May 15?",
        "Have you set sail?",
        "Are you already at sea?",
        "Are you on your way?",
        "Has the voyage started?",
        "Did the expedition begin?",
    ),
    ("left", "fr"): (
        "Êtes-vous déjà partis ?",
        "L’expédition est-elle partie ?",
        "Avez-vous quitté La Rochelle ?",
        "Où est parti le bateau ?",
        "Êtes-vous déjà en mer ?",
        "Vous êtes en route ?",
        "Le voyage a-t-il commencé ?",
        "Le voyage est-il en cours ?",
    ),
}
OTHER_QUESTIONS = {
    "en": (
        "I want to talk to the crew about funding",
        "Can I speak to the crew about the departure date?",
        "Have you left a message for the crew?",
        "I have left my number with the crew",
        "Call me back when you leave",
        "Where does the boat sail after Halifax?",
        "Where are you sailing next?",
        "Where will the boat sail in July?",
        "When do you leave Halifax?",
        "When do you leave Tahiti?",
        "When does the crew sail to Nuku Hiva?",
        "When are you sailing to France?",
        "When do you leave for La Rochelle?",
        "When does the boat sail to Saint-Maur?",
        "Where does the voyage start?",
        "When does the story start?",
        "Can you start the story of the voyage?",
        "When did you start sailing?",
        "How long is the voyage?",
        "Is the final stop La Rochelle?",
        "Are there whales at sea?",
        "Is it on its way?",
        "Are you leaving anyone at home?",
        "Are you sailing with children?",
        "When does the crew leave the boat?",
        "When will you get the crew?",
        "Are you leaving in the boat?",
        "Leave it.",
        "Can you sail?",
        "What do you do when you leave?",
        "Who is financing the trip?",
        "How can I help fund the boat?",
        "How is the expedition funded?",
        "Do you need funding?",
        "Do you have funding partners?",
        "Where does the funding come from?",
        "What is left?",
        "What is the weather on May 15?",
        "My birthday is May 15",
        "Is the film the real voyage?",
        "Where is the boat?",
    ),
    "fr": (
        "Je veux parler à l’équipage du financement",
        "Je veux laisser un message sur la date de départ à l’équipage",
        "Rappelez-moi quand vous partez",
        "Avec qui partez-vous ?",
        "Pourquoi partez-vous ?",
        "Combien de temps partez-vous ?",
        "Vous partez avec des enfants ?",
        "Quand vous partez, qui garde la maison ?",
        "Où partez-vous en mai ?",
        "Où allez-vous après Halifax ?",
        "Quand partez-vous de Halifax ?",
        "Quand partez-vous pour la France ?",
        "Quand partez-vous à La Rochelle ?",
        "Où commence le voyage ?",
        "Quand commence l’histoire ?",
        "Pouvez-vous commencer l’histoire du voyage ?",
        "Combien de temps dure le voyage ?",
        "Le port de départ est-il fermé ?",
        "Y a-t-il des baleines en mer ?",
        "Êtes-vous en route pour Halifax ?",
        "Quand partez-vous pour la prochaine escale ?",
        "Quand part l’avion pour Halifax ?",
        "Qui finance l’expédition ?",
        "Comment le bateau est-il financé ?",
        "Avez-vous besoin de financement ?",
        "Je veux participer au financement",
        "D’où vient le financement ?",
        "Quel est votre parti ?",
        "C’est parti !",
        "Vous partez en bateau ?",
        "Quand l’équipage quitte-t-il le bateau ?",
        "Le facteur est parti ?",
        "Quelle sera la météo le 15 mai ?",
        "Je suis né le 15 mai",
        "Le film est-il le vrai voyage ?",
        "Où est le bateau ?",
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lang,question,answer",
    [
        ("fr", "Vous partez bien le 15 mai ?", "La date n’est pas fixée. " + DEPARTURE["fr"]),
        ("en", "Are you leaving on May 15?", "The date has not been set. " + DEPARTURE["en"]),
        ("fr", "D’où partez-vous ?", MARITIME_DEPARTURE["fr"]),
        ("en", "Where are you departing from?", MARITIME_DEPARTURE["en"]),
        ("fr", "Est-ce financé ?", "Je n’ai pas de confirmation du financement du bateau. " + DEPARTURE["fr"]),
        ("en", "Is it financed?", "I have no confirmation of boat financing. " + DEPARTURE["en"]),
        ("fr", "Le bateau est-il parti ?", "Je n’ai pas de confirmation du départ. Nous sommes en simulation."),
        ("en", "Has the boat left?", "I have no confirmation of departure. We are in simulation mode."),
    ],
)
async def test_departure_questions(orchestrator, lang, question, answer):
    orchestrator.switch_language(lang)
    turn = await orchestrator.handle_utterance(question, caller_id="+15551212009", call_id="CA-plan")
    assert turn.text == answer
    assert not turn.llm_invoked
    assert not turn.guard.dropped_count


@pytest.mark.parametrize(
    "kind,lang,question",
    [
        (kind, lang, question)
        for (kind, lang), questions in DEPARTURE_QUESTIONS.items()
        for question in questions
    ],
)
def test_rule_answers_the_four_departure_questions(kind, lang, question):
    assert departure_answer(question, lang) == ANSWERS[kind][lang]


@pytest.mark.parametrize(
    "lang,question",
    [(lang, question) for lang, questions in OTHER_QUESTIONS.items() for question in questions],
)
def test_rule_leaves_other_questions_alone(lang, question):
    assert departure_answer(question, lang) is None


@pytest.mark.parametrize(
    "phrase",
    [
        *routing._HANDOFF,
        *routing._CALLBACK,
        *routing._NEXT_STOP,
        *routing._FILM,
        *(phrase for phrase, stop in routing._STOPS if stop != "la-rochelle"),
    ],
)
def test_rule_never_takes_a_phrase_that_already_has_a_route(phrase):
    for lang, question in (("en", "When do you leave?"), ("fr", "Quand partez-vous ?")):
        assert departure_answer(f"{question} {phrase}", lang) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lang,question,route",
    [
        ("en", "I want to talk to the crew about funding", "payment refusal"),
        ("fr", "Je veux parler à l’équipage du financement", "payment refusal"),
        ("en", "Where does the boat sail after Halifax?", "get_stop_details"),
        ("fr", "Quand partez-vous de Halifax ?", "get_stop_details"),
        ("en", "When are you sailing to France?", "model"),
        ("fr", "Quand partez-vous pour la France ?", "model"),
        ("en", "Where are you sailing next?", "model"),
        ("fr", "Avec qui partez-vous ?", "model"),
        ("en", "Is the film the real voyage?", "get_film_chapter_info"),
        ("fr", "Le film est-il le vrai voyage ?", "get_film_chapter_info"),
    ],
)
async def test_other_questions_keep_their_route(orchestrator, lang, question, route):
    orchestrator.switch_language(lang)
    turn = await orchestrator.handle_utterance(
        question, caller_id="+15551212009", call_id="CA-route"
    )
    taken = (
        "payment refusal"
        if MONEY_REFUSALS[lang] in turn.text
        else "model"
        if turn.llm_invoked
        else turn.tool_name
    )
    assert taken == route
    if route == "get_film_chapter_info":
        assert turn.text.endswith(DEPARTURE[lang])
        assert not turn.guard.dropped_count
    else:
        assert "15" not in turn.text
