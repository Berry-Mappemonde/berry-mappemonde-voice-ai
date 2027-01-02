"""Call language for the Conversation Relay session.

The TwiML session starts in English (``en-US``) and also offers French
(``fr-FR``). A switch is requested by the caller (a short phrase), by the
``lang`` field on a final ``prompt``, or by an explicit directive. Static
speech-to-text echoes the language already in use, so a caller phrase wins
over that echoed ``lang`` when they disagree.
"""

from __future__ import annotations

from collections.abc import Mapping

from voice_ai.app.twiml import PRIMARY_LANGUAGE, SECONDARY_LANGUAGE

DEFAULT_LANGUAGE = PRIMARY_LANGUAGE

_ALIASES = {
    "en": PRIMARY_LANGUAGE,
    "en-us": PRIMARY_LANGUAGE,
    "english": PRIMARY_LANGUAGE,
    "fr": SECONDARY_LANGUAGE,
    "fr-fr": SECONDARY_LANGUAGE,
    "french": SECONDARY_LANGUAGE,
    "francais": SECONDARY_LANGUAGE,
    "français": SECONDARY_LANGUAGE,
}

# Phrases are matched as substrings on the case-folded transcript. A single
# hit selects that language. Hits for both languages are ambiguous and ignored.
_INTENT_PHRASES: tuple[tuple[str, str], ...] = (
    ("speak in french", SECONDARY_LANGUAGE),
    ("speak french", SECONDARY_LANGUAGE),
    ("switch to french", SECONDARY_LANGUAGE),
    ("reply in french", SECONDARY_LANGUAGE),
    ("answer in french", SECONDARY_LANGUAGE),
    ("en français", SECONDARY_LANGUAGE),
    ("en francais", SECONDARY_LANGUAGE),
    ("parle français", SECONDARY_LANGUAGE),
    ("parle francais", SECONDARY_LANGUAGE),
    ("parler français", SECONDARY_LANGUAGE),
    ("parler francais", SECONDARY_LANGUAGE),
    ("parlez français", SECONDARY_LANGUAGE),
    ("parlez francais", SECONDARY_LANGUAGE),
    ("passe en français", SECONDARY_LANGUAGE),
    ("passe en francais", SECONDARY_LANGUAGE),
    ("passe au français", SECONDARY_LANGUAGE),
    ("passe au francais", SECONDARY_LANGUAGE),
    ("speak in english", PRIMARY_LANGUAGE),
    ("speak english", PRIMARY_LANGUAGE),
    ("switch to english", PRIMARY_LANGUAGE),
    ("reply in english", PRIMARY_LANGUAGE),
    ("answer in english", PRIMARY_LANGUAGE),
    ("en anglais", PRIMARY_LANGUAGE),
    ("parle anglais", PRIMARY_LANGUAGE),
    ("parler anglais", PRIMARY_LANGUAGE),
    ("parlez anglais", PRIMARY_LANGUAGE),
    ("passe en anglais", PRIMARY_LANGUAGE),
    ("passe à l'anglais", PRIMARY_LANGUAGE),
    ("passe a l'anglais", PRIMARY_LANGUAGE),
)

_LANGUAGE_NAMES = frozenset({"français", "francais", "english"})
_POLITE_SUFFIXES = (
    "s'il vous plaît",
    "s'il vous plait",
    "s'il te plaît",
    "s'il te plait",
    "svp",
    "please",
)

_DIRECTIVE_TYPES = {"directive", "switch_language"}


def canonical_language(value: object) -> str | None:
    """Return ``en-US`` or ``fr-FR`` when ``value`` names one of them."""
    if not isinstance(value, str):
        return None
    key = value.strip().lower().replace("_", "-")
    return _ALIASES.get(key)


def language_intent(voice: str) -> str | None:
    """Return the language a caller asked to switch to, if the request is unambiguous."""
    if not voice.strip():
        return None
    folded = voice.casefold().strip(" \t\n.!?,")
    bare = folded
    for suffix in _POLITE_SUFFIXES:
        ending = f" {suffix}"
        if bare.endswith(ending):
            bare = bare[: -len(ending)].rstrip(" ,")
            break
    if bare in _LANGUAGE_NAMES:
        return canonical_language(bare)
    found: list[str] = []
    for phrase, code in _INTENT_PHRASES:
        if phrase.casefold() in folded and code not in found:
            found.append(code)
    if len(found) == 1:
        return found[0]
    return None


def prompt_language(message: Mapping[str, object], voice: str) -> str | None:
    """Language requested by this final prompt, or None when nothing was asked.

    A caller phrase wins over ``lang``. Conversation Relay repeats the active
    transcription language on every prompt until the session actually switches,
    so the echoed tag must not block "speak French" / "parlez anglais".
    """
    intent = language_intent(voice)
    if intent is not None:
        return intent
    for key in ("lang", "language"):
        code = canonical_language(message.get(key))
        if code is not None:
            return code
    return None


def is_language_directive(message: Mapping[str, object]) -> bool:
    """True for an explicit mid-call language directive (not a caller prompt)."""
    kind = message.get("type")
    return isinstance(kind, str) and kind in _DIRECTIVE_TYPES


def directive_language(message: Mapping[str, object]) -> str | None:
    """Language named by a directive, or None when the directive has no known code."""
    for key in ("language", "lang", "ttsLanguage", "transcriptionLanguage"):
        code = canonical_language(message.get(key))
        if code is not None:
            return code
    return None


def language_message(code: str) -> dict[str, str]:
    """Twilio Conversation Relay message that switches TTS and transcription together."""
    return {
        "type": "language",
        "ttsLanguage": code,
        "transcriptionLanguage": code,
    }
