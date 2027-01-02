"""Canonical expedition figures for the offline pack.

The dataset loader checks these figures. The date is a planning reference only.

* departure envisaged from 15 May 2027, once the boat is financed
* official route ``38747`` nautical miles
* crew ``6``
* simulated approach sum ``39384`` nautical miles, which is not the route
* the embedded film is the 2026 virtual simulation, not the departure

``speech_base_facts`` is the allow-list merged into every retrieval.
It contains the departure, the official route, and the crew.
It does not contain ``2026`` or ``39384``. Those numbers are speakable
only when a retrieved passage already frames them.
"""

from __future__ import annotations

import re
from typing import Any

from voice_ai.offline_pack.bm25 import fold_text

OFFICIAL_DEPARTURE_DATE = "2027-05-15"
OFFICIAL_DEPARTURE_DAY = 15
OFFICIAL_DEPARTURE_MONTH = 5
OFFICIAL_DEPARTURE_YEAR = 2027

# These complete sentences are the only spoken forms of the planning date.
DEPARTURE = {
    "en": "Departure is envisaged from 15 May 2027, once the boat is financed.",
    "fr": "Le départ est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé.",
}
MARITIME_DEPARTURE = {
    "en": "Departure from La Rochelle is envisaged from 15 May 2027, once the boat is financed.",
    "fr": "Le départ de La Rochelle est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé.",
}
DATE_UNSET = {"en": "The date has not been set.", "fr": "La date n’est pas fixée."}
# The Captain's prompts carry the same sentence.
SIMULATION_UNTIL_DEPARTURE = {
    "en": "Until confirmed departure we are in simulation mode.",
    "fr": "Jusqu’au départ confirmé, nous sommes en simulation.",
}
# The only address in spoken text. It is spelled out, never written as an address.
SPELLED_CONTACT = {
    "en": "contact at berrymappemonde dot org",
    "fr": "contact, arobase, berrymappemonde, point org",
}

OFFICIAL_ROUTE_NM = 38747
OFFICIAL_CREW_COUNT = 6
SIMULATED_APPROACH_NM = 39384
SIMULATION_YEAR = 2026
ROUTE_ROLE = "official_naviguide_route"
APPROACH_ROLE = "2026_virtual_simulation_legs"
BOAT = "Berry-Mappemonde"
VESSEL = "catamaran"
FILM_FRAMING_EN = "2026 virtual simulation"
FILM_FRAMING_FR = "simulation virtuelle de 2026"


