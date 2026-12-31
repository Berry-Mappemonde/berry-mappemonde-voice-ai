"""Phrase routing for position, the next stop, narration, and handoff."""

from __future__ import annotations

import asyncio

import pytest

from voice_ai.orchestrator.routing import (
    select_tool,
    unavailable_topic,
    wants_handoff,
    wants_narration,
    wants_pressure,
    wants_public_link,
)


def test_position_next_stop_and_voyage_phrases() -> None:
    assert select_tool("Quelle est la position du bateau ?") == "get_boat_position_and_weather"
    assert select_tool("Quelle est l'escale suivante ?") == "get_next_stops"
    assert wants_narration("Raconte-moi le voyage.")
    assert wants_narration("Raconte le voyage.")
    assert wants_narration("Tell me the voyage.")
    assert wants_narration("Tell me about the voyage.")
    assert wants_narration("Captain, play the expedition film.")
    assert select_tool("Tell me about the voyage.") is None


def test_handoff_matches_words_not_substrings() -> None:
    assert wants_handoff("Please get the crew.")
    assert wants_handoff("I want un humain.")
    assert wants_handoff("Passez-moi l'équipage.")
    assert wants_handoff("Je veux parler à quelqu'un.")
    assert wants_handoff("I need a human.") is True
    assert wants_handoff("Use a screwdriver on the hatch.") is False
    assert wants_handoff("Humanity is watching the voyage.") is False
    assert wants_handoff("How many crew members are on board?") is False
    assert wants_handoff("Combien de membres d’équipage sont à bord ?") is False


def test_eta_marina_and_zone_are_unavailable_topics() -> None:
    assert unavailable_topic("What is the ETA?")
    assert unavailable_topic("Which marina are we using?")
    assert unavailable_topic("Are we in a restricted zone?")
    assert unavailable_topic("Quelle est l'heure d'arrivée ?")
    assert unavailable_topic("Where is the boat?") is False
    assert wants_public_link("Envoie-moi le lien.")
    assert wants_public_link("Send me the link.")
    assert wants_public_link("Where is the boat?") is False


@pytest.mark.parametrize(
    "text",
    [
        "What's the air pressure?",
        "What is the pressure?",
        "What does the barometer say?",
        "Quelle est la pression ?",
        "Quelle est la pression atmosphérique ?",
        "Que dit le baromètre ?",
        "What's the weather, and the pressure?",
        "Donne-moi la météo et la pression.",
        "And the pressure?",
        "What's the current pressure?",
        "How high is the pressure?",
        "Tell me the pressure, please.",
        "What's the pressure like today, Captain?",
        "Et la pression ?",
        "C'est quoi la pression ?",
        "Donne-moi la pression.",
        "Quel est la pression ?",
        "Quelle est la pression en ce moment, capitaine ?",
        "Quelle est la pression de l'air ?",
        "Quelle est la pression barométrique ?",
        "Quelle est la pression, s'il vous plait ?",
        "Dis-moi quelle est la pression.",
        "Tu peux me dire la pression ?",
        "Merci. Et la pression ?",
        "What is the pressure at the moment?",
        "What's the pressure out there?",
        "What's the pressure in hectopascals?",
        "Um, what's the pressure?",
        "Could you tell me the pressure?",
        "Can you tell me what the pressure is?",
        "Thanks. And the pressure?",
    ],
)
def test_a_pressure_question_reaches_the_weather_tool(text: str) -> None:
    assert select_tool(text) == "get_boat_position_and_weather"
    assert wants_pressure(text)


@pytest.mark.parametrize("text", ["Where is the boat?", "Quel temps ? La météo ?", "How is the wind?"])
def test_an_ordinary_weather_question_does_not_ask_for_pressure(text: str) -> None:
    assert not wants_pressure(text)


@pytest.mark.parametrize(
    "text",
    [
        "Are you under pressure?",
        "How does the crew handle pressure?",
        "What is the pressure like on the crew?",
        "What's the pressure on you as captain?",
        "What is the pressure like on board?",
        "Et la pression à bord ?",
        "Tu as la pression ?",
        "Quelle est la pression sur l'équipage ?",
        "Quelle est la pression que tu ressens ?",
    ],
)
def test_figurative_pressure_does_not_open_the_weather_tool(text: str) -> None:
    assert select_tool(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "Where’s the boat now?",
        "Wheres the boat",
        "Where's the ship right now, please?",
        "Where is your boat?",
        "Hi Captain, um, where's your boat at the moment?",
        "Can you tell me where the boat is?",
        "Do you know where your boat is now?",
        "Where exactly is the boat?",
        "Where is the catamaran?",
        "What's the boat's position?",
        "What is the boat's current location?",
        "The boat's position, please.",
        "I'd like to know where the boat is.",
        "Good morning, Captain. Where's your boat?",
        "What's the current position of the yacht?",
        "Can you give me the position of your boat?",
        "Où se trouve le bateau ?",
        "Où se trouve actuellement votre bateau ?",
        "Où est votre bateau ?",
        "Où est ton bateau en ce moment ?",
        "Où est-ce que se trouve le bateau ?",
        "Où est-ce que le bateau se trouve ?",
        "Il est où, le bateau ?",
        "Le bateau est où maintenant ?",
        "Bonjour capitaine, pouvez-vous me dire où se trouve le bateau, s'il vous plaît ?",
        "Quelle est la position actuelle du bateau ?",
        "Quelle est la position de votre bateau ?",
        "Je voudrais savoir où se trouve le bateau.",
        "Est-ce que vous pouvez me dire où se trouve le bateau ?",
        "Dites-moi où votre bateau se trouve.",
        "C'est où, le bateau ?",
        "C'est quoi la position de votre bateau ?",
        "Bonsoir, où est le voilier ?",
    ],
)
def test_another_way_to_ask_for_the_position(text: str) -> None:
    assert select_tool(text) == "get_boat_position_and_weather"


