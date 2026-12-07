"""Phrase routing for position, the next stop, narration, and handoff."""

from __future__ import annotations

from voice_ai.orchestrator.routing import (
    select_tool,
    unavailable_topic,
    wants_handoff,
    wants_narration,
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
