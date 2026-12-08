"""Tests for the PSTN welcome menu with DTMF and voice routing."""

from __future__ import annotations

import json

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, PUBLIC_BASE_URL
from voice_ai.app.signatures import compute_signature
from voice_ai.app.twiml import PSTN_WELCOME_MENU_NUMBER
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app
from voice_ai.orchestrator.relay import CaptainRelaySession

_CALLER = "+15550001111"
FORM_PSTN = {"CallSid": "CA-PSTN", "From": _CALLER, "To": PSTN_WELCOME_MENU_NUMBER}
SIGNATURE_PSTN = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", FORM_PSTN)


def _pstn_setup(**extra: object) -> str:
    payload: dict[str, object] = {
        "type": "setup",
        "callSid": "CA-PSTN",
        "from": _CALLER,
        "to": PSTN_WELCOME_MENU_NUMBER,
        "callType": "PSTN",
    }
    payload.update(extra)
    return json.dumps(payload)


def _ws_url_from_twiml(client, form=None, signature=None):
    """Extract WebSocket URL from TwiML response."""
    if form is None:
        form = FORM_PSTN
    if signature is None:
        signature = SIGNATURE_PSTN
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    root_url = response.text.split('url="', 1)[1].split('"', 1)[0]
    return root_url.removeprefix("wss://voice.example.com")


class _ListSocket:
    def __init__(self):
        self.sent: list[dict] = []

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)

    def receive_json(self):
        raise NotImplementedError("Use for outbound-only testing")


def _spoken(messages: list[dict]) -> str:
    return "".join(item.get("token", "") for item in messages if item.get("type") == "text")


@pytest.fixture
def client(orchestrator: CaptainOrchestrator, monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", "captainEnglish01")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_FR", "capitaineFrancais01")
    with TestClient(create_captain_app(orchestrator=orchestrator)) as test_client:
        yield test_client


# ─── TwiML tests ───


def test_pstn_twiml_without_mode_shows_menu_greeting(client):
    """PSTN call without mode gets the menu greeting."""
    response = client.post("/twiml", data=FORM_PSTN, headers={"X-Twilio-Signature": SIGNATURE_PSTN})
    assert response.status_code == 200
    relay = response.text.split('welcomeGreeting="', 1)[1].split('"', 1)[0]
    # Should contain menu options (case-insensitive)
    relay_lower = relay.lower()
    assert "press 1" in relay_lower and "speak" in relay_lower
    assert "press 2" in relay_lower or "appuyez sur 2" in relay_lower


def test_pstn_twiml_with_mode_chat_shows_direct_greeting(client):
    """PSTN call with mode=chat gets the direct greeting."""
    form = {**FORM_PSTN, "mode": "chat"}
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    relay = response.text.split('welcomeGreeting="', 1)[1].split('"', 1)[0]
    # Should be the direct greeting, not the menu
    assert relay == "Captain speaking"


def test_pstn_twiml_with_mode_story_shows_direct_greeting(client):
    """PSTN call with mode=story gets the direct greeting."""
    form = {**FORM_PSTN, "mode": "story"}
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    relay = response.text.split('welcomeGreeting="', 1)[1].split('"', 1)[0]
    assert relay == "Captain speaking"


def test_webrtc_twiml_with_mode_chat_shows_direct_greeting(client):
    """WebRTC /call with mode=chat gets the direct greeting (client: identity)."""
    form = {"CallSid": "CA-WEB", "From": "client:web_abc", "mode": "chat"}
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    relay = response.text.split('welcomeGreeting="', 1)[1].split('"', 1)[0]
    assert relay == "Captain speaking"


def test_webrtc_twiml_with_mode_story_shows_direct_greeting(client):
    """WebRTC /call with mode=story gets the direct greeting."""
    form = {"CallSid": "CA-WEB", "From": "client:web_abc", "mode": "story"}
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    relay = response.text.split('welcomeGreeting="', 1)[1].split('"', 1)[0]
    assert relay == "Captain speaking"


# ─── Relay session tests ───


