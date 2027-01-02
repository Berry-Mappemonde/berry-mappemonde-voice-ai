"""Official P0-3 figures for the keypad briefing.

The values are local constants. This module does not read the network.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from voice_ai.offline_pack.facts import DEPARTURE, OFFICIAL_DEPARTURE_DATE

DEPARTURE_DATE = OFFICIAL_DEPARTURE_DATE
DEPARTURE_EN = DEPARTURE["en"]
DEPARTURE_FR = DEPARTURE["fr"]
ROUTE_NM = 38747
ROUTE_DISPLAY_EN = "38,747"
ROUTE_DISPLAY_FR = "38 747"
CREW_COUNT = 6
FILM_YEAR = 2026
FILM_FRAMING_EN = "2026 virtual simulation"
FILM_FRAMING_FR = "simulation virtuelle de 2026"
FILM_CHAPTER = "leg-0"

# id, English name, French name. Spoken prompts name the first calls only.
STOPS: tuple[tuple[str, str, str], ...] = (
    ("la-rochelle", "La Rochelle", "La Rochelle"),
    ("ajaccio", "Ajaccio", "Ajaccio"),
    ("fort-de-france", "Fort-de-France", "Fort-de-France"),
)

BRIEFING_FACTS: Mapping[str, Any] = MappingProxyType(
    {
        "departure_date": DEPARTURE_DATE,
        "departure_spoken_en": DEPARTURE_EN,
        "departure_spoken_fr": DEPARTURE_FR,
        "route_nm": ROUTE_NM,
        "route_nm_display_en": ROUTE_DISPLAY_EN,
        "route_nm_display_fr": ROUTE_DISPLAY_FR,
        "crew_count": CREW_COUNT,
        "film_year": FILM_YEAR,
        "film_framing": FILM_FRAMING_EN,
    }
)
