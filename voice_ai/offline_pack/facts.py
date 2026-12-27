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
_REFERENCE_DATE = re.compile(
    r"\b(?:(?:15|quinze|fifteen|fifteenth)(?: of)? (?:mai|may)|may (?:15|fifteenth)|"
    r"2027 0?5 15|(?:15 0?5|0?5 15) 2027)\b"
)
# "Until departure is confirmed" says that nothing has left, so it is not a claim.
_DEPARTURE_CLAIM = re.compile(
    r"\b(?:(?<!until )(?<!until the )departure(?: date| day| from la rochelle)? "
    r"(?:is|will|was|on|at|set|confirmed)|"
    r"(?<!jusqu au )depart(?: officiel| de la rochelle)? (?:est|sera|le|au|a|prevu|fixe|confirme)|"
    r"(?:departure|depart|partons|partira|partirons|part le|quitte|leave|leaves|set sail|"
    r"sets sail|sail|departs|appareillons)\b.*(?:\d+|utc|financ\w*|funded|today|demain|tomorrow)|"
    r"(?:date is|date est) (?:set|fixed|confirmed|fixee|confirmee)|"
    r"(?:we|the boat|the expedition) (?:have |has |already )*(?:left|departed|set sail)|"
    r"(?:bateau|expedition|nous|on) (?:est |sommes |a |deja )*(?:parti\w*|quitte|appareille)|"
    r"(?:boat|it|financing|funding) (?:is|has been|s) (?:already |fully )*"
    r"(?:financed|funded|secured|confirmed)|"
    r"(?:bateau|financement|c) est (?:deja |entierement )*(?:finance|acquis|confirme|assure))\b"
)


def unsafe_departure(sentence: str) -> bool:
    """Reject an unqualified date or a claim that the plan has become reality."""
    words = fold_text(sentence)
    if words in _DEPARTURE_LINES:
        return False
    return bool(_REFERENCE_DATE.search(words) or _DEPARTURE_CLAIM.search(words))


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
