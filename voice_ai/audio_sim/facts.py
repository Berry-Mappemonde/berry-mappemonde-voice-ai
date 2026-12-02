"""Official expedition figures this simulator is required to keep.

The spoken demo may only quote these figures when a local tool supplies
them. The 2026 film is the virtual simulation, not the official departure.
"""

from __future__ import annotations

OFFICIAL_DEPARTURE = "2027-05-15"
OFFICIAL_ROUTE_NM = 38747
OFFICIAL_CREW = 6
OFFICIAL_SIMULATION_YEAR = 2026


def grouped_route_nm() -> str:
    """Return the official route with a thousands separator."""

    return f"{OFFICIAL_ROUTE_NM:,}"


def assert_catalog() -> None:
    """Fail if the vendored catalog drifts from the official figures."""

    from voice_ai.tools.catalog import (
        CREW_COUNT,
        DEPARTURE_DATE,
        ROUTE_NM,
        SIMULATED_APPROACH_NM,
        SIMULATION_YEAR,
    )

    if DEPARTURE_DATE != OFFICIAL_DEPARTURE:
        raise RuntimeError("official departure drifted")
    if ROUTE_NM != OFFICIAL_ROUTE_NM:
        raise RuntimeError("official route drifted")
    if CREW_COUNT != OFFICIAL_CREW:
        raise RuntimeError("official crew drifted")
    if SIMULATION_YEAR != OFFICIAL_SIMULATION_YEAR:
        raise RuntimeError("simulation year drifted")
    if SIMULATED_APPROACH_NM == ROUTE_NM:
        raise RuntimeError("simulation sum must stay distinct from the official route")
