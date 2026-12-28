"""Snapshot of the Conversation Relay TwiML document."""

from __future__ import annotations

from xml.etree import ElementTree

from starlette.testclient import TestClient

from voice_ai.app.signatures import compute_signature

FORM = {"CallSid": "CA123", "From": "+15550001111", "To": "+15550002222"}
SIGNATURE = compute_signature("test-auth-token", "https://voice.example.com/twiml", FORM)


def _twiml(client: TestClient) -> str:
    response = client.post("/twiml", data=FORM, headers={"X-Twilio-Signature": SIGNATURE})
    assert response.status_code == 200
    return response.text


def test_conversation_relay_twiml_snapshot(client: TestClient):
    body = _twiml(client)
    root = ElementTree.fromstring(body)
    relay = root.find("./Connect/ConversationRelay")
    assert relay is not None
    token = relay.attrib["url"].split("token=", 1)[1]
    assert token
    expected = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response><Connect>"
        "<ConversationRelay "
        f'url="wss://voice.example.com/ws?token={token}" '
        'welcomeGreeting="Captain speaking. I am an AI, and this call is transcribed. '
        'Welcome aboard Berry-Mappemonde." '
        'language="en-US" '
        'ttsProvider="ElevenLabs" '
        'transcriptionProvider="Deepgram" '
        'applicationReconnect="true">'
        '<Language code="fr-FR" ttsProvider="ElevenLabs" transcriptionProvider="Deepgram" />'
        "</ConversationRelay></Connect></Response>"
    )
    assert body == expected
    assert 'welcomeGreeting="Captain speaking. I am an AI' in body
    assert "en-US" in body
    assert 'code="fr-FR"' in body
    assert body.startswith("<?xml")
    assert relay.attrib["url"].startswith("wss://voice.example.com/ws?token=")


def test_elevenlabs_voice_id_is_copied_onto_both_languages(client: TestClient, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "test-voice")
    body = _twiml(client)
    root = ElementTree.fromstring(body)
    relay = root.find("./Connect/ConversationRelay")
    language = root.find("./Connect/ConversationRelay/Language")
    assert relay is not None and language is not None
    assert relay.attrib["voice"] == "test-voice"
    assert language.attrib["voice"] == "test-voice"
    assert language.attrib["code"] == "fr-FR"
