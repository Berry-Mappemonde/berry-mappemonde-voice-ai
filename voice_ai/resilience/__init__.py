"""Call resilience for the Captain: memory, reconnect, LLM fallback, anti-fraud.

Stores and guards in this package stay on the voice plane. They do not call
NAVIGUIDE, Twilio, or a payments API. Caller ids are salted SHA-256 digests
before they are used as keys.
"""

from voice_ai.resilience.antifraud import (
    CIRCUIT_OPEN,
    PAYMENT_COERCION,
    PROMPT_INJECTION,
    RATE_LIMIT,
    SOCIAL_ENGINEERING,
    AntiFraudGuard,
    FraudDecision,
    fraud_reasons,
)
from voice_ai.resilience.caller_hash import hash_caller_id, redact_phone_numbers
from voice_ai.resilience.fallback import (
    CANNED_CAPTAIN_EN,
    CANNED_CAPTAIN_FR,
    CANNED_SOURCE,
    FallbackLLMProvider,
    canned_captain_reply,
)
from voice_ai.resilience.memory import (
    BackgroundJsonMemoryStore,
    ConversationMemoryStore,
    JsonMemoryStore,
    MemoryRecord,
    SqliteMemoryStore,
)
from voice_ai.resilience.reconnect import (
    ConversationTurn,
    SessionReconnectManager,
    SessionSnapshot,
)

__all__ = [
    "CANNED_CAPTAIN_EN",
    "CANNED_CAPTAIN_FR",
    "CANNED_SOURCE",
    "CIRCUIT_OPEN",
    "PAYMENT_COERCION",
    "PROMPT_INJECTION",
    "RATE_LIMIT",
    "SOCIAL_ENGINEERING",
    "AntiFraudGuard",
    "BackgroundJsonMemoryStore",
    "ConversationMemoryStore",
    "ConversationTurn",
    "FallbackLLMProvider",
    "FraudDecision",
    "JsonMemoryStore",
    "MemoryRecord",
    "SessionReconnectManager",
    "SessionSnapshot",
    "SqliteMemoryStore",
    "canned_captain_reply",
    "fraud_reasons",
    "hash_caller_id",
    "redact_phone_numbers",
]
