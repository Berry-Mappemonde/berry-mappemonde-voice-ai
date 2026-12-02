"""Captain persona: narration, interrupts, and spoken replies.

The Captain narrates frozen film chapters and answers questions in short
spoken sentences. A request for a payment, a pledge, a card, a PayPal action,
or a donation is refused before any language model is called. Nothing in this
package takes, confirms, or changes money by voice or by DTMF.
"""

from voice_ai.persona.bible import (
    BIBLE,
    CharacterBible,
    load_bible,
)
from voice_ai.persona.film import (
    ChapterStarted,
    ChapterStartedListener,
    FilmNarration,
    NarrationCursor,
    SpokenLine,
)
from voice_ai.persona.guard import (
    MONEY_REFUSALS,
    Captain,
    LanguageModel,
    answer_caller,
    is_money_request,
    refuse_money,
)
from voice_ai.persona.prompts import (
    CAPTAIN_SYSTEM_PROMPTS,
    normalize_language,
    system_prompt,
)
from voice_ai.persona.validator import (
    CharacterBreak,
    PersonaConsistencyValidator,
    ValidationResult,
)

__all__ = [
    "BIBLE",
    "CAPTAIN_SYSTEM_PROMPTS",
    "MONEY_REFUSALS",
    "Captain",
    "ChapterStarted",
    "ChapterStartedListener",
    "CharacterBible",
    "CharacterBreak",
    "FilmNarration",
    "LanguageModel",
    "NarrationCursor",
    "PersonaConsistencyValidator",
    "SpokenLine",
    "ValidationResult",
    "answer_caller",
    "is_money_request",
    "load_bible",
    "normalize_language",
    "refuse_money",
    "system_prompt",
]
