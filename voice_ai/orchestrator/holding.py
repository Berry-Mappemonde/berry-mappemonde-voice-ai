"""Short, interruptible introductions for a model turn, separate from call history."""

from __future__ import annotations

import random

from voice_ai.narration.pacing import normalize_spoken

INTRODUCTIONS = {
    "en": (
        (
            "We have your question. We're waking the Captain to answer it. "
            "Berry-Mappemonde is planning a sailing expedition to connect Berry, "
            "in the heart of France, with the French overseas territories."
        ),
        (
            "Thank you for your question. We're waking the Captain to answer you. "
            "Our association, Berry-Mappemonde, is preparing a sailing voyage "
            "to link Berry with the French overseas territories."
        ),
        (
            "Your question has reached us. We're waking the Captain to answer it. "
            "With Berry-Mappemonde, we hope to bring Berry and the French overseas "
            "territories closer together through a sailing expedition."
        ),
    ),
    "fr": (
        (
            "Nous avons reçu votre question. Nous réveillons le Captain pour vous répondre. "
            "Berry-Mappemonde prépare une expédition à la voile pour relier le Berry, "
            "au cœur de la France, aux territoires d'outre-mer."
        ),
        (
            "Merci pour votre question. Nous réveillons le Captain pour qu'il vous réponde. "
            "Notre association, Berry-Mappemonde, prépare un voyage à la voile "
            "pour relier le Berry aux territoires d'outre-mer."
        ),
        (
            "Votre question nous est bien parvenue. Nous réveillons le Captain pour y répondre. "
            "Avec Berry-Mappemonde, nous souhaitons rapprocher le Berry et les territoires "
            "d'outre-mer grâce à une expédition à la voile."
        ),
    ),
}

CONTINUATION = {
    "en": (
        "Our association is based in Saint-Maur, in central France. "
        "The Berry-Mappemonde sailing expedition aims to link Berry with the "
        "French overseas territories."
    ),
    "fr": (
        "Notre association est basée à Saint-Maur, dans l'Indre. "
        "L'expédition à la voile Berry-Mappemonde veut relier le Berry aux territoires d'outre-mer."
    ),
}


def introduction(language: str, previous: str) -> str:
    """Vary the first choice across calls, then avoid immediate repeats within a call."""
    return random.choice([line for line in INTRODUCTIONS[language] if line != previous])


def is_holding_speech(text: str, language: str) -> bool:
    """An interrupt can report only the current sentence, or a prefix of it."""
    heard = normalize_spoken(text)
    return bool(heard) and any(
        heard in normalize_spoken(line)
        for line in (*INTRODUCTIONS[language], CONTINUATION[language])
    )