# A number on the allow-list is not evidence of a departure. Match the
# entire sentence so a fixed date cannot borrow a condition from another one.
_DEPARTURE_LINES = {
    fold_text(line) for lines in (DEPARTURE, MARITIME_DEPARTURE) for line in lines.values()
}
REFERENCE_DATE = re.compile(
    r"\b(?:(?:15(?:th)?|quinze|fifteen|fifteenth)(?: of)? (?:mai|may)|"
    r"may (?:the )?(?:15(?:th)?|fifteen|fifteenth)|"
    r"2027 0?5 15|(?:15 0?5|0?5 15) 2027)\b"
)
_PLAN_YEAR = (
    r"(?:2027|(?:twenty|two thousand|two thousand and) twenty seven|deux mille vingt sept)"
)
# "In May 2027" is as firm as the day itself, whatever the verb.
_PLAN_MONTH = re.compile(rf"\b(?:(?:may|mai|05) {_PLAN_YEAR}|2027 05)\b")
MONTH = (
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december|"
    r"janvier|fevrier|mars|avril|mai|juin|juillet|aout|septembre|octobre|novembre|decembre)"
)
_COMING = (
    r"(?:tomorrow|demain|(?:this|next) (?:week|month|year)|"
    r"(?:le mois|la semaine|l an|l annee) prochaine?)"
)
# A year, a day or a clock time. A distance or a headcount is not a date.
_ON_A_DATE = (
    rf"(?:20\d\d|{_PLAN_YEAR}|{_COMING}|utc|today|aujourd hui|"
    r"at \d+|\d\d?(?:st|nd|rd|th)|le \d\d?(?! \d)|"
    r"\d+ (?:h|heures?|am|pm|days?|weeks?|months?|jours?|semaines?|mois))"
)
# "We may sail" names no month, so a month needs a small word or a number.
_IN_A_MONTH = (
    r"(?:(?:in|on|by|from|of|this|next|early|mid|late|around|before|since|"
    rf"en|de|mi|debut|fin|courant|vers|ici|avant|depuis|\d+\w*) {MONTH}|{MONTH} \d+\w*|"
    r"(?:in|by|this|next|au|en|cet|l) (?:the )?(?:spring|summer|autumn|printemps|ete|automne)|"
    r"(?:in|dans) \w+ (?:days|weeks|months|jours|semaines|mois)|(?:very )?soon|(?:tres )?bientot)"
)
_FINANCED = r"(?:financ\w*|fund(?:ed|ing))"
_JOURNEY = r"(?:expedition|voyage|journey|trip)"
_ENDING = r"(?:e|er|ons|ent|era|erons|eront)"
_LEAVE = (
    r"(?:leav(?:e|es|ing)(?! (?:a|an|my|your|us|me)\b)|depart(?:s|ing)?|sail(?:s|ing)?|"
    r"set(?:s|ting)? (?:sail|off)|cast(?:s|ing)? off|weigh(?:s|ing)? anchor|"
    rf"(?:start|begin)s? (?:the|our) (?:{_JOURNEY}|adventure)|"
    rf"(?:{_JOURNEY}|adventure) (?:will )?(?:start|begin)s?|"
    r"part(?:ons|ent|ira|irons|iront)|(?<!\ba )partir|part(?= le \d)|"
    r"(?:bateau|catamaran|expedition|equipage|voyage|mappemonde|on|il|elle) part|"
    rf"quitt{_ENDING}|appareill{_ENDING}|largu{_ENDING} les amarres|lev{_ENDING} l ancre|"
    r"met(?:tons|tent|tre|tra|trons|tront)? les voiles|pren(?:d|ons|nent|dre|dra|drons|dront) la mer|"
    r"commenc(?:e|er|ons|era|erons) (?:le|notre) voyage|"
    r"(?:expedition|voyage|aventure) (?:commence|debute)(?:ra)?)"
)
# Only the home port may stand between the verb and the month. "Leaves Halifax
# in August" is a call on the route, not the departure.
_FROM_HOME = (
    r"(?: (?:from|de|la|rochelle|saint|maur|france|the|le|port|in|at|a|au|mois|end|beginning|"
    r"by|before|d|ici|avant))*"
)
# "On our way by May" is a departure date without the verb "leave".
_ADVERBS = (
    r"(?:(?:already|now|currently|still|finally|just|well|officially|"
    r"deja|maintenant|actuellement|desormais|toujours|enfin|bien|officiellement) )*"
)
_AWAY = (
    r"(?:at sea(?! level)|under ?way|on (?:our|its|the|my) way(?! to \w+ing\b)|on the water|"
    r"en (?:pleine |haute )?mer|au large|en (?:route|chemin)|sur l eau)"
)
_BE_AWAY = (
    r"(?:(?:be|been|am|are|is|m|re|s|etre|suis|est|sommes|serai|sera|serons|seront) "
    rf"{_ADVERBS}{_AWAY})"
)
# « Ce n’est pas le départ » says no date.
_GOES = (
    r"(?<!pas le )(?<!pas un )(?<!pas la date de )(?<!pas la date du )"
    rf"(?:{_LEAVE}|{_BE_AWAY})"
)
_TRAVELLER = (
    r"(?:we|i|nous|on|je|boat|ship|bateau|navire|catamaran|crew|equipage|mappemonde|"
    rf"{_JOURNEY})"
)
# The date can also come first: "In May we set sail". 2026 is the simulation,
# and the guard already asks for its frame.
_LATER_YEAR = rf"(?:20(?:2[7-9]|[3-9]\d)|{_PLAN_YEAR})"
_FROM_YEAR = (
    rf"(?:(?:in|by|from|since|en|d ici|des|depuis|courant|a partir de|{MONTH}) {_LATER_YEAR})"
)
_SOME_TIME = rf"(?:{_IN_A_MONTH}|{_COMING})"
# "Until departure is confirmed" says that nothing has left, so it is not a claim.
_NOT_YET = r"(?<!until )(?<!until the )"
_DEPARTURE_CLAIM = re.compile(
    rf"\b(?:{_NOT_YET}(?<!port of )departure(?: date| day| from la rochelle)? "
    r"(?:(?:is|will|was)(?! not )|on|at|set|confirmed)|"
    r"(?<!jusqu au )(?<!port de )depart(?: officiel| de la rochelle)? "
    r"(?:est|sera|le|au|a|prevu|fixe|confirme)|"
    rf"(?:departure|depart)\b.*(?:{_ON_A_DATE}|{_IN_A_MONTH}|{_FINANCED})|"
    rf"{_LEAVE}\b.*(?:{_ON_A_DATE}|{_FINANCED})|"
    rf"{_BE_AWAY}\b.*(?:{_LATER_YEAR}|{_FINANCED})|"
    rf"(?:{_LEAVE}|{_BE_AWAY}){_FROM_HOME} {_SOME_TIME}|"
    rf"{_FROM_YEAR}\b.*\b{_GOES}|"
    rf"{_SOME_TIME}\b(?=.* {_TRAVELLER}\b).*\b{_GOES}{_FROM_HOME}$|"
    rf"(?:soon|bientot) (?:(?:be|etre) )?(?:{_LEAVE}|{_AWAY}){_FROM_HOME}$|"
    r"(?:date is|date est) (?:set|fixed|confirmed|fixee|confirmee)|"
    r"(?:we|the boat|the expedition) (?:have |has |already )*(?:left|departed|set sail)|"
    r"(?:bateau|expedition|nous|on) (?:est |sommes |deja )*parti(?:e|s|es|r\w*)?|"
    r"(?:bateau|expedition|nous|on) (?:a|avons) (?:deja )?(?:quitte|appareille)|"
    rf"{_NOT_YET}(?:boat|it|financing|funding) (?:is|has been|s) "
    r"(?:already |fully )*(?:financed|funded|secured|confirmed)|"
    rf"{_NOT_YET}(?:financing|funding) (?:is|has been) (?:already |fully |now )*"
    r"(?:complete|guaranteed|obtained|raised|in place)|boat (?:is|has been) (?:fully )?paid|"
    r"we (?:have|ve) (?:already |now )*(?:(?:secured|raised|obtained|got) )?(?:all )?(?:the |our )?"
    r"(?:financing|funding|money)|"
    r"(?:bateau|financement|c) est (?:deja |entierement )*"
    r"(?:finance|acquis|confirme|assure|boucle)|"
    r"financement (?:est|a ete) (?:deja |entierement )*"
    r"(?:complet|garanti|obtenu|reuni|trouve|en place)|bateau (?:est|a ete) (?:entierement )?paye|"
    r"(?:nous avons|on a) (?:deja |enfin )*(?:(?:obtenu|reuni|boucle|trouve) )?(?:tout )?"
    r"(?:l |le |notre )?(?:argent|financement))\b"
)
# These sentences need no date to say that the voyage has begun.
_HAS_BEGUN = re.compile(
    rf"\b{_TRAVELLER} (?:"
    r"(?:(?:have|has|ve) been|am|are|is|m|re|s|suis|est|sommes|voila) "
    rf"{_ADVERBS}(?:{_AWAY}|en cours(?! (?:de|d) ))|"
    r"(?:am|are|is|m|re|s) (?:(?:already|now|currently) )+sailing|"
    r"(?:(?:am|are|is|m|re|s) sailing|naviguons|navigue)"
    r"(?:$| (?:already|now|right now|today|at the moment|"
    r"deja|maintenant|actuellement|en ce moment|aujourd hui))|"
    rf"(?:(?:have|has|ve) )?{_ADVERBS}"
    rf"(?:(?:started|begun|began) (?:the|our) {_JOURNEY}|set off|cast off|put to sea|weighed anchor)|"
    rf"(?:avons|ai|a) {_ADVERBS}"
    rf"(?:(?:commence|debute|entame) (?:le|la|l|notre) {_JOURNEY}|pris (?:la mer|le large)|"
    r"largue les amarres|leve l ancre|mis les voiles))\b|"
    rf"\b{_JOURNEY} (?:(?:has|s) )?{_ADVERBS}(?:started|begun|began)\b(?! (?:as|with)\b)|"
    rf"\b{_JOURNEY} (?:a|est) {_ADVERBS}(?:commence|debute|demarre)\b(?! (?:comme|avec|par)\b)"
)
# "Once we are at sea" waits for it. The simulation may be at sea.
_WAITS_FOR_IT = re.compile(
    r"\b(?:when|once|until|till|if|unless|before|after|as soon as|by the time|imagine|suppose|"
    r"quand|lorsque?|une fois|des|si|jusqu a ce|avant|apres|imagine[rz]|supposons)"
    r"(?: that| que?)?(?: the| our| le| la| l| notre)?$"
)
_SIMULATED = re.compile(r"\b(?:simulation|simulated|simulee?s?|film)\b")
_NOT_SIMULATED = re.compile(
    r"\b(?:not|no longer|isn t|pas|plus) (?:(?:just|only|in|en|a|an|the|une?|la|le) )*"
    r"(?:simulation|film)\b"
)
# "Departure depends on the financing" states the condition and promises nothing.
_CONDITION = re.compile(
    r"\b(?:departure (?:date )?"
    r"(?:(?:is|remains) (?:still )?(?:subject to|conditional on)|(?:still )?depends on) "
    r"(?:the )?(?:boat |boat s |boat being )?(?:financing|funding|financed|funded)"
    r"(?: of the boat)?|"
    r"depart (?:(?:est|reste) (?:encore |toujours )?(?:soumis|conditionne) au|"
    r"depend (?:encore |toujours )?du) financement(?: du bateau)?)\b"
)
# Only these words may stand around it, and a settled word needs its negation.
# "Which is in place" would turn the condition into a claim.
_AROUND_CONDITION = """
the our official date for now so and but it which is not yet has been in place set fixed secured
confirmed i cannot give a an exact you we are simulation mode until then
la le notre officiel date de pour l instant donc et mais il elle qui n est pas encore a ete en place
fixe fixee reuni acquis confirme confirmee je ne peux donner exacte vous nous sommes jusque
"""
_CONDITION_WORDS = frozenset(_AROUND_CONDITION.split())
_SETTLED = re.compile(
    r"\b(?<!not )(?<!not yet )(?<!not been )(?<!not yet been )(?<!pas )(?<!pas encore )"
    r"(?:in place|set|fixed|secured|confirmed|en place|fixee?|reuni|acquis|confirmee?)\b"
)


