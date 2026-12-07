"""W5 cost guard for the Captain voice plane.

Signed usage callbacks can trip a kill switch. While the switch is active
the package renders bilingual unavailable TwiML. Inbound voice geo policy
stays inside the US and EU allowlist, and outbound dialing stays off.

See ``docs/VA-32-COST-GUARD-KILLSWITCH.md``.
"""

from __future__ import annotations

import logging

from voice_ai.cost_guard.call_budget import (
    CallBudget,
    effective_max_call_seconds,
    resolve_call_budget,
)
from voice_ai.cost_guard.geo import (
    BASE_INBOUND_ALLOWLIST,
    EU_MEMBER_ISO2,
    US_ISO2,
    GeoPolicy,
    GeoPolicyValidator,
)
from voice_ai.cost_guard.router import build_router, create_cost_guard_app
from voice_ai.cost_guard.store import KillSwitchState, KillSwitchStore
from voice_ai.cost_guard.twiml import unavailable_twiml

logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    "BASE_INBOUND_ALLOWLIST",
    "EU_MEMBER_ISO2",
    "US_ISO2",
    "CallBudget",
    "GeoPolicy",
    "GeoPolicyValidator",
    "KillSwitchState",
    "KillSwitchStore",
    "build_router",
    "create_cost_guard_app",
    "effective_max_call_seconds",
    "resolve_call_budget",
    "unavailable_twiml",
]
