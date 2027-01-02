"""Pick a Track 1 tool from a caller utterance.

The choice is a fixed phrase list. No language model is called and no
socket is opened. Requested narration length is the same kind of list:
digits and spelled minutes, short and full phrases, in French and English.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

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
    "air pressure",
    "atmospheric pressure",
    "barometric pressure",
    "barometer",
    "pression atmosphérique",
    "pression atmospherique",
    "pression barométrique",
    "pression barometrique",
    "pression de l air",
    "baromètre",
    "barometre",
)
# Asked for inside a weather question. Alone, these words may be figurative.
_PRESSURE = ("pressure", "barometer", "pression", "baromètre", "barometre")
# The question must end there: "what is the pressure on the crew" is not about the air.
_PRESSURE_QUESTIONS = (
    re.compile(
        r"(?:(?:and|so|um|uh|ok|okay|yes|thanks|thank you|captain|please) )*"
        r"(?:(?:(?:can|could) you )?(?:tell|give) me )?"
        r"(?:(?:what|how)(?: high| low)?(?: is| s| about)? )?"
        r"(?:the )?(?:current )?pressure(?: is)?"
        r"(?: (?:like|now|right now|at the moment|today|outside|out there|in hectopascals"
        r"|captain|please))*"
    ),
    re.compile(
        r"(?:(?:et|alors|euh|ok|oui|merci|capitaine) )*"
        r"(?:(?:tu peux|vous pouvez|peux-tu|pouvez-vous) me (?:dire|donner) "
        r"|(?:donne|donnez|dis|dites)[- ]moi )?"
        r"(?:quel(?:le)? est |c est quoi )?"
        r"(?:la )?pression(?: actuelle)?"
        r"(?: (?:maintenant|actuellement|en ce moment|aujourd hui|dehors"
        r"|capitaine|s il (?:te|vous) pla[iî]t))*"
    ),
)
# Other ways to ask the two questions the call page suggests. Nothing else may be said,
# so "where's the boat from" and "la prochaine étape du projet" are left alone. Matched
# without accents or hyphens.
_BOAT_EN = r"(?:the|your) (?:boat|ship|yacht|catamaran)"
_BOAT_FR = r"(?:le|votre|ton) (?:bateau|navire|voilier|catamaran)"
_NOW_FR = r"(?:maintenant|actuellement|en ce moment|exactement)"
_POSITION_ASKED = (
    rf"where(?: exactly)?(?: is| s|s) {_BOAT_EN}",
    rf"where {_BOAT_EN} is",
    rf"(?:what(?: is| s|s) )?{_BOAT_EN} s (?:current |exact )?(?:position|location)",
    rf"(?:what(?: is| s|s) )?the (?:current |exact )?(?:position|location) of {_BOAT_EN}",
    rf"(?:il est ou|c est ou|ou (?:est|se trouve|se situe)(?: {_NOW_FR})?) {_BOAT_FR}",
    rf"ou est ce que (?:se trouve {_BOAT_FR}|{_BOAT_FR} (?:est|se trouve))",
    rf"ou {_BOAT_FR} se trouve",
    rf"{_BOAT_FR} (?:il )?(?:est|se trouve) ou",
    (
        r"(?:(?:quelle est|c est quoi) )?(?:la )?position (?:actuelle |exacte )?"
        r"(?:du|de votre|de ton) (?:bateau|navire|voilier|catamaran)"
    ),
)
_NEXT_EN = r"(?:the |your )?next (?:ports?(?: of call)?|harbou?rs?|stopovers?|destinations?)"
_NEXT_FR = (
    r"(?:(?:la|le|les|l|votre|vos|ta|ton|tes) )?"
    r"(?:prochaine?s? (?:etapes?|escales?|destinations?|ports?|arrets?)"
    r"|(?:etape|destination|port|arret)s? suivante?s?)"
    r"(?: (?:du (?:voyage|bateau|parcours)|de (?:l expedition|la route|votre (?:voyage|route))))?"
)
_NEXT_STOP_ASKED = (
    rf"(?:(?:what|which|where)(?: is| s|s| are) |(?:what|how) about )?{_NEXT_EN}",
    rf"what {_NEXT_EN} (?:is|are)",
    r"(?:what|which) (?:port|stop|stopover) (?:is|comes) next",
    r"(?:(?:quel(?:le)?s? (?:est|sont|sera|seront)|c est (?:quoi|ou)|ou (?:est|se trouve)) )?"
    + _NEXT_FR,
    rf"{_NEXT_FR} c est (?:quoi|ou)",
)
_BEFORE = (
    r"(?:(?:and|so|um|uh|er|well|yeah|yes|right|ok|okay|alright|thanks|thank you|captain|please"
    r"|hi|hello|hey|there|good (?:morning|evening)|excuse me"
    r"|et|alors|euh|ben|bon|oui|donc|merci|capitaine|bonjour|bonsoir|excusez moi"
    r"|s il (?:te|vous) plait) )*"
    r"(?:(?:(?:can|could) you )?(?:please )?(?:tell|give) me |do you know "
    r"|i (?:want|would like|d like) to know |(?:je (?:veux|voudrais)|j aimerais) savoir "
    r"|(?:est ce que )?(?:tu peux|vous pouvez|peux tu|pouvez vous|pourriez vous) me "
    r"(?:dire|donner) |(?:donne|donnez|dis|dites) moi |(?:savez vous|sais tu|vous savez|tu sais) )?"
)
_AFTER = (
    r"(?: (?:now|right now|currently|today|at the moment|exactly|located|at|please|captain"
    rf"|thanks|thank you|{_NOW_FR}|aujourd hui|la|capitaine|merci|s il (?:te|vous) plait))*"
)
_POSITION_QUESTION = re.compile(f"{_BEFORE}(?:{'|'.join(_POSITION_ASKED)}){_AFTER}")
_NEXT_STOP_QUESTION = re.compile(f"{_BEFORE}(?:{'|'.join(_NEXT_STOP_ASKED)}){_AFTER}")
# "Temps" is also time, and the report is only about now and the boat, so "combien de
# temps" and "quel temps fait-il à Paris" are left alone.
_FRENCH_WEATHER_QUESTION = re.compile(
    rf"{_BEFORE}(?:quel(?:le|s)? temps (?:fait (?:t )?il|il fait|est ce qu il fait)|il fait quel temps)"
    rf"(?: (?:aujourd hui|{_NOW_FR}))?"
    rf"(?: (?:la bas|dehors|en mer|a bord|sur le bateau|(?:la )?ou (?:est|se trouve) {_BOAT_FR}))?"
    rf"{_AFTER}"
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
    "get the crew",
    "hand me to the crew",
    "talk to the crew",
    "speak to the crew",
    "speak with the crew",
    "talk to a human",
    "speak to a human",
    "speak with a human",
    "transfer me to a human",
    "connect me to a human",
    "i need a human",
    "i want a human",
    "i want un humain",
    "passez-moi l'équipage",
    "passez moi l'équipage",
    "parler à l'équipage",
    "parler à un humain",
    "parler à une personne",
    "parler à quelqu'un",
)
_CALLBACK = (
    "call me back",
    "request a callback",
    "rappelez-moi",
    "rappelez moi",
    "demander un rappel",
)
_CREW_FACTS = (
    "how many crew members",
    "how many are in the crew",
    "how many people are in the crew",
    "how many people are on the crew",
    "crew size",
    "size of the crew",
    "combien de membres d'équipage",
    "combien de membres dans l'équipage",
    "combien de personnes dans l'équipage",
    "combien de personnes y a-t-il dans l'équipage",
    "combien d'équipiers",
    "combien de personnes compte l'équipage",
    "taille de l'équipage",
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
    if _contains(folded, _CREW_FACTS):
        return "get_expedition_facts"
    if _contains(folded, _NEXT_STOP):
        return "get_next_stops"
    if stop_id(folded) is not None:
        return "get_stop_details"
    if _contains(folded, _FILM):
        return "get_film_chapter_info"
    if _contains(folded, _EXPEDITION):
        return "get_expedition_facts"
    if _contains(folded, _WEATHER) or any(
        question.fullmatch(folded) for question in _PRESSURE_QUESTIONS
    ):
        return "get_boat_position_and_weather"
    # The same questions in other words, once nothing above fits.
    asked = _fold_accents(folded.replace("-", " "))
    if _NEXT_STOP_QUESTION.fullmatch(asked):
        return "get_next_stops"
    if _POSITION_QUESTION.fullmatch(asked) or _FRENCH_WEATHER_QUESTION.fullmatch(asked):
        return "get_boat_position_and_weather"
    return None


def wants_pressure(text: str) -> bool:
    """True when a weather question also names the air pressure."""

    return _contains(normalize_utterance(text), _PRESSURE)


def wants_narration(text: str) -> bool:
    """True when the caller asks the Captain to tell the voyage."""

    return _contains(normalize_utterance(text), _NARRATION)


# Whole utterances the open PSTN menu treats as digit 2, after accents are
# folded. The greeting says "the expedition story" and "le récit de
# l'expédition", so callers repeat both. Longer sentences stay on the normal
# router.
_MENU_STORY_UTTERANCES = frozenset(
    {
        "story",
        "the story",
        "expedition story",
        "the expedition story",
        "recit",
        "le recit",
        "recit de l expedition",
        "le recit de l expedition",
    }
)
# Longest first, so "raconte-moi" is not cut down to "raconte".
# Polite words a caller may put around the menu word. They are matched on
# whole words after ``_fold_accents(normalize_utterance(...))``.
_MENU_LEADING = (
    "tell me",
    "racontez-moi",
    "raconte-moi",
    "racontez moi",
    "raconte moi",
    "racontez",
    "raconte",
    "yes",
    "oui",
    "okay",
    "ok",
)
# Ways to ask for the menu word: "I'd like to hear the story", "Je voudrais
# écouter le récit". They only count when nothing but the menu word is left.
_MENU_ASKING = (
    "i would like",
    "i d like",
    "i want",
    "i ll take",
    "can i",
    "could i",
    "can you",
    "could you",
    "let s go with",
    "let s hear",
    "to hear",
    "hear",
    "have",
    "give me",
    "play",
    "je voudrais",
    "je veux",
    "j aimerais",
    "je prends",
    "donnez-moi",
    "donne-moi",
    "donnez moi",
    "donne moi",
    "ecouter",
    "entendre",
)
_MENU_TRAILING = (
    "s il vous plait",
    "s il te plait",
    "thank you",
    "please",
    "thanks",
    "merci",
)
# French accents only, so this module keeps its standard-library-light imports.
_ACCENTS = str.maketrans("àâäçéèêëîïôöùûüÿœ", "aaaceeeeiioouuuyœ")


def _fold_accents(text: str) -> str:
    return text.translate(_ACCENTS)


def _strip_words(text: str, phrases: tuple[str, ...], *, leading: bool) -> str:
    changed = True
    while changed and text:
        changed = False
        for phrase in phrases:
            if leading and (text == phrase or text.startswith(phrase + " ")):
                text = text[len(phrase) :].strip()
                changed = True
                break
            if not leading and (text == phrase or text.endswith(" " + phrase)):
                text = text[: -len(phrase)].strip()
                changed = True
                break
    return text


def menu_selects_story(text: str) -> bool:
    """True when an open PSTN menu should treat ``text`` as pressing 2.

    The menu word is ``story``, ``the story``, ``récit``, or ``le récit``,
    or its full name in the greeting (``the expedition story``), in any case,
    with punctuation ignored. A polite word may wrap it:
    "Story, please", "Tell me the story", "Le récit, s'il vous plaît",
    "Raconte-moi le récit", "Yes please, the story". So may a plain request:
    "I'd like the story, please", "Je voudrais écouter le récit". "What's the
    story with the boat?" and "Tell me the story of the boat" stay on the
    normal router.
    """

    if not isinstance(text, str):
        return False
    folded = _fold_accents(normalize_utterance(text))
    # "Yes please, the story": a polite word can come first too.
    folded = _strip_words(folded, _MENU_LEADING + _MENU_ASKING + _MENU_TRAILING, leading=True)
    folded = _strip_words(folded, _MENU_TRAILING, leading=False)
    return bool(folded) and folded in _MENU_STORY_UTTERANCES


def menu_names_story(text: str) -> bool:
    """True when ``text`` holds the menu word, in any sentence.

    That is not always a choice ("What's the story with the boat?"), but the
    caller may still want the film, so an open menu should stay open.
    """

    return _contains(_fold_accents(normalize_utterance(text)), ("story", "recit"))


def unavailable_topic(text: str) -> bool:
    """True when the caller asks for ETA, marina, or zone data we do not have."""

    return _contains(normalize_utterance(text), _UNAVAILABLE)


def _plain(text: str) -> str:
    return " ".join(_fold_accents(normalize_utterance(text)).replace("-", " ").split())


_CONTACT = "|".join(re.escape(_plain(phrase)) for phrase in _HANDOFF + _CALLBACK + _PUBLIC_LINK)
# "Don't", then only words like "want you to" before what is refused. "I don't want the
# film, I want the crew" and "don't forget to call me back" are still requests.
_DONT = (
    r"(?:(?<!why )(?:don t|dont|do not|not)|(?:i|rather you) didn t|never|no longer|no need|nobody|no one"
    r"|(?<!pourquoi )(?<!oublie )(?<!oubliez )(?<!oublier )(?:pas|plus|jamais)(?! \w+ moi\b))"
    r"(?: (?:want|wish|need|like|ask|asking|think i|have|let|bother|should|ever|please|anyone|anybody"
    r"|you|the|crew|to|for|and|veux|voudrais|envie|besoin|que|qu|on|vous|tu|l|equipage|me|m|de|d))*"
)
_REFUSED_CONTACT = re.compile(
    rf"\b{_DONT} (?:{_CONTACT})(?: (?:or|nor|ou|ni) (?:{_CONTACT}))*\b"
    rf"|\b(?:{_CONTACT}) (?:pas|plus(?! tard)|jamais)\b"
)
_REFUSED_TEXT = re.compile(
    rf"\b{_DONT} (?:(?:a|any|un|des) )?(?:text|sms|texto|message|lien|link|envo"
    r"|send(?:ing)? (?:me|us|it|a|any|anything|the)\b)"
    r"|\b(?:no|without|sans) (?:a |any )?(?:text|sms|message)|\benvo\w+ (?:moi )?(?:pas|rien|plus|jamais)\b"
)


def _asks_for(text: str, phrases: tuple[str, ...]) -> bool:
    """True when one of ``phrases`` is said and not refused."""

    if not _contains(normalize_utterance(text), phrases):
        return False
    clauses = re.split(r"[,.!?;:\n]", text)
    left = " ".join(_REFUSED_CONTACT.sub(" ", _plain(clause)) for clause in clauses)
    return _contains(" ".join(left.split()), tuple(_plain(phrase) for phrase in phrases))


def mentions_contact(text: str) -> bool:
    """True when a call, the crew or a text is named, wanted or refused."""

    return _contains(normalize_utterance(text), _HANDOFF + _CALLBACK + _PUBLIC_LINK)


def refuses_text(text: str) -> bool:
    """True when the caller says not to send a text."""

    return any(_REFUSED_TEXT.search(_plain(part)) for part in re.split(r"[,.!?;:\n]", text))


def wants_public_link(text: str) -> bool:
    """True when the caller asks for the public expedition page by SMS."""

    return _asks_for(text, _PUBLIC_LINK)


def wants_handoff(text: str) -> bool:
    """Match explicit requests to reach a person or receive a callback."""

    return _asks_for(text, _HANDOFF + _CALLBACK)


def wants_callback(text: str) -> bool:
    """Match a request to be called back instead of transferred now."""

    return _asks_for(text, _CALLBACK)


# Shortest standard narration (2, 3, 5, or 10 minutes, or the full voyage).
SHORT_VERSION_MINUTES = 2

DurationMode = Literal["minutes", "full", "unspecified"]
DurationLanguage = Literal["fr", "en"]

_NUMBER_WORDS: dict[str, tuple[int, DurationLanguage | None]] = {
    "une": (1, "fr"),
    "un": (1, "fr"),
    "deux": (2, "fr"),
    "trois": (3, "fr"),
    "quatre": (4, "fr"),
    "cinq": (5, "fr"),
    "sept": (7, "fr"),
    "huit": (8, "fr"),
    "neuf": (9, "fr"),
    "dix": (10, "fr"),
    "onze": (11, "fr"),
    "douze": (12, "fr"),
    "treize": (13, "fr"),
    "quatorze": (14, "fr"),
    "quinze": (15, "fr"),
    "seize": (16, "fr"),
    "vingt": (20, "fr"),
    "trente": (30, "fr"),
    "quarante": (40, "fr"),
    "cinquante": (50, "fr"),
    "soixante": (60, "fr"),
    "one": (1, "en"),
    "two": (2, "en"),
    "three": (3, "en"),
    "four": (4, "en"),
    "five": (5, "en"),
    "seven": (7, "en"),
    "eight": (8, "en"),
    "nine": (9, "en"),
    "ten": (10, "en"),
    "eleven": (11, "en"),
    "twelve": (12, "en"),
    "thirteen": (13, "en"),
    "fourteen": (14, "en"),
    "fifteen": (15, "en"),
    "sixteen": (16, "en"),
    "twenty": (20, "en"),
    "thirty": (30, "en"),
    "forty": (40, "en"),
    "fifty": (50, "en"),
    "sixty": (60, "en"),
    "six": (6, None),
}
_FR_PREFIXES = frozenset({"environ", "pendant", "durant", "pour", "vers", "en"})
_EN_PREFIXES = frozenset({"within", "during", "around", "about", "under", "for", "in"})
_FR_CUES = frozenset(
    {
        "le",
        "la",
        "les",
        "des",
        "du",
        "de",
        "une",
        "un",
        "je",
        "moi",
        "il",
        "elle",
        "nous",
        "vous",
        "pas",
        "plus",
        "petit",
        "petite",
        "vite",
        "histoire",
        "récit",
        "recit",
        "courte",
        "breve",
        "brève",
        "rapide",
        "résumé",
        "resume",
        "intégral",
        "integral",
        "intégrale",
        "integrale",
        "intégralité",
        "integralite",
        "entier",
        "entière",
        "entiere",
        "merci",
        "capitaine",
        "bateau",
        "escale",
        "bonjour",
        "pour",
        "dans",
        "avec",
        "raconte",
        "en",
        "ça",
        "ca",
        "va",
        "vas",
        "allez",
        "tu",
        "es",
        "êtes",
        "etes",
        "on",
        "ce",
        "cette",
        "ces",
        "et",
        "projet",
        "faites",
        "fais",
        "fait",
        "faire",
        "fonctionne",
        "marche",
        "dit",
        "dites",
        "dis",
        "avez",
        "pouvez",
        "peux",
        "voulez",
        "veux",
        "voudrais",
        "suis",
        "discuter",
        "beaucoup",
        "pourquoi",
        "quand",
        "partez",
        "savez",
        "sais",
        "parlez",
        "parles",
        "parle",
        "appelez",
        "appelle",
        "bonsoir",
        "salut",
        "bienvenue",
        "français",
        "francais",
        "oublie",
        "oubliez",
        "oublions",
        "efface",
        "effacez",
        "effacer",
    }
)
_EN_CUES = frozenset(
    {
        "the",
        "a",
        "an",
        "please",
        "tell",
        "about",
        "story",
        "short",
        "quick",
        "summary",
        "full",
        "complete",
        "entire",
        "whole",
        "trip",
        "captain",
        "hello",
        "brief",
        "me",
        "my",
        "in",
        "for",
        "during",
        "i",
        "you",
        "are",
        "is",
        "do",
        "does",
        "did",
        "to",
        "of",
        "and",
        "it",
        "this",
        "that",
        "these",
        "those",
        "who",
        "what",
        "where",
        "when",
        "why",
        "how",
        "can",
        "could",
        "will",
        "would",
        "should",
        "have",
        "has",
        "was",
        "were",
        "from",
        "with",
        "at",
        "by",
        "not",
        "yes",
        "okay",
        "no",
        "below",
        "section",
        "english",
        "speak",
        "talk",
        "want",
        "know",
        "say",
        "again",
        "more",
        "project",
        "boat",
        "ship",
        "weather",
        "crew",
    }
)
# Longer phrases first is unnecessary: the latest, then the longest, wins.
_FULL_PHRASES: tuple[tuple[str, DurationLanguage], ...] = (
    ("version intégrale", "fr"),
    ("version integrale", "fr"),
    ("en intégralité", "fr"),
    ("en integralite", "fr"),
    ("le voyage en entier", "fr"),
    ("l histoire en entier", "fr"),
    ("toute l histoire", "fr"),
    ("tout le voyage", "fr"),
    ("histoire complète", "fr"),
    ("histoire complete", "fr"),
    ("film intégral", "fr"),
    ("film integral", "fr"),
    ("voyage complet", "fr"),
    ("en entier", "fr"),
    ("intégralité", "fr"),
    ("integralite", "fr"),
    ("intégrale", "fr"),
    ("integrale", "fr"),
    ("intégral", "fr"),
    ("integral", "fr"),
    ("the complete story", "en"),
    ("the full story", "en"),
    ("the entire voyage", "en"),
    ("the whole trip", "en"),
    ("the entire story", "en"),
    ("the whole story", "en"),
    ("complete story", "en"),
    ("full story", "en"),
    ("entire voyage", "en"),
    ("whole trip", "en"),
    ("entire story", "en"),
    ("whole story", "en"),
    ("full voyage", "en"),
    ("complete voyage", "en"),
    ("entire trip", "en"),
    ("whole voyage", "en"),
    ("complete film", "en"),
    ("entire film", "en"),
    ("whole film", "en"),
    ("full film", "en"),
    ("full version", "en"),
    ("complete version", "en"),
)
_SHORT_PHRASES: tuple[tuple[str, DurationLanguage], ...] = (
    ("version courte", "fr"),
    ("version brève", "fr"),
    ("version breve", "fr"),
    ("résumé rapide", "fr"),
    ("resume rapide", "fr"),
    ("résumé court", "fr"),
    ("resume court", "fr"),
    ("histoire courte", "fr"),
    ("en bref", "fr"),
    ("short version", "en"),
    ("short story", "en"),
    ("brief version", "en"),
    ("brief story", "en"),
    ("quick summary", "en"),
    ("short summary", "en"),
    ("brief summary", "en"),
    ("quick version", "en"),
)
# Condensed editions the call page offers, in minutes, and its full-film value.
STORY_EDITION_MINUTES = (2, 3, 5, 10)
FULL_STORY_DURATION = "integral"
# Story nouns. A length phrase needs one nearby before it selects an edition.
_STORY_WORDS = frozenset(
    {
        "story",
        "voyage",
        "film",
        "version",
        "trip",
        "journey",
        "expedition",
        "histoire",
        "expédition",
        "récit",
        "recit",
    }
)
_SHORT_PHRASES_FOLDED = frozenset(normalize_utterance(phrase) for phrase, _ in _SHORT_PHRASES)
# A telling verb, then the story word within a few words: "tell me the story".
_TELL_STORY_RE = re.compile(
    r"(?<![\w])(?:tell|give|play|narrate|read|hear|raconte\w*|donne\w*|joue\w*|lis|lisez)(?:-\w+)*"
    r"(?: [\w-]+){0,4}? (?:" + "|".join(sorted(_STORY_WORDS)) + r")(?![\w])"
)
# Words that may surround a bare length phrase without changing its meaning.
_STORY_FILLER = frozenset(
    {
        "please", "the", "a", "an", "i", "d", "would", "like", "want", "me", "my", "in", "for",
        "of", "it", "that", "this", "ok", "okay", "yes", "actually", "then", "captain", "hello",
        "hi", "can", "could", "you", "we", "have", "let", "s", "us", "il", "vous", "te",
        "plaît", "plait", "la", "le", "l", "un", "une", "de", "du", "en", "je", "j", "veux",
        "voudrais", "aimerais", "moi", "oui", "alors", "bonjour", "capitaine", "pour", "merci",
        "thanks", "thank",
    }
)
_EXPLICIT_PRIORITY = 3
_FULL_PRIORITY = 2
_SHORT_PRIORITY = 1


def _compile_minute_pattern() -> re.Pattern[str]:
    words = sorted(_NUMBER_WORDS, key=len, reverse=True)
    heads = sorted(_FR_PREFIXES | _EN_PREFIXES, key=len, reverse=True)
    # Digits may be glued to the unit ("5mn"). Words stay whole tokens so
    # "four" does not match inside "fourteen".
    number = (
        "(?<![\\w])(?:(?P<digits>[1-9]\\d?)|(?P<word>"
        + "|".join(words)
        + ")(?![\\w]))"
    )
    head = "(?:(?P<head>" + "|".join(heads) + r")\s+)?"
    return re.compile(
        head
        + number
        + r"(?:(?P<hyphen>\s*-\s*)|\s+)?"
        + r"(?P<unit>minutes|minute|mins|min|mn)\b"
        + r"(?:\s+(?P<tail>version|story|voyage|film|histoire))?"
    )


_MINUTE_RE = _compile_minute_pattern()


@dataclass(frozen=True, slots=True)
class RequestedDuration:
    """Normalized narration length taken from one caller utterance.

    ``minutes`` carries ``target_minutes`` and ``target_seconds``. ``full``
    and ``unspecified`` do not invent a length. ``language`` is ``fr``,
    ``en``, or ``None`` when the phrase is shared by both.
    """

    mode: DurationMode
    target_minutes: int | None = None
    target_seconds: int | None = None
    matched_phrase: str | None = None
    language: DurationLanguage | None = None

    def __post_init__(self) -> None:
        if self.mode not in ("minutes", "full", "unspecified"):
            raise ValueError("duration mode must be minutes, full, or unspecified")
        if self.language not in (None, "fr", "en"):
            raise ValueError("duration language must be fr, en, or unset")
        if self.mode == "minutes":
            if (
                isinstance(self.target_minutes, bool)
                or not isinstance(self.target_minutes, int)
                or self.target_minutes < 1
            ):
                raise ValueError("target_minutes must be a positive integer")
            if self.target_seconds != self.target_minutes * 60:
                raise ValueError("target_seconds must equal target_minutes times 60")
            return
        if self.target_minutes is not None or self.target_seconds is not None:
            raise ValueError("only a minutes request carries a target length")


@dataclass(frozen=True, slots=True)
class _DurationHit:
    end: int
    length: int
    priority: int
    mode: Literal["minutes", "full"]
    minutes: int | None
    phrase: str
    language: DurationLanguage | None

    def as_duration(self) -> RequestedDuration:
        if self.mode == "full":
            return RequestedDuration(
                mode="full",
                matched_phrase=self.phrase,
                language=self.language,
            )
        if self.minutes is None:
            raise ValueError("a minutes hit needs a minute count")
        return RequestedDuration(
            mode="minutes",
            target_minutes=self.minutes,
            target_seconds=self.minutes * 60,
            matched_phrase=self.phrase,
            language=self.language,
        )


def requested_duration(text: str) -> RequestedDuration:
    """Return the narration length named in ``text``.

    Matching is a closed French and English phrase list. No language model
    is called and no socket is opened. An utterance with no length phrase is
    ``unspecified``.
    """

    if not isinstance(text, str):
        raise TypeError("utterance must be a string")
    folded = normalize_utterance(text)
    if not folded:
        return RequestedDuration("unspecified")
    hits = (
        *_minute_hits(folded),
        *_phrase_hits(folded, _FULL_PHRASES, "full", None, _FULL_PRIORITY),
        *_phrase_hits(
            folded,
            _SHORT_PHRASES,
            "minutes",
            SHORT_VERSION_MINUTES,
            _SHORT_PRIORITY,
        ),
    )
    if not hits:
        return RequestedDuration("unspecified")
    winner = max(hits, key=lambda hit: (hit.end, hit.priority, hit.length))
    return winner.as_duration()


def story_duration_preference(text: str, *, full_film_seconds: int) -> str | None:
    """Return the call page ``duration`` value a spoken story request selects.

    The result is one of the values the call page sends (``2``, ``3``, ``5``,
    ``10`` or ``integral``), so a spoken request and a page selection load the
    same edition and resolve the same hangup. ``None`` means the utterance
    does not ask for the story at a length.

    A length phrase alone is not enough: "ring me back in 5 minutes about
    the trip" and "is the weather good for the entire trip?" both carry one.
    The utterance must also ask for the story. That is a narration request,
    a telling verb close to a story word ("tell me the story in ..."), or
    little more than the length itself ("the short version, please"). A
    tool question or a crew request is never a story request.

    Minutes between two editions pick the longest edition that fits. Minutes
    at or past ``full_film_seconds`` pick the full film.
    """

    duration = requested_duration(text)
    if duration.mode == "unspecified" or not _asks_for_story(text, duration):
        return None
    if duration.mode == "full":
        return FULL_STORY_DURATION
    minutes = duration.target_minutes or SHORT_VERSION_MINUTES
    if minutes * 60 >= full_film_seconds:
        return FULL_STORY_DURATION
    fitting = [edition for edition in STORY_EDITION_MINUTES if edition <= minutes]
    return str(fitting[-1] if fitting else STORY_EDITION_MINUTES[0])


def _asks_for_story(text: str, duration: RequestedDuration) -> bool:
    if select_tool(text) is not None or wants_handoff(text):
        return False
    if wants_narration(text):
        return True
    folded = normalize_utterance(text)
    if _TELL_STORY_RE.search(folded):
        return True
    # Otherwise the utterance must be the length and polite filler only.
    phrase = normalize_utterance(duration.matched_phrase or "")
    tokens = folded.replace("-", " ").split()
    named = duration.mode == "full" or phrase in _SHORT_PHRASES_FOLDED
    named = named or bool(_STORY_WORDS.intersection(tokens))
    at = folded.rfind(phrase)
    rest = (folded[:at] + " " + folded[at + len(phrase) :]).replace("-", " ").split()
    return named and all(token in _STORY_FILLER or token in _STORY_WORDS for token in rest)


def _minute_hits(text: str) -> tuple[_DurationHit, ...]:
    hits: list[_DurationHit] = []
    for match in _MINUTE_RE.finditer(text):
        minutes = _minutes_from_match(match)
        if minutes is None:
            continue
        phrase = match.group(0)
        hits.append(
            _DurationHit(
                end=match.end(),
                length=len(phrase),
                priority=_EXPLICIT_PRIORITY,
                mode="minutes",
                minutes=minutes,
                phrase=phrase,
                language=_minute_language(match, text),
            )
        )
    return tuple(hits)


def _minutes_from_match(match: re.Match[str]) -> int | None:
    digits = match.group("digits")
    if digits is not None:
        return int(digits)
    word = match.group("word")
    if word is None:
        return None
    value = _NUMBER_WORDS.get(word)
    if value is None:
        return None
    return value[0]


def _minute_language(match: re.Match[str], text: str) -> DurationLanguage | None:
    head = match.group("head")
    if head in _FR_PREFIXES:
        return "fr"
    if head in _EN_PREFIXES:
        return "en"
    word = match.group("word")
    if word is not None:
        word_language = _NUMBER_WORDS[word][1]
        if word_language is not None:
            return word_language
    if match.group("hyphen"):
        return "en"
    unit = match.group("unit")
    if unit == "mn":
        return "fr"
    if unit == "mins":
        return "en"
    tail = match.group("tail")
    if tail == "histoire":
        return "fr"
    if tail in {"story", "version"}:
        return "en"
    before = text[: match.start()].rstrip()
    if before.endswith(("version de", "histoire de")):
        return "fr"
    return _utterance_language(text)


_FR_QUESTION_STARTS = {
    "pourquoi", "comment", "combien", "quel", "quelle", "quoi", "qui", "où", "ou",
    "êtes", "etes", "es", "est", "avez", "pouvez", "voulez", "savez", "faites",
    "fais", "allez", "vas", "dites", "dis", "parlez", "parles", "appelez", "appelle",
    "que", "qu",
}
# French subject+verb and question openings, checked before the word cues.
_FR_QUESTION_PAIRS = frozenset(
    {
        ("c", "est"),
        ("est", "ce"),
        ("qu", "est"),
        ("vous", "êtes"),
        ("vous", "etes"),
        ("tu", "es"),
        ("vous", "faites"),
        ("tu", "fais"),
        ("que", "faites"),
        ("que", "fais"),
        ("qui", "êtes"),
        ("qui", "etes"),
        ("qui", "es"),
        ("avez", "vous"),
        ("as", "tu"),
        ("pouvez", "vous"),
        ("peux", "tu"),
        ("voulez", "vous"),
        ("veux", "tu"),
        ("savez", "vous"),
        ("sais", "tu"),
        ("parlez", "vous"),
        ("parles", "tu"),
        ("dites", "vous"),
        ("dis", "tu"),
        ("appelez", "vous"),
        ("appelles", "tu"),
        ("allez", "vous"),
        ("vas", "tu"),
        ("comment", "ça"),
        ("comment", "ca"),
        ("comment", "va"),
        ("comment", "vas"),
        ("comment", "allez"),
        ("comment", "est"),
        ("comment", "faire"),
        ("comment", "fonctionne"),
        ("comment", "marche"),
        ("comment", "dit"),
    }
)
# Clearly French words that can follow "comment". "on" is left out: "Comment on this" is English.
_FR_COMMENT_FOLLOWERS = frozenset(
    {
        "ca", "ça", "va", "vas", "allez", "est", "sont", "fait", "faire", "fonctionne",
        "marche", "dit", "appelle", "appelez", "vous", "tu", "je", "nous", "ils", "elles",
        "le", "la", "les", "l", "un", "une", "des", "du", "se", "s", "mon", "ma",
        "mes", "ton", "ta", "tes", "son", "sa", "ses", "ce", "cette", "ces", "quand",
        "pourquoi", "combien", "quel", "quelle", "veut", "voulez", "peut", "pouvez",
        "doit", "devez",
    }
)


def opens_in_french(text: str) -> bool:
    """Recover clear French when a transcription has no tag or echoes English."""
    words = normalize_utterance(text).replace("-", " ").split()
    if not words:
        return False
    if words[0] in {"bonjour", "bonsoir", "salut", "français", "francais", "récit", "recit"}:
        return True
    if tuple(words[:2]) in _FR_QUESTION_PAIRS:
        return True
    if words[0] == "comment":
        # English "Comment below.", "Comment on this." and "Comment section" stay English.
        if any(word in _FR_COMMENT_FOLLOWERS for word in words[1:]):
            return True
        return _utterance_language(" ".join(words)) == "fr" and any(
            word in _FR_CUES and word != "on" for word in words[1:]
        )
    if words[0] in _FR_QUESTION_STARTS:
        return True
    # A single French article or place name in an English question is not enough.
    return sum(word in _FR_CUES for word in words) >= 2 and _utterance_language(
        " ".join(words)
    ) == "fr"


_EN_UNCLEAR_SINGLE = frozenset({"okay", "ok", "yes", "no", "please", "thanks", "thank", "hmm", "um", "uh"})


def opens_in_english(text: str) -> bool:
    """Recover clear English when a transcription tag is stale or missing."""
    words = normalize_utterance(text).replace("-", " ").split()
    if not words or opens_in_french(text):
        return False
    if len(words) == 1 and words[0] in _EN_UNCLEAR_SINGLE:
        return False
    if words[0] in {"hello", "hi", "hey", "welcome", "english"}:
        return True
    if tuple(words[:2]) in {("good", "morning"), ("good", "evening")}:
        return True
    if words[0] == "comment":
        return True
    return _utterance_language(" ".join(words)) == "en"


def _utterance_language(text: str) -> DurationLanguage | None:
    tokens = text.replace("-", " ").split()
    french = sum(token in _FR_CUES for token in tokens)
    english = sum(token in _EN_CUES for token in tokens)
    if french > english:
        return "fr"
    if english > french:
        return "en"
    return None


def _phrase_hits(
    text: str,
    table: tuple[tuple[str, DurationLanguage], ...],
    mode: Literal["minutes", "full"],
    minutes: int | None,
    priority: int,
) -> tuple[_DurationHit, ...]:
    hits: list[_DurationHit] = []
    for phrase, language in table:
        span = _last_phrase_span(text, phrase)
        if span is None:
            continue
        start, end = span
        matched = text[start:end]
        hits.append(
            _DurationHit(
                end=end,
                length=len(matched),
                priority=priority,
                mode=mode,
                minutes=minutes,
                phrase=matched,
                language=language,
            )
        )
    return tuple(hits)


def _last_phrase_span(text: str, phrase: str) -> tuple[int, int] | None:
    folded = normalize_utterance(phrase)
    if not folded:
        return None
    needle = f" {folded} "
    padded = f" {text} "
    at = padded.rfind(needle)
    if at < 0:
        return None
    start = at
    return start, start + len(folded)
