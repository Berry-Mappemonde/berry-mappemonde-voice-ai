"""Environment variable names for the cost guard.

Values stay in the process environment. This module stores names only.
"""

from __future__ import annotations

AUTH_TOKEN_ENV = "TWILIO_AUTH_TOKEN"
CAP_ENV = "VOICE_AI_COST_CAP_USD"
STATE_PATH_ENV = "VOICE_AI_COST_GUARD_STATE_PATH"
GEO_ALLOWLIST_ENV = "VOICE_AI_GEO_ALLOWLIST"
PUBLIC_BASE_URL_ENV = "PUBLIC_BASE_URL"

USAGE_TRIGGER_PATH = "/twilio/usage-trigger"
HEALTH_PATH = "/health/cost-guard"
