"""Environment names and per-call duration bounds for the cost guard.

Secrets stay in the process environment. This module stores names and the
non-secret hangup bounds: the baseline call length, the Q&A margin, and the
hard ceiling. ``KILL_SWITCH`` is not renamed or cleared here.
"""

from __future__ import annotations

import os

from voice_ai.cost_guard.errors import CostGuardConfigError

AUTH_TOKEN_ENV = "TWILIO_AUTH_TOKEN"
CAP_ENV = "VOICE_AI_COST_CAP_USD"
STATE_PATH_ENV = "VOICE_AI_COST_GUARD_STATE_PATH"
GEO_ALLOWLIST_ENV = "VOICE_AI_GEO_ALLOWLIST"
PUBLIC_BASE_URL_ENV = "PUBLIC_BASE_URL"

USAGE_TRIGGER_PATH = "/twilio/usage-trigger"
HEALTH_PATH = "/health/cost-guard"

# Baseline hangup when the caller does not name a length. Same default as
# ``MAX_CALL_SECONDS`` on the Captain process. 900 seconds covers the French
# film (742 seconds) and stays under the hard ceiling. The cost guard and
# ``KILL_SWITCH`` are separate gates and can still end the call sooner.
MAX_CALL_SECONDS_ENV = "MAX_CALL_SECONDS"
DEFAULT_CALL_FLOOR_SECONDS = 900

# Extra seconds kept after the requested narration for questions.
CALL_QA_MARGIN_SECONDS_ENV = "VOICE_AI_CALL_QA_MARGIN_SECONDS"
DEFAULT_QA_MARGIN_SECONDS = 180

# Spoken length of the written French film: 1793 words at 145 words per
# minute, rounded up to a whole second. The hard ceiling is that narration
# plus the Q&A margin. Configuration may lower it. Nothing may raise it.
# These integers size the hangup. They are not spoken expedition figures.
FRENCH_FILM_WORDS = 1793
NARRATION_WORDS_PER_MINUTE = 145
FULL_NARRATION_SECONDS = (
    FRENCH_FILM_WORDS * 60 + NARRATION_WORDS_PER_MINUTE - 1
) // NARRATION_WORDS_PER_MINUTE
ABSOLUTE_CALL_CEILING_SECONDS = FULL_NARRATION_SECONDS + DEFAULT_QA_MARGIN_SECONDS
DEFAULT_CALL_CEILING_SECONDS = ABSOLUTE_CALL_CEILING_SECONDS
CALL_CEILING_SECONDS_ENV = "VOICE_AI_CALL_CEILING_SECONDS"

DAILY_CALL_MINUTES_CAP_ENV = "DAILY_CALL_MINUTES_CAP"
MAX_CONCURRENT_CALLS_ENV = "MAX_CONCURRENT_CALLS"
DEFAULT_DAILY_CALL_MINUTES_CAP = 60
DEFAULT_MAX_CONCURRENT_CALLS = 2


def positive_limit_from_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    raw = raw.strip()
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 9 or int(raw) < 1:
        raise CostGuardConfigError(f"{name} must be a positive integer")
    return int(raw)
