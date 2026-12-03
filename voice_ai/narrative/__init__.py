"""Deterministic narrative condensation, disk cache, and 2026/2027 alignment.

The spoken film is the 2026 virtual simulation. Its approach sum stays
separate from the official route. Nothing in this package opens a socket.
"""

from voice_ai.narrative.budget import (
    FILM_ESTIMATE_CPS,
    SUPPORTED_DURATIONS_S,
    film_char_budget,
    film_estimated_seconds,
    resolve_duration,
)
from voice_ai.narrative.cache import CACHE_ENV, DEFAULT_CACHE_DIR, NarrativeCache
from voice_ai.narrative.calendar import (
    OFFICIAL_LEG_COUNT,
    SIMULATION_CHAPTER_COUNT,
    alignment_brief,
    load_alignment,
)
from voice_ai.narrative.condense import condense_written_plan
from voice_ai.narrative.equator import EQUATOR_BAND_DEG, place_phrase
from voice_ai.narrative.legs import chapter_metrics, legs_from_clock, opening_nm_label
from voice_ai.narrative.pregenerate import pregenerate_plan
from voice_ai.narrative.sea_days import spoken_sea_days
from voice_ai.narrative.stops import norm_stop, nova_scotia, same_stop

__all__ = [
    "CACHE_ENV",
    "DEFAULT_CACHE_DIR",
    "EQUATOR_BAND_DEG",
    "FILM_ESTIMATE_CPS",
    "OFFICIAL_LEG_COUNT",
    "SIMULATION_CHAPTER_COUNT",
    "SUPPORTED_DURATIONS_S",
    "NarrativeCache",
    "alignment_brief",
    "chapter_metrics",
    "condense_written_plan",
    "film_char_budget",
    "film_estimated_seconds",
    "legs_from_clock",
    "load_alignment",
    "norm_stop",
    "nova_scotia",
    "opening_nm_label",
    "place_phrase",
    "pregenerate_plan",
    "resolve_duration",
    "same_stop",
    "spoken_sea_days",
]
