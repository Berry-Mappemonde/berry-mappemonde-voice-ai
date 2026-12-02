"""Offline DTMF navigation and zero-PII post-call summaries.

One keypad digit selects an expedition briefing, the 2026 virtual-simulation
film, stops, or a crew handoff. Longer digit sequences are refused and are
not stored. The post-call summary is built locally. This package does not
open a network connection and does not move money.
"""

from voice_ai.dtmf_menu.facts import (
    CREW_COUNT,
    DEPARTURE_DATE,
    DEPARTURE_EN,
    FILM_CHAPTER,
    FILM_FRAMING_EN,
    FILM_YEAR,
    ROUTE_DISPLAY_EN,
    ROUTE_NM,
)
from voice_ai.dtmf_menu.router import (
    MENU,
    DtmfMenuRouter,
    DtmfRoute,
    RefusalEvent,
)
from voice_ai.dtmf_menu.summary import CallSummary, CallSummaryGenerator

__all__ = [
    "CREW_COUNT",
    "DEPARTURE_DATE",
    "DEPARTURE_EN",
    "FILM_CHAPTER",
    "FILM_FRAMING_EN",
    "FILM_YEAR",
    "MENU",
    "ROUTE_DISPLAY_EN",
    "ROUTE_NM",
    "CallSummary",
    "CallSummaryGenerator",
    "DtmfMenuRouter",
    "DtmfRoute",
    "RefusalEvent",
]
