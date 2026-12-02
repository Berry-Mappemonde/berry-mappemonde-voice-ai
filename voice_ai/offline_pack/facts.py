"""Canonical expedition figures for the offline pack.

P0-3 is fixed here and checked again when the dataset loads:

* official departure ``2027-05-15`` (15 May 2027)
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

from typing import Any

OFFICIAL_DEPARTURE_DATE = "2027-05-15"
OFFICIAL_DEPARTURE_DAY = 15
OFFICIAL_DEPARTURE_MONTH = 5
OFFICIAL_DEPARTURE_YEAR = 2027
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
