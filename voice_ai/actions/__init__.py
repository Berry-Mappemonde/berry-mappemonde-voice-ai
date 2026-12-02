"""Call actions: public SMS links, crew handoff tickets, and latency fillers.

Nothing in this package places a phone call, transfers a live call, sends a
real SMS, or takes a payment. ``MockSmsSender`` and ``MockHandoffManager``
record the action in memory.
"""

from voice_ai.actions.fillers import (
    DEFAULT_FILLER_THRESHOLD_S,
    FILLER_LINES,
    FillerLineProvider,
)
from voice_ai.actions.handoff import (
    AUDIENCE_LABEL,
    HANDOFF_AUDIENCE,
    HANDOFF_REASONS,
    HandoffError,
    HandoffRejected,
    HandoffTicket,
    HumanHandoffManager,
    MockHandoffManager,
)
from voice_ai.actions.sms import (
    ALLOWLISTED_URLS,
    DEFAULT_SMS_PER_CALL,
    PUBLIC_HOME,
    PUBLIC_ORIGIN,
    PUBLIC_PAGES,
    SMS_TEMPLATES,
    MockSmsSender,
    SmsDelivery,
    SmsDestinationRejected,
    SmsLinkError,
    SmsLinkSender,
    SmsRateLimitError,
    SmsUrlRejected,
    allowlisted_url,
    canonical_public_url,
    page_for_url,
    render_sms,
)

__all__ = [
    "ALLOWLISTED_URLS",
    "AUDIENCE_LABEL",
    "DEFAULT_FILLER_THRESHOLD_S",
    "DEFAULT_SMS_PER_CALL",
    "FILLER_LINES",
    "HANDOFF_AUDIENCE",
    "HANDOFF_REASONS",
    "PUBLIC_HOME",
    "PUBLIC_ORIGIN",
    "PUBLIC_PAGES",
    "SMS_TEMPLATES",
    "FillerLineProvider",
    "HandoffError",
    "HandoffRejected",
    "HandoffTicket",
    "HumanHandoffManager",
    "MockHandoffManager",
    "MockSmsSender",
    "SmsDelivery",
    "SmsDestinationRejected",
    "SmsLinkError",
    "SmsLinkSender",
    "SmsRateLimitError",
    "SmsUrlRejected",
    "allowlisted_url",
    "canonical_public_url",
    "page_for_url",
    "render_sms",
]