@pytest.mark.asyncio
async def test_pstn_setup_without_mode_waits_for_dtmf_or_voice(orchestrator: CaptainOrchestrator):
    """PSTN setup without mode does not auto-start narration."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            _pstn_setup(),
        )
        # No narration should start - only the welcome greeting from TwiML
        # The session should not have started a narration task
        assert session._stream_task is None or session._stream_task.done()
        assert session.preferences is not None
        assert "mode" not in session.preferences
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_pstn_dtmf_1_selects_chat_mode(orchestrator: CaptainOrchestrator):
    """DTMF 1 selects chat mode and sends availability prompt."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            _pstn_setup(),
        )
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "1"}))
        # Should have sent an availability prompt
        assert session.preferences.get("mode") == "chat"
        spoken = _spoken(socket.sent)
        assert "listening" in spoken.lower() or "écoute" in spoken.lower()
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_pstn_dtmf_2_selects_story_mode(orchestrator: CaptainOrchestrator):
    """DTMF 2 selects story mode and starts narration."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            _pstn_setup(),
        )
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "2"}))
        # Should have started narration
        assert session.preferences.get("mode") == "story"
        assert session._stream_task is not None
        assert not session._stream_task.done()
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_pstn_voice_question_goes_to_chat_mode(orchestrator: CaptainOrchestrator):
    """Direct voice question goes to chat mode."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            _pstn_setup(),
        )
        await session.on_message(
            socket,
            json.dumps(
                {"type": "prompt", "voicePrompt": "Where is the boat?", "lang": "en-US", "last": True}
            ),
        )
        # Wait for the turn to complete
        if session._stream_task:
            await session._stream_task
        # Should process as chat (tool call for boat position)
        # Mode should not be story
        assert session.preferences.get("mode") != "story"
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_pstn_voice_story_request_goes_to_story_mode(orchestrator: CaptainOrchestrator):
    """Voice request for story goes to story mode."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            _pstn_setup(),
        )
        # Use a recognized narration phrase
        await session.on_message(
            socket,
            json.dumps(
                {"type": "prompt", "voicePrompt": "Tell me about the voyage", "lang": "en-US", "last": True}
            ),
        )
        # Wait for the turn to complete
        if session._stream_task:
            await session._stream_task
        # Should detect story request and set mode to story
        assert session.preferences.get("mode") == "story"
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_pstn_voice_recit_request_goes_to_story_mode(orchestrator: CaptainOrchestrator):
    """French voice request for voyage goes to story mode."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            _pstn_setup(),
        )
        # Use a recognized French narration phrase
        await session.on_message(
            socket,
            json.dumps(
                {"type": "prompt", "voicePrompt": "Raconte-moi le voyage", "lang": "fr-FR", "last": True}
            ),
        )
        # Wait for the turn to complete
        if session._stream_task:
            await session._stream_task
        assert session.preferences.get("mode") == "story"
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_webrtc_setup_with_mode_chat_starts_directly(orchestrator: CaptainOrchestrator):
    """WebRTC setup with mode=chat does not show menu, starts chat directly."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            json.dumps(
                {
                    "type": "setup",
                    "callSid": "CA-WEB",
                    "from": "client:web_abc",
                    "customParameters": {"mode": "chat"},
                }
            ),
        )
        # Should not auto-start narration
        assert session.preferences.get("mode") == "chat"
        assert session._stream_task is None or session._stream_task.done()
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_webrtc_setup_with_mode_story_starts_narration_directly(orchestrator: CaptainOrchestrator):
    """WebRTC setup with mode=story starts narration directly without menu."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            json.dumps(
                {
                    "type": "setup",
                    "callSid": "CA-WEB",
                    "from": "client:web_abc",
                    "customParameters": {"mode": "story"},
                }
            ),
        )
        # Should auto-start narration
        assert session.preferences.get("mode") == "story"
        assert session._stream_task is not None
        assert not session._stream_task.done()
    finally:
        await session.aclose()


def test_other_pstn_number_without_mode_keeps_the_direct_greeting(client):
    """A mode-less call to any other number does not hear the menu."""
    form = {"CallSid": "CA-OTHER", "From": _CALLER, "To": "+15550002222"}
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    relay = response.text.split('welcomeGreeting="', 1)[1].split('"', 1)[0]
    assert relay == "Captain speaking"
    assert "press 1" not in relay.lower()


@pytest.mark.asyncio
async def test_other_pstn_number_without_mode_starts_narration(orchestrator: CaptainOrchestrator):
    """Direct start stays in place when the called number is not the menu number."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            json.dumps(
                {
                    "type": "setup",
                    "callSid": "CA-OTHER",
                    "from": _CALLER,
                    "to": "+15550002222",
                    "callType": "PSTN",
                }
            ),
        )
        assert session._welcome_menu is False
        assert session._stream_task is not None
        assert not session._stream_task.done()
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_client_setup_without_mode_still_starts_narration(orchestrator: CaptainOrchestrator):
    """A browser identity without mode is not the PSTN menu."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            json.dumps(
                {
                    "type": "setup",
                    "callSid": "CA-WEB",
                    "from": "client:web_abc",
                    "to": PSTN_WELCOME_MENU_NUMBER,
                }
            ),
        )
        assert session._welcome_menu is False
        assert session._stream_task is not None
        assert not session._stream_task.done()
    finally:
        await session.aclose()

