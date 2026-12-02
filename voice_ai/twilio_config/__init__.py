"""Offline Twilio Conversation Relay and Agent Connect dry-run tools.

The package builds TwiML and deployment manifests and validates them locally.
It does not open sockets, call Twilio, or call ElevenLabs.
"""

from voice_ai.twilio_config.config import ConversationRelayConfig
from voice_ai.twilio_config.manifest import TacVsCrManifestBuilder
from voice_ai.twilio_config.twiml import TwiMLBuilder
from voice_ai.twilio_config.validate import (
    ValidationResult,
    validate_config,
    validate_manifest,
    validate_twiml,
)

__all__ = [
    "ConversationRelayConfig",
    "TacVsCrManifestBuilder",
    "TwiMLBuilder",
    "ValidationResult",
    "validate_config",
    "validate_manifest",
    "validate_twiml",
]
