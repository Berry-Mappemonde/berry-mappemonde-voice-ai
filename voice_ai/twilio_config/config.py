"""Immutable Conversation Relay settings for one spoken language."""

from __future__ import annotations

from dataclasses import dataclass

from voice_ai.twilio_config.constants import (
    DEFAULT_ACTION_URL,
    DEFAULT_STATUS_URL,
    DEFAULT_VOICE_ID,
    DEFAULT_WEBSOCKET_URL,
    DEPARTURE_SPOKEN_EN,
    DEPARTURE_SPOKEN_FR,
    ELEVENLABS_TEXT_NORMALIZATION,
    GREETING_INTERRUPTIBLE,
    REPORT_INPUT_DURING_AGENT_SPEECH,
    SESSION_INTERRUPTIBLE,
    STT_PROVIDER,
    TTS_PROVIDER,
)

WELCOME_EN = (
    "This is an AI voice, the Captain of Berry-Mappemonde. "
    f"{DEPARTURE_SPOKEN_EN} The expedition covers 38747 nautical miles "
    "and has a crew of 6. "
    "The 2026 NAVIGUIDE film is a virtual simulation, not the live voyage."
)
FALLBACK_EN = (
    "This is an AI voice. The Captain cannot stay on the line. "
    f"{DEPARTURE_SPOKEN_EN} The expedition covers 38747 nautical miles "
    "and has a crew of 6. "
    "The 2026 NAVIGUIDE film is a virtual simulation, not the live voyage."
)
WELCOME_FR = (
    "Je suis une voix artificielle, le capitaine de Berry-Mappemonde. "
    f"{DEPARTURE_SPOKEN_FR} L'expédition couvre 38747 milles nautiques "
    "et compte un équipage de 6 personnes. "
    "Le film NAVIGUIDE de 2026 est une simulation virtuelle, pas le voyage en cours."
)
FALLBACK_FR = (
    "Je suis une voix artificielle. Le capitaine ne peut pas rester en ligne. "
    f"{DEPARTURE_SPOKEN_FR} L'expédition couvre 38747 milles nautiques "
    "et compte un équipage de 6 personnes. "
    "Le film NAVIGUIDE de 2026 est une simulation virtuelle, pas le voyage en cours."
)
HINTS_EN = "Berry-Mappemonde, nautical miles, Captain, virtual simulation"
HINTS_FR = "Berry-Mappemonde, milles nautiques, capitaine, simulation virtuelle"


def normalize_language(language: str) -> str:
    """Return ``en`` or ``fr``. Accepts ``en-US`` and ``fr-FR``."""
    token = (language or "").strip().lower().replace("_", "-")
    if token in {"en", "en-us"}:
        return "en"
    if token in {"fr", "fr-fr"}:
        return "fr"
    raise ValueError(f"unsupported language: {language!r}")


@dataclass(frozen=True, slots=True)
class ConversationRelayConfig:
    """One Conversation Relay document, with no live credentials.

    ``voice_id`` is an ElevenLabs v4 placeholder (``-v4`` on the voice id,
    which is the form Twilio documents for v4). ``interruptible`` is the
    session barge-in value. The welcome greeting itself uses ``none`` so the
    AI disclosure is heard in full. ``dtmf_detection`` delivers keypresses
    and does not collect them for a transfer of value.
    """

    language: str
    secondary_language: str
    websocket_url: str
    action_url: str
    status_url: str
    voice_id: str
    welcome_greeting: str
    fallback_say: str
    hints: str
    interruptible: str = SESSION_INTERRUPTIBLE
    welcome_greeting_interruptible: str = GREETING_INTERRUPTIBLE
    dtmf_detection: bool = True
    tts_provider: str = TTS_PROVIDER
    transcription_provider: str = STT_PROVIDER
    application_reconnect: bool = True
    report_input_during_agent_speech: str = REPORT_INPUT_DURING_AGENT_SPEECH
    ignore_backchannel: bool = True
    elevenlabs_text_normalization: str = ELEVENLABS_TEXT_NORMALIZATION

    @classmethod
    def for_language(cls, language: str) -> ConversationRelayConfig:
        """English or French defaults. The other language is declared too."""
        key = normalize_language(language)
        if key == "en":
            return ENGLISH
        return FRENCH


ENGLISH = ConversationRelayConfig(
    language="en-US",
    secondary_language="fr-FR",
    websocket_url=DEFAULT_WEBSOCKET_URL,
    action_url=DEFAULT_ACTION_URL,
    status_url=DEFAULT_STATUS_URL,
    voice_id=DEFAULT_VOICE_ID,
    welcome_greeting=WELCOME_EN,
    fallback_say=FALLBACK_EN,
    hints=HINTS_EN,
)
FRENCH = ConversationRelayConfig(
    language="fr-FR",
    secondary_language="en-US",
    websocket_url=DEFAULT_WEBSOCKET_URL,
    action_url=DEFAULT_ACTION_URL,
    status_url=DEFAULT_STATUS_URL,
    voice_id=DEFAULT_VOICE_ID,
    welcome_greeting=WELCOME_FR,
    fallback_say=FALLBACK_FR,
    hints=HINTS_FR,
)
