"""ElevenLabs v4 Captain voices and the maritime pronunciation glossary.

Profiles read environment variable names only and use placeholders when those
variables are unset. Nothing in this package opens a network connection.
"""

from voice_ai.voice.glossary import apply_maritime_glossary, normalize_lang, stt_hints
from voice_ai.voice.profile import (
    DEFAULT_MODEL,
    DEFAULT_SIMILARITY,
    DEFAULT_SPEED,
    DEFAULT_STABILITY,
    PLACEHOLDER_VOICE_ID_EN,
    PLACEHOLDER_VOICE_ID_FR,
    BilingualCaptainVoices,
    CaptainVoiceProfile,
    VoiceSettings,
    build_conversation_relay_twiml,
    conversation_relay_attributes,
    language_attributes,
    load_bilingual_voices,
    load_captain_profile,
)

__all__ = [
    "DEFAULT_MODEL",
    "DEFAULT_SIMILARITY",
    "DEFAULT_SPEED",
    "DEFAULT_STABILITY",
    "PLACEHOLDER_VOICE_ID_EN",
    "PLACEHOLDER_VOICE_ID_FR",
    "BilingualCaptainVoices",
    "CaptainVoiceProfile",
    "VoiceSettings",
    "apply_maritime_glossary",
    "build_conversation_relay_twiml",
    "conversation_relay_attributes",
    "language_attributes",
    "load_bilingual_voices",
    "load_captain_profile",
    "normalize_lang",
    "stt_hints",
]
