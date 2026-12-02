"""Build Conversation Relay TwiML for the Captain.

ElevenLabs speaks, Deepgram transcribes. The session starts in ``en-US`` and
offers ``fr-FR``. The WebSocket URL carries a per-call token issued by ``/twiml``.
"""

from __future__ import annotations

import os
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

from starlette.requests import Request

WELCOME_GREETING = "Captain speaking"
TTS_PROVIDER = "ElevenLabs"
STT_PROVIDER = "Deepgram"
PRIMARY_LANGUAGE = "en-US"
SECONDARY_LANGUAGE = "fr-FR"
_XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>'


def conversation_relay_websocket_url(request: Request, token: str) -> str:
    """Return ``ws(s)://<public host>/ws?token=...`` for this call."""
    safe_token = quote(token, safe="")
    configured = os.environ.get("PUBLIC_BASE_URL", "").strip()
    if configured:
        base = configured.rstrip("/")
        if "://" not in base:
            base = f"https://{base}"
        parsed = urlsplit(base)
        scheme = "wss" if parsed.scheme == "https" else "ws"
        prefix = parsed.path.rstrip("/")
        return f"{scheme}://{parsed.netloc}{prefix}/ws?token={safe_token}"
    scheme = "wss" if request.url.scheme == "https" else "ws"
    return f"{scheme}://{request.url.netloc}/ws?token={safe_token}"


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
