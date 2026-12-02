"""Vendored NAVIGUIDE helpers.

The modules in this package are copied from NAVIGUIDE and stay under the MIT
License. See LICENSE-NAVIGUIDE-MIT (Copyright (c) 2026 Berry-Mappemonde).
"""

from .ai_transparency import (
    enrich_llm_payload,
    is_ai_generated_source,
    text_is_ai_generated,
    transparency_fields,
    with_ai_transparency,
)
from .longitude import (
    delta_lon,
    interp_lon_shortest,
    lon_east_of,
    unwrap_lon,
    wrap_lon,
    wrap_lon_into,
)
from .spoken_guard import (
    NO_NUMBER_FILTER,
    expand_spoken_units,
    filter_numbers,
    spelled_numbers_to_digits,
    split_short_sentences,
)

__all__ = [
    "NO_NUMBER_FILTER",
    "delta_lon",
    "enrich_llm_payload",
    "expand_spoken_units",
    "filter_numbers",
    "interp_lon_shortest",
    "is_ai_generated_source",
    "lon_east_of",
    "spelled_numbers_to_digits",
    "split_short_sentences",
    "text_is_ai_generated",
    "transparency_fields",
    "unwrap_lon",
    "with_ai_transparency",
    "wrap_lon",
    "wrap_lon_into",
]
