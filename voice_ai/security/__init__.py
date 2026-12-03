"""Twilio webhook authentication and zero-PII call telemetry.

The helpers in this package validate ``X-Twilio-Signature`` and emit structured
call logs. They do not open a socket, and they do not collect money.
"""

from voice_ai.security.signatures import (
    TwilioSignatureMiddleware,
    compute_signature,
    require_twilio_signature,
    signature_is_valid,
    signatures_required,
    signed_webhook_url,
)
from voice_ai.security.telemetry import CallTelemetry, CallTelemetryLogger

__all__ = [
    "CallTelemetry",
    "CallTelemetryLogger",
    "TwilioSignatureMiddleware",
    "compute_signature",
    "require_twilio_signature",
    "signature_is_valid",
    "signatures_required",
    "signed_webhook_url",
]
