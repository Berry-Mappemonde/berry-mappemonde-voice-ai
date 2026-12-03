"""Build Conversation Relay TwiML for the Captain.

ElevenLabs speaks, Deepgram transcribes. The session starts in ``en-US`` and
offers ``fr-FR``. The WebSocket URL carries a per-call token issued by ``/twiml``.

``build_captain_twiml`` is the live Captain document: ElevenLabs v4 bilingual
voices from ``ELEVENLABS_VOICE_ID_EN`` / ``ELEVENLABS_VOICE_ID_FR``, Deepgram
``nova-3-general``, and the maritime STT hints (see ``voice_ai.voice.profile``).
``build_conversation_relay_twiml`` is the older raw-voice-id document.
"""

from __future__ import annotations

import dataclasses
import os
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

from starlette.requests import Request

from voice_ai.voice import profile as voice_profile

WELCOME_GREETING = "Captain speaking"
TTS_PROVIDER = "ElevenLabs"
STT_PROVIDER = "Deepgram"
PRIMARY_LANGUAGE = "en-US"
SECONDARY_LANGUAGE = "fr-FR"
_XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>'


VOICE_ID_EN_ENV = "ELEVENLABS_VOICE_ID_EN"
VOICE_ID_FR_ENV = "ELEVENLABS_VOICE_ID_FR"
LEGACY_VOICE_ID_ENV = "ELEVENLABS_VOICE_ID"
PUBLIC_BASE_URL_ENV = "PUBLIC_BASE_URL"
_VOICE_SETTING_ENVS = (
    ("ELEVENLABS_STABILITY", "stability"),
    ("ELEVENLABS_SIMILARITY", "similarity"),
    ("ELEVENLABS_SPEED", "speed"),
)


def conversation_relay_websocket_url(request: Request, token: str) -> str:
    """Return ``ws(s)://<public host>/ws?token=...`` for this call."""
    configured = _env(PUBLIC_BASE_URL_ENV)
    if configured:
        return _configured_websocket_url(configured, token)
    safe_token = quote(token, safe="")
    scheme = "wss" if request.url.scheme == "https" else "ws"
    return f"{scheme}://{request.url.netloc}/ws?token={safe_token}"


def _configured_websocket_url(configured: str, token: str) -> str:
    safe_token = quote(token, safe="")
    base = configured.rstrip("/")
    if "://" not in base:
        base = f"https://{base}"
    parsed = urlsplit(base)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    prefix = parsed.path.rstrip("/")
    return f"{scheme}://{parsed.netloc}{prefix}/ws?token={safe_token}"


def load_captain_voices() -> voice_profile.BilingualCaptainVoices:
    """Load the v4 bilingual profiles.

    English: ``ELEVENLABS_VOICE_ID_EN``, else ``ELEVENLABS_VOICE_ID``.
    French: ``ELEVENLABS_VOICE_ID_FR``, else the English voice id above, so a
    configured English voice is never paired with the French placeholder.
    """
    voices = voice_profile.load_bilingual_voices()
    english_id = _env(VOICE_ID_EN_ENV) or _env(LEGACY_VOICE_ID_ENV)
    english = voices.english
    if english_id and not _env(VOICE_ID_EN_ENV):
        english = dataclasses.replace(english, voice_id=english_id)
    french = voices.french
    if english_id and not _env(VOICE_ID_FR_ENV):
        french = dataclasses.replace(french, voice_id=english_id)
    return voice_profile.BilingualCaptainVoices(english=english, french=french)


def build_captain_twiml(*, websocket_url: str) -> str:
    """Return the live Captain TwiML built from the v4 bilingual voice profile."""
    return voice_profile.build_conversation_relay_twiml(
        websocket_url=websocket_url,
        profiles=load_captain_voices(),
        welcome_greeting=WELCOME_GREETING,
    )


