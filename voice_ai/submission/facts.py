"""Official P0-3 figures for the Devpost pack.

The 2026 film is the virtual simulation. Its approach sum stays a different
figure from the official route. This module does not open a socket.
"""

from __future__ import annotations

OFFICIAL_DEPARTURE_ISO = "2027-05-15"
OFFICIAL_DEPARTURE_EN = "15 May 2027"
# No text gives the date without its condition.
DEPARTURE_SENTENCE = (
    f"Departure is envisaged from {OFFICIAL_DEPARTURE_EN}, once the boat is financed."
)
OFFICIAL_ROUTE_NM = 38747
OFFICIAL_SIMULATED_APPROACH_NM = 39384
OFFICIAL_CREW = 6
OFFICIAL_SIMULATION_YEAR = 2026

CONFLATION_PHRASES: tuple[str, ...] = (
    "15 May 2026",
    "15 mai 2026",
    "2026-05-15",
)


def comma_grouped(value: int) -> str:
    """Render a distance with thousands separators. Independent of locale."""

    return f"{value:,}"


ROUTE_PROSE = comma_grouped(OFFICIAL_ROUTE_NM)
SIMULATED_PROSE = comma_grouped(OFFICIAL_SIMULATED_APPROACH_NM)
SEPARATION_SENTENCE = f"{SIMULATED_PROSE} nautical miles is not the official route."
FILM_SENTENCE = (
    f"The {OFFICIAL_SIMULATION_YEAR} film is the "
    f"{OFFICIAL_SIMULATION_YEAR} virtual simulation."
)
CREW_PHRASE = f"crew of {OFFICIAL_CREW}"


def required_fact_needles() -> tuple[str, ...]:
    """Phrases the submission corpus has to contain."""

    return (
        DEPARTURE_SENTENCE,
        OFFICIAL_DEPARTURE_ISO,
        ROUTE_PROSE,
        str(OFFICIAL_ROUTE_NM),
        CREW_PHRASE,
        f"{OFFICIAL_SIMULATION_YEAR} virtual simulation",
        SIMULATED_PROSE,
        str(OFFICIAL_SIMULATED_APPROACH_NM),
        SEPARATION_SENTENCE,
        FILM_SENTENCE,
    )
