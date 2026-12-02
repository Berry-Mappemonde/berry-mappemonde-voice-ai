"""Public surface of voice_ai.naviguide_ext."""
import voice_ai.naviguide_ext as ext
from voice_ai.naviguide.spoken_guard import NO_NUMBER_FILTER
from voice_ai.naviguide_ext.guard import SpokenGuardResult, guard_spoken_reply
from voice_ai.naviguide_ext.transparency import (
    attach_ai_transparency,
    is_ai_generated_source,
    text_is_ai_generated,
    transparency_fields,
)


def test_public_helpers_are_reexported():
    assert ext.NO_NUMBER_FILTER is NO_NUMBER_FILTER
    assert ext.SpokenGuardResult is SpokenGuardResult
    assert ext.guard_spoken_reply is guard_spoken_reply
    assert ext.attach_ai_transparency is attach_ai_transparency
    assert ext.is_ai_generated_source is is_ai_generated_source
    assert ext.text_is_ai_generated is text_is_ai_generated
    assert ext.transparency_fields is transparency_fields
    assert list(ext.__all__) == [
        "NO_NUMBER_FILTER",
        "SpokenGuardResult",
        "attach_ai_transparency",
        "guard_spoken_reply",
        "is_ai_generated_source",
        "text_is_ai_generated",
        "transparency_fields",
    ]
