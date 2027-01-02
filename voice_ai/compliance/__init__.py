"""Caller AI-transparency, privacy consent, and opt-out.

Offline pack for Berry-Mappemonde voice calls. It does not open a socket,
call an API, or take a payment. Audit records use a caller hash and never
a raw phone number.

Run the gate with ``python -m voice_ai.compliance --check``.
"""

from voice_ai.compliance.cli import main
from voice_ai.compliance.consent import (
    CREW_COUNT,
    DEFAULT_RETENTION_TTL_SECONDS,
    DEPARTURE_DATE,
    DEPARTURE_EN,
    DISCLOSURE_EN,
    DISCLOSURE_FR,
    FILM_YEAR,
    OPT_OUT_PHRASES,
    ROUTE_NM,
    ROUTE_NM_EN,
    ConsentPolicyManager,
    ForgettableStore,
    InMemoryForgettableStore,
    OpeningDisclosure,
    OptOutAuditEvent,
    OptOutDecision,
    detect_opt_out,
    handle_opt_out,
    opening_disclosure,
    require_caller_hash,
)
from voice_ai.compliance.opt_out import asks_about_deletion, mentions_erasing
from voice_ai.compliance.report import ComplianceReportGenerator

__all__ = [
    "CREW_COUNT",
    "DEFAULT_RETENTION_TTL_SECONDS",
    "DEPARTURE_DATE",
    "DEPARTURE_EN",
    "DISCLOSURE_EN",
    "DISCLOSURE_FR",
    "FILM_YEAR",
    "OPT_OUT_PHRASES",
    "ROUTE_NM",
    "ROUTE_NM_EN",
    "ComplianceReportGenerator",
    "ConsentPolicyManager",
    "ForgettableStore",
    "InMemoryForgettableStore",
    "OpeningDisclosure",
    "OptOutAuditEvent",
    "OptOutDecision",
    "asks_about_deletion",
    "detect_opt_out",
    "handle_opt_out",
    "main",
    "mentions_erasing",
    "opening_disclosure",
    "require_caller_hash",
]
