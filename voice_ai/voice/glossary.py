"""Maritime pronunciation glossary for ElevenLabs text-to-speech.

``apply_maritime_glossary`` rewrites place names, units, and coordinates into
words a bilingual Captain voice can say. Numeric tokens are copied as written.
A leading zero, a decimal comma, and a decimal point are not reformatted.
"""

from __future__ import annotations

import re

# Sent to Deepgram as key terms. Over 500 tokens in all it refuses the call's speech, and
# it advises 20 to 50 terms, lowercase unless they are names.
STT_HINTS: tuple[str, ...] = (
    "Berry-Mappemonde",
    "Saint-Maur",
    "La Rochelle",
    "Ajaccio",
    "Fort-de-France",
    "Pointe-à-Pitre",
    "Gustavia",
    "Marigot",
    "Cayenne",
    "Saint-Pierre",
    "Papeete",
    "Mata-Utu",
    "Nouméa",
    "Dzaoudzi",
    "Tromelin",
    "Saint-Gilles",
    "Europa",
    "milles nautiques",
    "Mayotte",
    "nautical miles",
    "Beaufort",
    "escale",
    "oubliez-moi",
    "forget me",
)

_MIN_MARK = "['′’]"
_SEC_MARK = '["″”]'
_COORD = re.compile(
    rf"(?<![A-Za-z0-9.,])(?P<deg>[+-]?\d+(?:[.,]\d+)?)\s*°\s*"
    rf"(?:(?P<min>\d+(?:[.,]\d+)?)\s*{_MIN_MARK}\s*"
    rf"(?:(?P<sec>\d+(?:[.,]\d+)?)\s*{_SEC_MARK}\s*)?)?"
    rf"(?P<hemi>[NnSsEeWw])(?![A-Za-z])"
)
_NAUTICAL = re.compile(
    r"(?<![A-Za-z0-9.,])(?P<num>\d+(?:[.,]\d+)?)\s*"
    r"(?:nmi|nm|nautical\s+miles?|milles?\s+nautiques)\b",
    re.IGNORECASE,
)
_KNOTS = re.compile(
    r"(?<![A-Za-z0-9.,])(?P<num>\d+(?:[.,]\d+)?)\s*"
    r"(?:knots?|kts|nœuds?|noeuds?|kn|kt)\b",
    re.IGNORECASE,
)
_BEAUFORT = re.compile(
    r"\bBeaufort(?:\s+scale)?(?:\s+force)?\s+(?P<num>\d+)\b"
    r"|\bforce\s+(?P<num2>\d+)\s+Beaufort\b"
    r"|\béchelle\s+de\s+Beaufort\s+(?P<num3>\d+)\b"
    r"|\b(?:Bft|BF)\.?\s*(?P<num4>\d+)\b",
    re.IGNORECASE,
)
_BEAUFORT_SCALE = re.compile(r"\bBeaufort\s+scale\b", re.IGNORECASE)
_BERRY = re.compile(r"\bBerry[-\s]+Mappemonde\b", re.IGNORECASE)
_ROCHELLE = re.compile(r"\bLa\s+Rochelle\b", re.IGNORECASE)
_MAYOTTE = re.compile(r"\bMayotte\b", re.IGNORECASE)
_MATA = re.compile(r"\bMata[-\s]+Utu\b", re.IGNORECASE)
_NOUMEA = re.compile(r"\bNoum[eé]a\b", re.IGNORECASE)

_HEMISPHERE = {
    "en": {"N": "north", "S": "south", "E": "east", "W": "west"},
    "fr": {"N": "nord", "S": "sud", "E": "est", "W": "ouest"},
}
_PLACES: dict[str, tuple[tuple[re.Pattern[str], str], ...]] = {
    "en": (
        (_BERRY, "Berry Map-uh-mond"),
        (_ROCHELLE, "Lah Roh-shell"),
        (_MATA, "Mah-tah Oo-too"),
        (_NOUMEA, "Noo-may-ah"),
        (_MAYOTTE, "Mah-yot"),
    ),
    "fr": (
        (_BERRY, "Bé-ri Mappemonde"),
        (_ROCHELLE, "La Ro-chelle"),
        (_MATA, "Ma-ta Ou-tou"),
        (_NOUMEA, "Nou-mé-a"),
        (_MAYOTTE, "Ma-yotte"),
    ),
}


def normalize_lang(lang: object) -> str:
    """Return ``en`` or ``fr``. ``en-US`` and ``fr_FR`` are accepted."""
    if not isinstance(lang, str):
        raise TypeError("lang must be a string")
    primary = lang.strip().replace("_", "-").split("-", 1)[0].casefold()
    if primary not in {"en", "fr"}:
        raise ValueError("lang must be en or fr")
    return primary


def stt_hints() -> str:
    """Return the comma-separated hint list for ``<ConversationRelay>``."""
    return ",".join(STT_HINTS)


def apply_maritime_glossary(text: str, lang: str) -> str:
    """Rewrite maritime words for TTS in ``en`` or ``fr``.

    The digit characters of every number in ``text`` are copied unchanged.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    code = normalize_lang(lang)
    rewritten = _COORD.sub(lambda found: _speak_coordinate(found, code), text)
    rewritten = _NAUTICAL.sub(lambda found: _speak_nautical(found, code), rewritten)
    rewritten = _KNOTS.sub(lambda found: _speak_knots(found, code), rewritten)
    rewritten = _BEAUFORT.sub(lambda found: _speak_beaufort(found, code), rewritten)
    rewritten = _BEAUFORT_SCALE.sub(lambda found: _speak_scale(found, code), rewritten)
    for pattern, spoken in _PLACES[code]:
        rewritten = pattern.sub(spoken, rewritten)
    return rewritten


def _speak_coordinate(found: re.Match[str], lang: str) -> str:
    degree = found.group("deg")
    minutes = found.group("min")
    seconds = found.group("sec")
    hemisphere = _HEMISPHERE[lang][found.group("hemi").upper()]
    if lang == "en":
        degree_word = _count_word(degree, "degree", "degrees")
    else:
        degree_word = _count_word(degree, "degré", "degrés")
    parts = [f"{degree} {degree_word}"]
    if minutes is not None:
        parts.append(f"{minutes} {_count_word(minutes, 'minute', 'minutes')}")
    if seconds is not None:
        singular, plural = ("second", "seconds") if lang == "en" else ("seconde", "secondes")
        parts.append(f"{seconds} {_count_word(seconds, singular, plural)}")
    parts.append(hemisphere)
    return " ".join(parts)


def _speak_nautical(found: re.Match[str], lang: str) -> str:
    number = found.group("num")
    if lang == "fr":
        unit = _count_word(number, "mille nautique", "milles nautiques")
    else:
        unit = _count_word(number, "nautical mile", "nautical miles")
    return f"{number} {unit}"


def _speak_knots(found: re.Match[str], lang: str) -> str:
    number = found.group("num")
    if lang == "fr":
        unit = _count_word(number, "nœud", "nœuds")
    else:
        unit = _count_word(number, "knot", "knots")
    return f"{number} {unit}"


def _speak_beaufort(found: re.Match[str], lang: str) -> str:
    number = next(group for group in found.groups() if group is not None)
    if lang == "fr":
        return f"force {number} Beaufort"
    return f"Beaufort force {number}"


def _speak_scale(found: re.Match[str], lang: str) -> str:
    del found
    if lang == "fr":
        return "échelle de Beaufort"
    return "Beaufort scale"


def _count_word(number: str, singular: str, plural: str) -> str:
    return singular if number == "1" else plural