def _states_condition(words: str) -> bool:
    rest, found = _CONDITION.subn(" ", words)
    return bool(found) and _CONDITION_WORDS.issuperset(rest.split()) and not _SETTLED.search(rest)


def _says_it_has_begun(words: str) -> bool:
    if _SIMULATED.search(words) and not _NOT_SIMULATED.search(words):
        return False
    return any(
        not _WAITS_FOR_IT.search(words[: claim.start()].rstrip())
        for claim in _HAS_BEGUN.finditer(words)
    )


def unsafe_departure(sentence: str) -> bool:
    """Reject an unqualified date or a claim that the plan has become reality."""
    words = fold_text(sentence)
    if words in _DEPARTURE_LINES or _states_condition(words):
        return False
    return bool(
        REFERENCE_DATE.search(words)
        or _PLAN_MONTH.search(words)
        or _DEPARTURE_CLAIM.search(words)
        or _says_it_has_begun(words)
    )


def official_facts() -> dict[str, Any]:
    """Full P0-3 record, including the simulated sum and the film year.

    Passing this dict to the number guard allows ``2026`` and ``39384``.
    Use it for a briefing that quotes those figures in their framed sentences.
    Retrieval results start from ``speech_base_facts`` instead, then add only
    the facts of the passages that were actually returned.
    """

    return {
        "boat": BOAT,
        "vessel": VESSEL,
        "departure_date": OFFICIAL_DEPARTURE_DATE,
        "departure_day": OFFICIAL_DEPARTURE_DAY,
        "departure_month": OFFICIAL_DEPARTURE_MONTH,
        "departure_year": OFFICIAL_DEPARTURE_YEAR,
        "route_nm": OFFICIAL_ROUTE_NM,
        "route_role": ROUTE_ROLE,
        "crew_count": OFFICIAL_CREW_COUNT,
        "distance_unit": "nautical_miles",
        "simulated_approach_nm": SIMULATED_APPROACH_NM,
        "approach_role": APPROACH_ROLE,
        "simulation_year": SIMULATION_YEAR,
        "film_framing_en": FILM_FRAMING_EN,
        "film_framing_fr": FILM_FRAMING_FR,
        "payment_by_phone": False,
    }


def speech_base_facts() -> dict[str, Any]:
    """Figures every retrieved answer may speak.

    Departure, official route, and crew are always allowed.
    The 2026 film year and the 39384 simulation sum are not in this dict.
    """

    return {
        "boat": BOAT,
        "vessel": VESSEL,
        "departure_date": OFFICIAL_DEPARTURE_DATE,
        "departure_day": OFFICIAL_DEPARTURE_DAY,
        "departure_month": OFFICIAL_DEPARTURE_MONTH,
        "departure_year": OFFICIAL_DEPARTURE_YEAR,
        "route_nm": OFFICIAL_ROUTE_NM,
        "route_role": ROUTE_ROLE,
        "crew_count": OFFICIAL_CREW_COUNT,
        "distance_unit": "nautical_miles",
        "payment_by_phone": False,
    }