def captain_twiml_problems() -> list[str]:
    """Name every setting that would break or degrade the live Captain TwiML.

    Messages name the setting and never include its value. An empty list means
    ``build_captain_twiml`` succeeds with the current environment.
    """
    problems: list[str] = []
    for name in (VOICE_ID_EN_ENV, VOICE_ID_FR_ENV, LEGACY_VOICE_ID_ENV):
        raw = _env(name)
        if raw and not _is_voice_id(raw):
            problems.append(f"{name} is not an ElevenLabs voice id (8 to 40 letters or digits)")
    if not _env(VOICE_ID_EN_ENV) and not _env(LEGACY_VOICE_ID_ENV):
        problems.append(
            f"{VOICE_ID_EN_ENV} and {LEGACY_VOICE_ID_ENV} are both unset, "
            "so calls would use a placeholder voice"
        )
    model = _env("ELEVENLABS_MODEL").casefold() or voice_profile.DEFAULT_MODEL
    if model not in voice_profile.V4_MODELS:
        problems.append("ELEVENLABS_MODEL must be v4 or v4_turbo")
    for name, field in _VOICE_SETTING_ENVS:
        raw = _env(name)
        if not raw:
            continue
        try:
            settings = voice_profile.VoiceSettings(**{field: float(raw)})
        except (TypeError, ValueError):
            problems.append(f"{name} is not a number inside the Conversation Relay range")
            continue
        if field == "speed" and abs(settings.speed - 1.0) > 1e-9:
            problems.append(f"{name} must be 1.0 for ElevenLabs v4")
    problems.extend(_public_base_url_problems())
    if not problems:
        try:
            build_captain_twiml(websocket_url="wss://voice.invalid/ws?token=probe")
        except (TypeError, ValueError) as exc:
            problems.append(f"the ElevenLabs voice profile cannot be built ({exc})")
    return problems


def _public_base_url_problems() -> list[str]:
    configured = _env(PUBLIC_BASE_URL_ENV)
    if not configured:
        return [f"{PUBLIC_BASE_URL_ENV} is unset; Twilio needs an https:// origin"]
    placeholder = voice_profile.BilingualCaptainVoices(
        english=voice_profile.CaptainVoiceProfile(
            lang="en", voice_id=voice_profile.PLACEHOLDER_VOICE_ID_EN
        ),
        french=voice_profile.CaptainVoiceProfile(
            lang="fr", voice_id=voice_profile.PLACEHOLDER_VOICE_ID_FR
        ),
    )
    try:
        voice_profile.conversation_relay_attributes(
            websocket_url=_configured_websocket_url(configured, "probe"),
            profiles=placeholder,
        )
    except (TypeError, ValueError):
        return [f"{PUBLIC_BASE_URL_ENV} must be an https:// origin with a host and no credentials"]
    return []


def _is_voice_id(value: str) -> bool:
    try:
        voice_profile.CaptainVoiceProfile(lang="en", voice_id=value)
    except ValueError:
        return False
    return True


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def build_conversation_relay_twiml(*, websocket_url: str, voice_id: str | None = None) -> str:
    """Return TwiML that connects the call to ``websocket_url``."""
    response = ElementTree.Element("Response")
    connect = ElementTree.SubElement(response, "Connect")
    attributes = {
        "url": websocket_url,
        "welcomeGreeting": WELCOME_GREETING,
        "language": PRIMARY_LANGUAGE,
        "ttsProvider": TTS_PROVIDER,
        "transcriptionProvider": STT_PROVIDER,
        "applicationReconnect": "true",
    }
    if voice_id:
        attributes["voice"] = voice_id
    relay = ElementTree.SubElement(connect, "ConversationRelay", attributes)
    language = {
        "code": SECONDARY_LANGUAGE,
        "ttsProvider": TTS_PROVIDER,
        "transcriptionProvider": STT_PROVIDER,
    }
    if voice_id:
        language["voice"] = voice_id
    ElementTree.SubElement(relay, "Language", language)
    body = ElementTree.tostring(response, encoding="unicode", short_empty_elements=True)
    return _XML_DECLARATION + body
