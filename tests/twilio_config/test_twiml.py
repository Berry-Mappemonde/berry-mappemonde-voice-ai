"""Conversation Relay TwiML for the English and French defaults."""

from __future__ import annotations

from dataclasses import replace
from xml.etree import ElementTree

from voice_ai.twilio_config.config import FALLBACK_EN, WELCOME_EN, ConversationRelayConfig
from voice_ai.twilio_config.twiml import TwiMLBuilder


def _root(language: str) -> ElementTree.Element:
    xml = TwiMLBuilder(ConversationRelayConfig.for_language(language)).build()
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    return ElementTree.fromstring(xml)


def test_english_and_french_documents_share_one_shape() -> None:
    for language, primary, secondary in (("en", "en-US", "fr-FR"), ("fr", "fr-FR", "en-US")):
        root = _root(language)
        assert root.tag == "Response"
        assert [child.tag for child in root] == ["Connect", "Say"]
        connect = root.find("Connect")
        say = root.find("Say")
        relay = root.find("./Connect/ConversationRelay")
        nested = root.find("./Connect/ConversationRelay/Language")
        assert connect is not None and say is not None and relay is not None and nested is not None
        assert connect.attrib["method"] == "POST"
        assert connect.attrib["action"] == "https://voice-ai.example.invalid/twiml/action"
        assert relay.attrib["url"] == "wss://voice-ai.example.invalid/ws"
        assert relay.attrib["language"] == primary
        assert relay.attrib["voice"] == "ELEVENLABS_VOICE_ID_PLACEHOLDER-v4"
        assert relay.attrib["ttsProvider"] == "ElevenLabs"
        assert relay.attrib["transcriptionProvider"] == "Deepgram"
        assert relay.attrib["interruptible"] == "any"
        assert relay.attrib["welcomeGreetingInterruptible"] == "none"
        assert relay.attrib["dtmfDetection"] == "true"
        assert relay.attrib["applicationReconnect"] == "true"
        assert nested.attrib["code"] == secondary
        assert nested.attrib["voice"] == relay.attrib["voice"]
        assert say.attrib["language"] == primary
        assert say.text
        assert root.find(".//Pay") is None
        status = root.find("./Connect/ConversationRelay/Parameter")
        assert status is not None
        assert status.attrib == {
            "name": "statusCallbackUrl",
            "value": "https://voice-ai.example.invalid/twilio/status",
        }


def test_spoken_defaults_state_the_official_expedition_and_the_simulation() -> None:
    english = _root("en")
    french = _root("fr")
    en_relay = english.find("./Connect/ConversationRelay")
    fr_relay = french.find("./Connect/ConversationRelay")
    en_say = english.find("./Say")
    fr_say = french.find("./Say")
    assert en_relay is not None and fr_relay is not None
    assert en_say is not None and fr_say is not None
    for text in (en_relay.attrib["welcomeGreeting"], en_say.text or ""):
        assert "This is an AI voice" in text
        assert "Departure is envisaged from 15 May 2027, once the boat is financed." in text
        assert "38747 nautical miles" in text
        assert "crew of 6" in text
        assert "2026" in text
        assert "virtual simulation" in text
        assert "not the live voyage" in text
        assert "NAVIGUIDE" in text
    for text in (fr_relay.attrib["welcomeGreeting"], fr_say.text or ""):
        assert "voix artificielle" in text
        assert "Le départ est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé." in text
        assert "38747 milles nautiques" in text
        assert "équipage de 6" in text
        assert "2026" in text
        assert "simulation virtuelle" in text
        assert "NAVIGUIDE" in text


def test_attribute_and_text_characters_are_escaped() -> None:
    base = ConversationRelayConfig.for_language("en")
    config = replace(
        base,
        welcome_greeting=f'Tom & Jerry <crew> "ahoy". {WELCOME_EN}',
        fallback_say=f"A & B <C>. {FALLBACK_EN}",
        status_url="https://voice-ai.example.invalid/twilio/status?a=1&b=2",
    )
    xml = TwiMLBuilder(config).build()
    assert "&amp;" in xml
    assert "&lt;" in xml
    assert "&quot;" in xml
    assert "<crew>" not in xml
    assert "<C>" not in xml
    root = ElementTree.fromstring(xml)
    relay = root.find("./Connect/ConversationRelay")
    say = root.find("./Say")
    status = root.find("./Connect/ConversationRelay/Parameter")
    assert relay is not None and say is not None and status is not None
    assert relay.attrib["welcomeGreeting"].startswith('Tom & Jerry <crew> "ahoy".')
    assert say.text is not None and say.text.startswith("A & B <C>.")
    assert status.attrib["value"] == "https://voice-ai.example.invalid/twilio/status?a=1&b=2"


def test_config_is_immutable() -> None:
    config = ConversationRelayConfig.for_language("fr")
    try:
        config.voice_id = "other-v4"  # type: ignore[misc]
    except AttributeError:
        return
    raise AssertionError("frozen config accepted an assignment")
