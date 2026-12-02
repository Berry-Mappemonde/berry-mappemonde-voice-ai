"""Build Conversation Relay TwiML without a Twilio SDK or a network call."""

from __future__ import annotations

from xml.etree import ElementTree

from voice_ai.twilio_config.config import ConversationRelayConfig
from voice_ai.twilio_config.constants import STATUS_PARAMETER

_XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>'


def _bool_attr(value: bool) -> str:
    return "true" if value else "false"


class TwiMLBuilder:
    """Render ``<Response><Connect><ConversationRelay/></Connect><Say/></Response>``."""

    def __init__(self, config: ConversationRelayConfig) -> None:
        self.config = config

    def build(self) -> str:
        """Return a UTF-8 XML document. Attribute text is escaped by ElementTree."""
        config = self.config
        response = ElementTree.Element("Response")
        connect = ElementTree.SubElement(
            response,
            "Connect",
            {"action": config.action_url, "method": "POST"},
        )
        relay = ElementTree.SubElement(
            connect,
            "ConversationRelay",
            {
                "url": config.websocket_url,
                "welcomeGreeting": config.welcome_greeting,
                "welcomeGreetingInterruptible": config.welcome_greeting_interruptible,
                "language": config.language,
                "ttsProvider": config.tts_provider,
                "voice": config.voice_id,
                "transcriptionProvider": config.transcription_provider,
                "interruptible": config.interruptible,
                "dtmfDetection": _bool_attr(config.dtmf_detection),
                "applicationReconnect": _bool_attr(config.application_reconnect),
                "reportInputDuringAgentSpeech": config.report_input_during_agent_speech,
                "ignoreBackchannel": _bool_attr(config.ignore_backchannel),
                "elevenlabsTextNormalization": config.elevenlabs_text_normalization,
                "hints": config.hints,
            },
        )
        ElementTree.SubElement(
            relay,
            "Language",
            {
                "code": config.secondary_language,
                "ttsProvider": config.tts_provider,
                "voice": config.voice_id,
                "transcriptionProvider": config.transcription_provider,
            },
        )
        ElementTree.SubElement(
            relay,
            "Parameter",
            {"name": STATUS_PARAMETER, "value": config.status_url},
        )
        say = ElementTree.SubElement(response, "Say", {"language": config.language})
        say.text = config.fallback_say
        body = ElementTree.tostring(response, encoding="unicode", short_empty_elements=True)
        return _XML_DECLARATION + body + "\n"
