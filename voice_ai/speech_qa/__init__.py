"""Offline speech-quality lint and pronunciation hints for the Captain.

``SpeechQualityLinter`` and ``sanitize_for_tts`` clean text before it is
spoken. The pronunciation table is local data shaped like an ElevenLabs v4
alias or IPA rule. ConversationRelay receives the alias as plain text.
This package does not call ElevenLabs, Twilio, or the network.
"""

from voice_ai.speech_qa.corpus import audit_repository, load_samples
from voice_ai.speech_qa.lexicon import (
    LEXICON,
    PronunciationHint,
    apply_pronunciation,
    lookup_pronunciation,
    pronunciation_rules,
)
from voice_ai.speech_qa.lint import (
    DEFAULT_MAX_CHARS,
    DEFAULT_MAX_WORDS,
    SpeechIssue,
    SpeechLint,
    SpeechQualityLinter,
    number_tokens,
    sanitize_for_tts,
)

__all__ = [
    "DEFAULT_MAX_CHARS",
    "DEFAULT_MAX_WORDS",
    "LEXICON",
    "PronunciationHint",
    "SpeechIssue",
    "SpeechLint",
    "SpeechQualityLinter",
    "apply_pronunciation",
    "audit_repository",
    "load_samples",
    "lookup_pronunciation",
    "number_tokens",
    "pronunciation_rules",
    "sanitize_for_tts",
]