@pytest.mark.parametrize(
    "text",
    [
        "What's the next port?",
        "Next port?",
        "What is your next port of call, Captain?",
        "And the next port?",
        "Can you tell me what the next port is?",
        "What are the next ports?",
        "Which port is next?",
        "What's the next stopover?",
        "What's your next destination?",
        "How about the next port?",
        "What's the next harbour?",
        "Quelle est la prochaine étape ?",
        "La prochaine étape, s'il vous plaît.",
        "C'est quoi, la prochaine étape ?",
        "Quelles sont les prochaines étapes du voyage ?",
        "Quelle est l'étape suivante ?",
        "Donnez-moi la prochaine étape.",
        "Et la prochaine étape ?",
        "Quel est le prochain port ?",
        "Quel est le prochain arrêt ?",
        "Quelle est votre prochaine destination ?",
        "La prochaine étape, c'est où ?",
        "La prochaine étape c'est quoi ?",
    ],
)
def test_another_way_to_ask_for_the_next_stop(text: str) -> None:
    assert select_tool(text) == "get_next_stops"


@pytest.mark.parametrize(
    "text",
    [
        # Another question about the boat.
        "Where's the boat from?",
        "Where's the boat... going after that?",
        "My dad asked, where's the boat, and I didn't know.",
        "Where's the boat going after that?",
        "Where is your boat registered?",
        "Where's your boat's engine?",
        "What time is it where the boat is?",
        "Are there sharks where the boat is?",
        "The boat's position, how do you measure it?",
        "Où se trouve le bateau de secours ?",
        "Quelle heure est-il là où se trouve le bateau ?",
        "Où est votre bateau, en hiver ?",
        # Another "next", or another "étape".
        "What will you do at the next port?",
        "Do I need a visa for the next port?",
        "What's the next step?",
        "Quelle est la prochaine étape du projet ?",
        "Quelle est la prochaine étape pour adhérer ?",
        "Quelle est la prochaine étape, pour adhérer ?",
        "J'ai rempli le formulaire. Quelle est la prochaine étape ?",
        "Que ferez-vous à la prochaine étape ?",
        "Combien de temps dure la prochaine étape ?",
        "La prochaine étape, vous la redoutez ?",
        # The Captain is an AI: where he is has no answer here yet.
        "Where are you now?",
        "Where are you?",
        "Où êtes-vous ?",
        "Où es-tu maintenant ?",
        "What is your position?",
    ],
)
def test_a_close_wording_leaves_other_questions_alone(text: str) -> None:
    assert select_tool(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "Quel temps fait-il ?",
        "Il fait quel temps ?",
        "quel temps fait il",
        "Quel temps fait-t-il ?",
        "Quelle temps fait t-il dehors ?",
        "Quels temps fait-il à bord ?",
        "Il fait quel temps en ce moment sur le bateau ?",
        "Quel temps il fait ?",
        "Quel temps fait-il aujourd'hui ?",
        "Il fait quel temps en mer ?",
        "Bonjour capitaine, quel temps fait-il là-bas ?",
        "Dites-moi quel temps il fait, s'il vous plaît.",
        "Quel temps est-ce qu'il fait en ce moment ?",
        "Quel temps fait-il là où se trouve le bateau ?",
    ],
)
def test_a_french_weather_question_reaches_the_weather_tool(text: str) -> None:
    assert select_tool(text) == "get_boat_position_and_weather"


@pytest.mark.parametrize("text", ["Quel temps fait-il ?", "Il fait quel temps ?"])
def test_a_french_weather_question_is_answered_without_the_model(
    orchestrator, fake_llm, text: str
) -> None:
    orchestrator.switch_language("fr")
    turn = asyncio.run(orchestrator.handle_utterance(text, caller_id="client:web", call_id="CA1"))
    assert "Les vagues" in turn.text
    assert "vent" in turn.text
    assert fake_llm.calls == []


@pytest.mark.parametrize(
    "text",
    [
        "Combien de temps dure le voyage ?",
        "Il faut combien de temps ?",
        "Depuis combien de temps naviguez-vous ?",
        "Quel est le temps de trajet ?",
        "Quel temps vous faut-il pour arriver ?",
        "Vous avez le temps ?",
        "Le temps",
        # The report is about now, and about where the boat is.
        "Quel temps fera-t-il demain ?",
        "Quel temps fait-il à Paris ?",
        "Il fait quel temps en hiver ?",
    ],
)
def test_the_word_temps_alone_is_not_about_the_weather(text: str) -> None:
    assert select_tool(text) is None


def test_a_close_wording_takes_nothing_from_another_answer() -> None:
    for text in (
        "Where's the boat? I want to speak to the crew.",
        "Where's your boat? I want to talk to someone from the crew.",
        "What's the next port? And what's the ETA?",
        "Where's your boat? Send me the link.",
        "Où se trouve le bateau ? Envoyez-moi le lien.",
        "Quelle est la prochaine étape ? Raconte-moi le voyage.",
        "What's the next port? Tell me the story in 3 minutes.",
        "What's the next port? Speak French please.",
    ):
        assert select_tool(text) is None, text
    assert select_tool("What's the next port? Is it Halifax?") == "get_stop_details"
