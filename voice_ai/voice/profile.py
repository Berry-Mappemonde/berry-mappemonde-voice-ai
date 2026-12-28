"""ElevenLabs v4 bilingual Captain voices for Conversation Relay.

Voice ids come from ``ELEVENLABS_VOICE_ID_EN`` and ``ELEVENLABS_VOICE_ID_FR``.
When either variable is unset, a placeholder id is used. This module does not
contact ElevenLabs or Twilio.

Conversation Relay reads the model and the settings from the ``voice``
attribute: ``{voice id}-{model}-{stability}_{similarity}``. v4 accepts a speed
of 1.0 only, so any other speed inside the documented 0.7 to 1.2 range is kept
on the profile and refused when the attribute is built.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from xml.etree import ElementTree

from voice_ai.voice.glossary import normalize_lang, stt_hints

PLACEHOLDER_VOICE_ID_EN = "placeholderENVoice01"
PLACEHOLDER_VOICE_ID_FR = "placeholderFRVoice01"
DEFAULT_STABILITY = 0.50
DEFAULT_SIMILARITY = 0.75
DEFAULT_SPEED = 1.0
DEFAULT_MODEL = "v4"
V4_MODELS = frozenset({"v4", "v4_turbo"})
TTS_PROVIDER = "ElevenLabs"
STT_PROVIDER = "Deepgram"
SPEECH_MODEL = "nova-3-general"
WELCOME_GREETING = "Captain speaking"
# Our own sanity limit; Twilio documents none. The French phone menu needs 242.
MAX_GREETING_CHARS = 300
_VOICE_ID = re.compile(r"[A-Za-z0-9]{8,40}\Z")
_XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>'
_LOCALES = {"en": "en-US", "fr": "fr-FR"}


@dataclass(frozen=True, slots=True)
class VoiceSettings:
    """Stability, similarity, and speed inside the Conversation Relay bounds."""

    stability: float = DEFAULT_STABILITY
    similarity: float = DEFAULT_SIMILARITY
    speed: float = DEFAULT_SPEED

    def __post_init__(self) -> None:
        object.__setattr__(self, "stability", _bounded("stability", self.stability, 0.0, 1.0))
        object.__setattr__(self, "similarity", _bounded("similarity", self.similarity, 0.0, 1.0))
        object.__setattr__(self, "speed", _bounded("speed", self.speed, 0.7, 1.2))


@dataclass(frozen=True, slots=True)
class CaptainVoiceProfile:
    """One Captain voice for English or French."""

    lang: str
    voice_id: str
    model: str = DEFAULT_MODEL
    settings: VoiceSettings = field(default_factory=VoiceSettings)

    def __post_init__(self) -> None:
        if self.lang not in _LOCALES:
            raise ValueError("lang must be en or fr")
        if not isinstance(self.voice_id, str) or _VOICE_ID.fullmatch(self.voice_id) is None:
            raise ValueError("voice_id must be 8 to 40 letters or digits")
        if self.model not in V4_MODELS:
            raise ValueError("model must be an ElevenLabs v4 model")
        if not isinstance(self.settings, VoiceSettings):
            raise TypeError("settings must be VoiceSettings")

    @property
    def locale(self) -> str:
        return _LOCALES[self.lang]

    def voice_attribute(self) -> str:
        """Return the Conversation Relay ``voice`` string for ElevenLabs v4."""
        if abs(self.settings.speed - 1.0) > 1e-9:
            raise ValueError("ElevenLabs v4 accepts speed 1.0 only")
        stability = f"{self.settings.stability:.2f}"
        similarity = f"{self.settings.similarity:.2f}"
        return f"{self.voice_id}-{self.model}-{stability}_{similarity}"


@dataclass(frozen=True, slots=True)
class BilingualCaptainVoices:
    """English and French Captain profiles for one call."""

    english: CaptainVoiceProfile
    french: CaptainVoiceProfile

    def __post_init__(self) -> None:
        if not isinstance(self.english, CaptainVoiceProfile) or self.english.lang != "en":
            raise ValueError("english must be an English CaptainVoiceProfile")
        if not isinstance(self.french, CaptainVoiceProfile) or self.french.lang != "fr":
            raise ValueError("french must be a French CaptainVoiceProfile")


def load_captain_profile(lang: str) -> CaptainVoiceProfile:
    """Load one profile. An unset voice id becomes the placeholder for ``lang``."""
    code = normalize_lang(lang)
    env_name = "ELEVENLABS_VOICE_ID_EN" if code == "en" else "ELEVENLABS_VOICE_ID_FR"
    raw = os.environ.get(env_name, "").strip()
    voice_id = raw or (PLACEHOLDER_VOICE_ID_EN if code == "en" else PLACEHOLDER_VOICE_ID_FR)
    if _VOICE_ID.fullmatch(voice_id) is None:
        raise ValueError(f"{env_name} is not a voice id")
    model = os.environ.get("ELEVENLABS_MODEL", "").strip().casefold() or DEFAULT_MODEL
    settings = VoiceSettings(
        stability=_env_float("ELEVENLABS_STABILITY", DEFAULT_STABILITY),
        similarity=_env_float("ELEVENLABS_SIMILARITY", DEFAULT_SIMILARITY),
        speed=_env_float("ELEVENLABS_SPEED", DEFAULT_SPEED),
    )
    return CaptainVoiceProfile(lang=code, voice_id=voice_id, model=model, settings=settings)


def load_bilingual_voices() -> BilingualCaptainVoices:
    """Load the English and French Captain profiles from the environment."""
    return BilingualCaptainVoices(
        english=load_captain_profile("en"),
        french=load_captain_profile("fr"),
    )


def language_attributes(profile: CaptainVoiceProfile) -> dict[str, str]:
    """Return the attributes of one nested ``<Language>`` element."""
    if not isinstance(profile, CaptainVoiceProfile):
        raise TypeError("profile must be CaptainVoiceProfile")
    return {
        "code": profile.locale,
        "ttsProvider": TTS_PROVIDER,
        "voice": profile.voice_attribute(),
        "transcriptionProvider": STT_PROVIDER,
        "speechModel": SPEECH_MODEL,
    }


def conversation_relay_attributes(
    *,
    websocket_url: str,
    profiles: BilingualCaptainVoices | None = None,
    welcome_greeting: str = WELCOME_GREETING,
) -> dict[str, str]:
    """Return the attributes of ``<ConversationRelay>`` for the English Captain.

    Text normalization on the provider is left off so this process, not the
    provider, decides how numbers are spoken.
    """
    active = profiles if profiles is not None else load_bilingual_voices()
    if not isinstance(active, BilingualCaptainVoices):
        raise TypeError("profiles must be BilingualCaptainVoices")
    return {
        "url": _require_wss(websocket_url),
        "welcomeGreeting": _require_greeting(welcome_greeting),
        "language": active.english.locale,
        "ttsProvider": TTS_PROVIDER,
        "voice": active.english.voice_attribute(),
        "transcriptionProvider": STT_PROVIDER,
        "speechModel": SPEECH_MODEL,
        "elevenlabsTextNormalization": "off",
        "applicationReconnect": "true",
        "interruptible": "any",
        "welcomeGreetingInterruptible": "any",
        "interruptSensitivity": "medium",
        "dtmfDetection": "true",
        "hints": stt_hints(),
    }


def build_conversation_relay_twiml(
    *,
    websocket_url: str,
    profiles: BilingualCaptainVoices | None = None,
    welcome_greeting: str = WELCOME_GREETING,
) -> str:
    """Return TwiML whose ``<ConversationRelay>`` element uses the v4 profiles."""
    active = profiles if profiles is not None else load_bilingual_voices()
    attributes = conversation_relay_attributes(
        websocket_url=websocket_url,
        profiles=active,
        welcome_greeting=welcome_greeting,
    )
    response = ElementTree.Element("Response")
    connect = ElementTree.SubElement(response, "Connect")
    relay = ElementTree.SubElement(connect, "ConversationRelay", attributes)
    for profile in (active.english, active.french):
        ElementTree.SubElement(relay, "Language", language_attributes(profile))
    body = ElementTree.tostring(response, encoding="unicode", short_empty_elements=True)
    return _XML_DECLARATION + body


def _bounded(name: str, value: object, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number) or number < low or number > high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return number


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if raw == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number") from None
    if not math.isfinite(value):
        raise ValueError(f"{name} must be a number")
    return value


def _require_wss(url: object) -> str:
    if not isinstance(url, str):
        raise TypeError("websocket_url must be a string")
    candidate = url.strip()
    if not candidate.startswith("wss://"):
        raise ValueError("websocket_url must start with wss://")
    if any(character in candidate for character in " \t\r\n<>\"'"):
        raise ValueError("websocket_url contains characters that are not allowed")
    parts = urlsplit(candidate)
    if parts.username or parts.password or "@" in parts.netloc or not parts.hostname:
        raise ValueError("websocket_url must not include credentials")
    return candidate


def _require_greeting(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError("welcome_greeting must be a string")
    greeting = value.strip()
    if not greeting or len(greeting) > MAX_GREETING_CHARS:
        raise ValueError(f"welcome_greeting must be 1 to {MAX_GREETING_CHARS} characters")
    if any(ord(character) < 32 for character in greeting):
        raise ValueError("welcome_greeting contains a control character")
    return greeting
