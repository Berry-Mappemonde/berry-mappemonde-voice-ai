"""Pick a Track 1 tool from a caller utterance.

The choice is a fixed phrase list. No language model is called and no
socket is opened.
"""

from __future__ import annotations

_NEXT_STOP = (
    "next stop",
    "next stops",
    "prochaine escale",
    "prochaines escales",
)
_FILM = (
    "film chapter",
    "this chapter",
    "the chapter",
    "chapitre",
    "the film",
    "du film",
    "le film",
)
_EXPEDITION = (
    "expedition fact",
    "expedition facts",
    "how long is the route",
    "route length",
    "nautical miles",
    "milles nautiques",
    "faits de l expedition",
    "faits de l'expedition",
)
_WEATHER = (
    "where is the boat",
    "where is the ship",
    "boat position",
    "position of the boat",
    "weather",
    "the wind",
    "wave height",
    "sea state",
    "ou est le bateau",
    "où est le bateau",
    "meteo",
    "météo",
    "le vent",
    "la houle",
)
# Longer phrases first so "la rochelle" does not steal a return call.
_STOPS = (
    ("la rochelle return", "la-rochelle-return"),
    ("pointe-à-pitre", "pointe-a-pitre"),
    ("pointe-a-pitre", "pointe-a-pitre"),
    ("pointe a pitre", "pointe-a-pitre"),
    ("fort-de-france", "fort-de-france"),
    ("fort de france", "fort-de-france"),
    ("saint-pierre", "saint-pierre"),
    ("saint pierre", "saint-pierre"),
    ("saint-gilles", "saint-gilles"),
    ("saint gilles", "saint-gilles"),
    ("mata-utu", "mata-utu"),
    ("mata utu", "mata-utu"),
    ("la rochelle", "la-rochelle"),
    ("ajaccio", "ajaccio"),
    ("gustavia", "gustavia"),
    ("marigot", "marigot"),
    ("cayenne", "cayenne"),
    ("halifax", "halifax"),
    ("papeete", "papeete"),
    ("nouméa", "noumea"),
    ("noumea", "noumea"),
    ("dzaoudzi", "dzaoudzi"),
    ("tromelin", "tromelin"),
    ("europa", "europa"),
    ("cape verde", "cape-verde-mpa"),
)
_HANDOFF = (
    "crew",
    "human",
    "equipage",
    "équipage",
    "un humain",
    "une personne",
)


def normalize_utterance(text: str) -> str:
    """Case-fold and turn punctuation into spaces so phrase checks stay stable."""

    cleaned = []
    for char in text.casefold():
        if char.isalnum() or char in {"-", "'"}:
            cleaned.append(char)
        else:
            cleaned.append(" ")
    return " ".join("".join(cleaned).replace("'", " ").split())


def _contains(text: str, phrases: tuple[str, ...]) -> bool:
    padded = f" {text} "
    for phrase in phrases:
        folded = normalize_utterance(phrase)
        if f" {folded} " in padded:
            return True
    return False


def stop_id(text: str) -> str | None:
    """Return a vendored stop id named in ``text``, if one is."""

    folded = normalize_utterance(text)
    padded = f" {folded} "
    for phrase, identifier in _STOPS:
        if f" {normalize_utterance(phrase)} " in padded:
            return identifier
    return None


def select_tool(text: str) -> str | None:
    """Return the Track 1 tool name for ``text``, or ``None`` when none fits."""

    folded = normalize_utterance(text)
    if _contains(folded, _NEXT_STOP):
        return "get_next_stops"
    if stop_id(folded) is not None:
        return "get_stop_details"
    if _contains(folded, _FILM):
        return "get_film_chapter_info"
    if _contains(folded, _EXPEDITION):
        return "get_expedition_facts"
    if _contains(folded, _WEATHER):
        return "get_boat_position_and_weather"
    return None


def wants_handoff(text: str) -> bool:
    """True when the caller asks for a person rather than the Captain."""

    folded = normalize_utterance(text)
    return any(phrase in folded for phrase in _HANDOFF)
