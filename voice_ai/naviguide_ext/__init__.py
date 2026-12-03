"""Extensions around the vendored NAVIGUIDE helpers. The vendored modules stay unchanged."""

from voice_ai.naviguide.spoken_guard import NO_NUMBER_FILTER
from voice_ai.naviguide_ext.guard import SpokenGuardResult, guard_spoken_reply
from voice_ai.naviguide_ext.transparency import (
    attach_ai_transparency,
    is_ai_generated_source,
    text_is_ai_generated,
    transparency_fields,
)

__all__ = [
    "NO_NUMBER_FILTER",
    "SpokenGuardResult",
    "attach_ai_transparency",
    "guard_spoken_reply",
    "is_ai_generated_source",
    "text_is_ai_generated",
    "transparency_fields",
]
