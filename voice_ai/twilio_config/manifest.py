"""Deployment manifests for raw Conversation Relay and Twilio Agent Connect.

Both modes describe the same Conversation Relay media path. The selected mode
is the single switch ``TWILIO_INTEGRATION_MODE=cr|tac`` from VA-7. This module
does not install the Agent Connect SDK and does not call Twilio.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from voice_ai.twilio_config.config import ConversationRelayConfig
from voice_ai.twilio_config.constants import (
    CREW,
    DECISION_DATE,
    DECISION_SOURCE,
    DEPARTURE_DATE,
    DEPARTURE_SPOKEN_EN,
    DEPARTURE_SPOKEN_FR,
    FILM_FRAMING_EN,
    FILM_FRAMING_FR,
    FILM_NAME,
    INTEGRATION_MODE_ENV,
    INTEGRATION_MODES,
    ROUTE_NM,
    ROUTE_NM_DISPLAY,
    SCHEMA,
    SECRET_PLACEHOLDER,
    SIMULATION_YEAR,
)
from voice_ai.twilio_config.twiml import TwiMLBuilder

_DTMF_POLICY = "Keypresses are delivered on the WebSocket and discarded."


def normalize_mode(mode: str) -> str:
    """Return ``cr`` or ``tac``."""
    token = (mode or "").strip().lower()
    if token not in INTEGRATION_MODES:
        raise ValueError(f"unsupported mode: {mode!r}")
    return token


class TacVsCrManifestBuilder:
    """Build the CR and TAC manifests for one language."""

    def __init__(self, config: ConversationRelayConfig) -> None:
        self.config = config

    def build(self, mode: str) -> dict[str, Any]:
        """Return both modes. ``mode`` only changes ``selected_mode``."""
        selected = normalize_mode(mode)
        config = self.config
        shared = _shared(config)
        return {
            "schema": SCHEMA,
            "task": "VA-26",
            "offline": True,
            "network_calls": 0,
            "integration_mode_env": INTEGRATION_MODE_ENV,
            "selected_mode": selected,
            "decision": {
                "id": "Q2",
                "date": DECISION_DATE,
                "switch": "TWILIO_INTEGRATION_MODE=cr|tac",
                "recommendation": "cr",
                "source": DECISION_SOURCE,
            },
            "blocked_on_clement": [
                {
                    "id": "Q1",
                    "marker": "[BLOCKED_ON_CLEMENT Q1]",
                    "item": "Twilio sandbox or account, and a phone number",
                },
                {
                    "id": "Q2",
                    "marker": "[BLOCKED_ON_CLEMENT Q2]",
                    "item": "8 December 2026 Conversation Relay or Agent Connect switch",
                },
                {
                    "id": "Q3",
                    "marker": "[BLOCKED_ON_CLEMENT Q3]",
                    "item": "ElevenLabs v4 voice id",
                },
            ],
            "official_expedition": {
                "departure_date": DEPARTURE_DATE,
                "departure_spoken_en": DEPARTURE_SPOKEN_EN,
                "departure_spoken_fr": DEPARTURE_SPOKEN_FR,
                "route_nm": ROUTE_NM,
                "route_nm_display": ROUTE_NM_DISPLAY,
                "crew": CREW,
                "film_name": FILM_NAME,
                "film_year": SIMULATION_YEAR,
                "film_framing_en": FILM_FRAMING_EN,
                "film_framing_fr": FILM_FRAMING_FR,
            },
            "shared": shared,
            "modes": {
                "cr": _cr_mode(shared),
                "tac": _tac_mode(shared),
            },
            "twiml": TwiMLBuilder(config).build(),
        }


def _shared(config: ConversationRelayConfig) -> dict[str, Any]:
    host = urlsplit(config.action_url).hostname or ""
    netloc = urlsplit(config.action_url).netloc
    voice_request = f"https://{netloc}/twiml" if netloc else ""
    return {
        "media_path": "conversation-relay",
        "websocket_url": config.websocket_url,
        "action_url": config.action_url,
        "status_url": config.status_url,
        "voice_request_url": voice_request,
        "public_base_url": f"https://{host}" if host else "",
        "voice_id": config.voice_id,
        "voice_model": "elevenlabs-v4",
        "tts_provider": config.tts_provider,
        "transcription_provider": config.transcription_provider,
        "languages": ["en-US", "fr-FR"],
        "session_language": config.language,
        "secondary_language": config.secondary_language,
        "interruptible": config.interruptible,
        "welcome_greeting_interruptible": config.welcome_greeting_interruptible,
        "dtmf_detection": config.dtmf_detection,
        "dtmf_policy": _DTMF_POLICY,
        "application_reconnect": config.application_reconnect,
        "report_input_during_agent_speech": config.report_input_during_agent_speech,
        "ignore_backchannel": config.ignore_backchannel,
        "elevenlabs_text_normalization": config.elevenlabs_text_normalization,
        "welcome_greeting": config.welcome_greeting,
        "fallback_say": config.fallback_say,
        "collects_money": False,
        "pay_noun": False,
        "conversation_orchestrator": False,
        "conversation_memory": False,
        "bind_host": "0.0.0.0",
        "port_env": "PORT",
        "signature_header": "X-Twilio-Signature",
        "signature_algorithm": "HMAC-SHA1",
    }


def _cr_mode(shared: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "cr",
        "label": "raw Conversation Relay",
        "owner": "application",
        "sdk": None,
        "installed": False,
        "listen": "0.0.0.0:$PORT",
        "signature_check": "application",
        "segment_analytics": False,
        "memory_mode": None,
        "sms_channel": False,
        "conversation_memory_store": None,
        "collects_money": False,
        "routes": _routes(shared),
        "required_env": [
            "TWILIO_INTEGRATION_MODE",
            "PUBLIC_BASE_URL",
            "TWILIO_ACCOUNT_SID",
            "TWILIO_AUTH_TOKEN",
            "ELEVENLABS_VOICE_ID",
        ],
        "secret_values": {
            "TWILIO_ACCOUNT_SID": SECRET_PLACEHOLDER,
            "TWILIO_AUTH_TOKEN": SECRET_PLACEHOLDER,
            "ELEVENLABS_VOICE_ID": SECRET_PLACEHOLDER,
        },
    }


def _tac_mode(shared: dict[str, Any]) -> dict[str, Any]:
    host = urlsplit(str(shared["action_url"])).hostname or ""
    return {
        "id": "tac",
        "label": "Twilio Agent Connect",
        "owner": "TACFastAPIServer",
        "sdk": {
            "package": "twilio-agent-connect",
            "extra": "server",
            "pin": "2.6.0",
            "installed": False,
        },
        "installed": False,
        "listen": "0.0.0.0:$PORT",
        "signature_check": "TACFastAPIServer",
        "segment_analytics": False,
        "memory_mode": "never",
        "sms_channel": False,
        "conversation_memory_store": None,
        "collects_money": False,
        "server_env": {
            "TWILIO_SERVER_HOST": "0.0.0.0",
            "TWILIO_SERVER_PORT": "$PORT",
            "TWILIO_VOICE_PUBLIC_DOMAIN": host,
        },
        "routes": _routes(shared),
        "required_env": [
            "TWILIO_INTEGRATION_MODE",
            "PUBLIC_BASE_URL",
            "TWILIO_ACCOUNT_SID",
            "TWILIO_API_KEY",
            "TWILIO_API_SECRET",
            "TWILIO_AUTH_TOKEN",
            "TWILIO_VOICE_PUBLIC_DOMAIN",
            "TWILIO_SERVER_HOST",
            "TWILIO_SERVER_PORT",
            "ELEVENLABS_VOICE_ID",
        ],
        "secret_values": {
            "TWILIO_ACCOUNT_SID": SECRET_PLACEHOLDER,
            "TWILIO_API_KEY": SECRET_PLACEHOLDER,
            "TWILIO_API_SECRET": SECRET_PLACEHOLDER,
            "TWILIO_AUTH_TOKEN": SECRET_PLACEHOLDER,
            "ELEVENLABS_VOICE_ID": SECRET_PLACEHOLDER,
        },
        "port_note": "Set TWILIO_SERVER_PORT to Render PORT. The SDK default is 8000.",
    }


def _routes(shared: dict[str, Any]) -> dict[str, Any]:
    return {
        "voice": {"method": "POST", "url": shared["voice_request_url"]},
        "websocket": {"url": shared["websocket_url"]},
        "action": {"method": "POST", "url": shared["action_url"]},
        "status": {"method": "POST", "url": shared["status_url"]},
    }
