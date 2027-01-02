"""A refused call, transfer or text is not a request for one."""

from __future__ import annotations

import pytest

from voice_ai.orchestrator.routing import refuses_text, wants_handoff, wants_public_link


@pytest.mark.parametrize(
    "text",
    [
        "Don't call me back",
        "dont call me back",
        "Please do not call me back.",
        "Never call me back",
        "You don't need to call me back",
        "No need to call me back",
        "I don't want you to call me back",
        "I don't want the crew to call me back",
        "I'd rather you didn't call me back",
        "I don't want to talk to the crew",
        "I would rather not talk to the crew",
        "I no longer want to speak to a human",
        "I didn't request a callback",
        "Don't text me the link",
        "I don't want you to send me the link",
        "Ne me rappelez pas",
        "Rappelez-moi pas",
        "Je ne veux pas parler à l'équipage",
        "Je veux pas parler à quelqu'un",
        "Je ne veux plus parler à un humain",
        "Pas besoin de parler à l'équipage",
        "Je n'ai pas envie de parler à une personne",
        "Ne m'envoie pas le lien",
        "Je ne veux pas que tu envoies le lien",
    ],
)
def test_a_refusal_is_not_a_request(text: str) -> None:
    assert wants_handoff(text) is False
    assert wants_public_link(text) is False


@pytest.mark.parametrize(
    "text",
    [
        "Don't forget to call me back",
        "Why don't you call me back?",
        "Please don't hesitate to call me back",
        "Can't you call me back?",
        "I'm not happy, call me back",
        "I don't want the film, I want to talk to the crew",
        "I don't want the film I want to talk to the crew",
        "Not the story but talk to the crew",
        "Don't text me the link, call me back",
        "N'oubliez pas, rappelez-moi",
        "Je ne veux pas le film, je veux parler à l'équipage",
        "Pourquoi pas parler à l'équipage ?",
        "Rappelez-moi, pas maintenant mais demain",
        "Rappelez-moi plus tard",
        "Je veux parler à l'équipage plus tard",
        "Je ne comprends pas rappelez-moi",
        "The crew didn't call me back",
    ],
)
def test_a_request_next_to_a_negative_word_still_counts(text: str) -> None:
    assert wants_handoff(text) is True


def test_only_the_refused_half_is_dropped() -> None:
    assert wants_public_link("Envoie-moi le lien plus tard") is True
    assert wants_public_link("You didn't send me the link") is True
    assert wants_public_link("Ça ne marche pas envoie-moi le lien") is True
    assert wants_public_link("Don't text me the link, call me back") is False
    assert wants_public_link("Don't call me back, text me the link") is True
    assert wants_public_link("don't call me back text me the link") is True
    assert wants_handoff("Don't call me back, text me the link") is False


@pytest.mark.parametrize(
    ("text", "refused"),
    [
        ("I want to donate but don't text me", True),
        ("I want to pay. Don't send me anything.", True),
        ("Je veux faire un don, ne m'envoyez rien", True),
        ("Je veux faire un don, pas de SMS", True),
        ("I want to donate", False),
        ("I don't want to pay by phone, text me the link", False),
        ("Je veux faire un don", False),
    ],
)
def test_a_refused_text(text: str, refused: bool) -> None:
    assert refuses_text(text) is refused
