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
    "escale suivante",
    "escales suivantes",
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
    "position du bateau",
    "position du navire",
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
    "quelqu'un",
)
_NARRATION = (
    "raconte-moi le voyage",
    "raconte moi le voyage",
    "raconte le voyage",
    "raconte-moi le film",
    "raconte le film",
    "tell me about the voyage",
    "tell me the voyage",
    "tell me about the film",
    "play the expedition film",
    "play the film",
)
_PUBLIC_LINK = (
    "send me the link",
    "send the link",
    "text me the link",
    "envoie-moi le lien",
    "envoie moi le lien",
    "envoie le lien",
    "envoies-moi le lien",
    "envoies moi le lien",
)
# ETA, marina, and zone questions are not in the vendored logbook.
# Named stops stay on get_stop_details; these phrases are the gap.
_UNAVAILABLE = (
    "eta",
    "estimated time of arrival",
    "estimated arrival",
    "heure d arrivee",
    "heure d arrivée",
    "marina",
    "marinas",
    "restricted zone",
    "navigation zone",
    "no go zone",
    "zone interdite",
    "zone de navigation",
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


def wants_narration(text: str) -> bool:
    """True when the caller asks the Captain to tell the voyage."""

    return _contains(normalize_utterance(text), _NARRATION)


def unavailable_topic(text: str) -> bool:
    """True when the caller asks for ETA, marina, or zone data we do not have."""

    return _contains(normalize_utterance(text), _UNAVAILABLE)


def wants_public_link(text: str) -> bool:
    """True when the caller asks for the public expedition page by SMS."""

    return _contains(normalize_utterance(text), _PUBLIC_LINK)


def wants_handoff(text: str) -> bool:
    """True when the caller asks for a person rather than the Captain.

    Matching is by whole word or phrase. ``crew`` inside ``screwdriver`` and
    ``human`` inside ``humanity`` do not ask for a handoff.
    """

    return _contains(normalize_utterance(text), _HANDOFF)
