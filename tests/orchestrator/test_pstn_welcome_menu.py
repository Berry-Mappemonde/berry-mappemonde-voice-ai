"""Tests for the PSTN welcome menu with DTMF and voice routing."""

from __future__ import annotations

import asyncio
import json

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, PUBLIC_BASE_URL
from voice_ai.app.signatures import compute_signature
from voice_ai.app.twiml import (
    LANGUAGE_MENU_OPTIONS,
    MENU_OPTIONS_EN,
    MENU_OPTIONS_FR,
    WELCOME_GREETING,
    WELCOME_LANGUAGE_MENU,
    WELCOME_MENU_EN,
    WELCOME_MENU_FR,
    captain_twiml_problems,
    use_pstn_welcome_menu,
)
from voice_ai.cost_guard.usage import CallUsage
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app
from voice_ai.orchestrator.holding import CONTINUATION, INTRODUCTIONS
from voice_ai.orchestrator.relay import CaptainRelaySession, CrewTransfer, RelayReconnect
from voice_ai.orchestrator.routing import (
    menu_names_story,
    menu_selects_story,
    opens_in_english,
    opens_in_french,
)

_CALLER = "+15550001111"
_MENU_NUMBER = "+15550003333"
FORM_PSTN = {"CallSid": "CA-PSTN", "From": _CALLER, "To": _MENU_NUMBER}
SIGNATURE_PSTN = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", FORM_PSTN)


@pytest.fixture(autouse=True)
def menu_number(monkeypatch):
    monkeypatch.setenv("PSTN_WELCOME_MENU_NUMBER", _MENU_NUMBER)


def _pstn_setup(**extra: object) -> str:
    payload: dict[str, object] = {
        "type": "setup",
        "callSid": "CA-PSTN",
        "from": _CALLER,
        "to": _MENU_NUMBER,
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
    assert relay == WELCOME_LANGUAGE_MENU
    relay_lower = relay.lower()
    assert relay_lower.index("press 1") < relay_lower.index("appuyez sur le 2")
    assert "press 2" not in relay_lower
    assert "tapez 3" not in relay_lower


def test_pstn_twiml_with_mode_chat_shows_direct_greeting(client):
    """PSTN call with mode=chat gets the direct greeting."""
    form = {**FORM_PSTN, "mode": "chat"}
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    relay = response.text.split('welcomeGreeting="', 1)[1].split('"', 1)[0]
    # Should be the direct greeting, not the menu
    assert relay == WELCOME_GREETING


def test_pstn_twiml_with_mode_story_shows_direct_greeting(client):
    """PSTN call with mode=story gets the direct greeting."""
    form = {**FORM_PSTN, "mode": "story"}
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    relay = response.text.split('welcomeGreeting="', 1)[1].split('"', 1)[0]
    assert relay == WELCOME_GREETING


def test_webrtc_twiml_with_mode_chat_shows_direct_greeting(client):
    """WebRTC /call with mode=chat gets the direct greeting (client: identity)."""
    form = {"CallSid": "CA-WEB", "From": "client:web_abc", "mode": "chat"}
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    relay = response.text.split('welcomeGreeting="', 1)[1].split('"', 1)[0]
    assert relay == WELCOME_GREETING


def test_webrtc_twiml_with_mode_story_shows_direct_greeting(client):
    """WebRTC /call with mode=story gets the direct greeting."""
    form = {"CallSid": "CA-WEB", "From": "client:web_abc", "mode": "story"}
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    relay = response.text.split('welcomeGreeting="', 1)[1].split('"', 1)[0]
    assert relay == WELCOME_GREETING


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
    """Step 1 key 1 picks English, then step 2 key 1 selects chat."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            _pstn_setup(),
        )
        assert session.chosen_language is None and session._menu_step == 1
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "1"}))
        assert session.language == session.chosen_language == "en-US"
        assert session._welcome_menu and session._menu_step == 2
        assert session.preferences.get("menu_step") == "2"
        assert "mode" not in session.preferences
        assert _spoken(socket.sent).endswith(f"Welcome aboard. {MENU_OPTIONS_EN}")
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "1"}))
        assert session._welcome_menu is False
        assert session.preferences.get("mode") == "chat"
        assert "menu_step" not in session.preferences
        spoken = _spoken(socket.sent)
        assert spoken.endswith("I'm listening. What would you like to know?")
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_pstn_dtmf_2_selects_story_mode(orchestrator: CaptainOrchestrator):
    """Step 1 key 2 picks French, then step 2 key 2 starts the French story."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket,
            _pstn_setup(),
        )
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "2"}))
        assert session.language == session.chosen_language == "fr-FR"
        assert session._welcome_menu and session._menu_step == 2
        assert _spoken(socket.sent).endswith(f"Bienvenue à bord. {MENU_OPTIONS_FR}")
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "2"}))
        assert session._welcome_menu is False
        assert session.preferences.get("mode") == "story"
        assert orchestrator.narration.language == "fr"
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
        # A disconnect can happen before the answer finishes streaming.
        assert session.preferences is not None
        assert session.preferences.get("mode") == "chat"
        assert session._stream_task is not None
        await session._stream_task
        assert session.preferences.get("mode") == "chat"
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
    assert relay == WELCOME_GREETING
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
                    "to": _MENU_NUMBER,
                }
            ),
        )
        assert session._welcome_menu is False
        assert session._stream_task is not None
        assert not session._stream_task.done()
    finally:
        await session.aclose()


@pytest.mark.parametrize(
    ("setting", "called", "opens"),
    [
        (_MENU_NUMBER, _MENU_NUMBER, True),
        (f" {_MENU_NUMBER}\n", _MENU_NUMBER, True),
        (_MENU_NUMBER, "+15550002222", False),
        ("", _MENU_NUMBER, False),
        ("", "", False),
        ("15550003333", "15550003333", False),
    ],
)
def test_menu_opens_only_for_the_configured_number(monkeypatch, setting, called, opens):
    monkeypatch.setenv("PSTN_WELCOME_MENU_NUMBER", setting)
    assert use_pstn_welcome_menu(called=called, caller=_CALLER, mode=None) is opens


@pytest.mark.asyncio
async def test_without_a_menu_number_the_call_starts_directly(
    orchestrator: CaptainOrchestrator, client, monkeypatch
):
    monkeypatch.delenv("PSTN_WELCOME_MENU_NUMBER")
    response = client.post("/twiml", data=FORM_PSTN, headers={"X-Twilio-Signature": SIGNATURE_PSTN})
    assert f'welcomeGreeting="{WELCOME_GREETING}"' in response.text
    session = CaptainRelaySession(orchestrator)
    try:
        await session.on_message(_ListSocket(), _pstn_setup())
        assert session._welcome_menu is False
        assert session._stream_task is not None
    finally:
        await session.aclose()


@pytest.mark.parametrize(
    ("setting", "reported"), [("", False), (_MENU_NUMBER, False), ("506 555 0133", True)]
)
def test_startup_names_an_invalid_menu_number_without_its_value(monkeypatch, setting, reported):
    monkeypatch.setenv("PSTN_WELCOME_MENU_NUMBER", setting)
    problems = "; ".join(captain_twiml_problems())
    assert ("PSTN_WELCOME_MENU_NUMBER" in problems) is reported
    assert "506 555 0133" not in problems


def test_language_menu_copy_is_exact_and_bilingual():
    """Step 1 asks the language, English first, and offers no key 3."""
    assert LANGUAGE_MENU_OPTIONS == (
        "Do you want to talk in English? Press 1. "
        "Vous voulez parler en français ? Appuyez sur le 2."
    )
    assert WELCOME_LANGUAGE_MENU == f"{WELCOME_GREETING} {LANGUAGE_MENU_OPTIONS}"
    for line in (LANGUAGE_MENU_OPTIONS, WELCOME_MENU_EN, WELCOME_MENU_FR):
        assert "3" not in line


def test_welcome_menu_copy_names_the_bare_story_words():
    """The step-2 greetings tell the caller the words that select the story."""
    assert "say story" in WELCOME_MENU_EN
    assert "dites récit" in WELCOME_MENU_FR


@pytest.mark.parametrize(
    "phrase",
    [
        "story",
        "Story.",
        "STORY",
        "the story",
        "The story.",
        "THE STORY!",
        "récit",
        "Récit.",
        "RÉCIT",
        "le récit",
        "Le récit.",
        "LE RÉCIT!",
        "recit",
        "le recit",
    ],
)
def test_menu_selects_story_accepts_bare_menu_words(phrase: str):
    assert menu_selects_story(phrase) is True


@pytest.mark.parametrize(
    "phrase",
    [
        "Where is the boat?",
        "Tell me about the voyage",
        "What's the story with the boat?",
        "Tell me the story of the boat",
        "I don't want the story",
        "How long is the story?",
        "Je ne veux pas le récit",
        "Je voudrais le récit du bateau",
        "a story",
        "stories",
        "please",
        "Okay",
        "",
    ],
)
def test_menu_selects_story_rejects_longer_sentences(phrase: str):
    assert menu_selects_story(phrase) is False


@pytest.mark.parametrize(
    "phrase",
    [
        "Story, please.",
        "The story please",
        "Tell me the story.",
        "Yes, the story.",
        "Le récit, s'il vous plaît.",
        "Récit s'il vous plaît",
        "le récit s'il te plaît",
        "Raconte-moi le récit.",
        "Raconte le récit",
        "Oui, le récit, merci.",
        "Yes please, the story.",
        "Oui, merci, le récit.",
    ],
)
def test_menu_selects_story_accepts_polite_menu_words(phrase: str):
    assert menu_selects_story(phrase) is True


@pytest.mark.parametrize(
    "phrase",
    [
        "I'd like the story, please.",
        "I would like to hear the story",
        "Can I have the story?",
        "Could you play the story, please?",
        "Yes, let's go with the story.",
        "The expedition story.",
        "Je voudrais le récit",
        "Je veux écouter le récit, s'il vous plaît.",
        "J'aimerais entendre le récit",
        "Donnez-moi le récit",
        "Le récit de l'expédition",
    ],
)
def test_menu_selects_story_accepts_plain_requests(phrase: str):
    assert menu_selects_story(phrase) is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "phrase",
    ["story", "Story.", "the story", "The story!", "récit", "Récit.", "le récit", "Le récit."],
)
async def test_open_menu_bare_story_word_starts_narration(
    orchestrator: CaptainOrchestrator, phrase: str
):
    """Words from the menu greetings start the film the same way digit 2 does."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    lang = "fr-FR" if "récit" in phrase.casefold() else "en-US"
    try:
        await session.on_message(socket, _pstn_setup())
        await session.on_message(
            socket,
            json.dumps(
                {"type": "prompt", "voicePrompt": phrase, "lang": lang, "last": True}
            ),
        )
        assert session._welcome_menu is False
        assert session.preferences is not None
        assert session.preferences.get("mode") == "story"
        assert session._stream_task is not None
        assert not session._stream_task.done()
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_spoken_question_closes_the_menu(orchestrator: CaptainOrchestrator):
    """After a question, digit 2 does not start the film and digit 1 stays quiet."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await session.on_message(
            socket,
            json.dumps(
                {
                    "type": "prompt",
                    "voicePrompt": "Where is the boat?",
                    "lang": "en-US",
                    "last": True,
                }
            ),
        )
        if session._stream_task:
            await session._stream_task
        assert session._welcome_menu is False
        assert session.preferences is not None
        assert session.preferences.get("mode") != "story"
        sent_before = len(socket.sent)
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "2"}))
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "1"}))
        assert session.preferences.get("mode") != "story"
        assert session._stream_task is None or session._stream_task.done()
        spoken = _spoken(socket.sent[sent_before:])
        assert "listening" not in spoken.lower()
        assert "écoute" not in spoken.lower()
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_dtmf_ignored_while_a_turn_is_in_flight(orchestrator: CaptainOrchestrator):
    """Digit 1 does not talk over an answer that is still streaming."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()

    async def _hang() -> None:
        await asyncio.Event().wait()

    try:
        await session.on_message(socket, _pstn_setup())
        session._stream_task = asyncio.create_task(_hang())
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "1"}))
        assert session._welcome_menu is True
        assert session.preferences is not None
        assert "mode" not in session.preferences
        assert _spoken(socket.sent) == ""
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phrase", "lang"),
    [
        ("Story, please.", "en-US"),
        ("Le récit, s'il vous plaît.", "fr-FR"),
        ("I'd like the story, please", "en-US"),
        ("Je voudrais le récit", "fr-FR"),
    ],
)
async def test_open_menu_polite_story_starts_narration(
    orchestrator: CaptainOrchestrator, phrase: str, lang: str
):
    """A polite menu word starts the film instead of closing the menu."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await session.on_message(
            socket,
            json.dumps({"type": "prompt", "voicePrompt": phrase, "lang": lang, "last": True}),
        )
        assert session.preferences is not None
        assert session.preferences.get("mode") == "story"
        assert session._welcome_menu is False
        assert session._stream_task is not None
        assert not session._stream_task.done()
    finally:
        await session.aclose()


async def _say(session: CaptainRelaySession, socket: _ListSocket, text: str, lang: str) -> None:
    await session.on_message(
        socket,
        json.dumps({"type": "prompt", "voicePrompt": text, "lang": lang, "last": True}),
    )
    if session._stream_task:
        await session._stream_task


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phrase", "lang", "menu_open", "has_turn"),
    [
        ("Where is the boat?", "en-US", False, True),
        ("En français, où est le bateau en ce moment ?", "fr-FR", False, True),
        ("En français", "fr-FR", True, False),
        ("How long is the story?", "en-US", True, True),
    ],
)
async def test_spoken_menu_choice_survives_reconnect(
    orchestrator: CaptainOrchestrator, phrase: str, lang: str, menu_open: bool, has_turn: bool
):
    """A new socket for the same call accepts 2 only if the menu was still open."""
    first = CaptainRelaySession(orchestrator.fork_call())
    socket = _ListSocket()
    try:
        await first.on_message(socket, _pstn_setup())
        await _say(first, socket, phrase, lang)
        assert first._welcome_menu is menu_open
        assert first.preferences is not None
    finally:
        await first.aclose()

    now = asyncio.get_running_loop().time()
    reconnect = RelayReconnect(
        first.call_id,
        first.preferences,
        deadline_at=now + 60,
        expires_at=now + 30,
        chosen_language=first.chosen_language,
    )
    resumed = CaptainRelaySession(orchestrator.fork_call(), reconnect=reconnect)
    socket = _ListSocket()
    try:
        await resumed.on_message(socket, _pstn_setup(connectionType="reconnect"))
        if has_turn:
            assert resumed.history[0]["content"] == phrase
        else:
            assert resumed.history == []
        assert resumed.language == lang
        assert resumed.preferences is not None
        assert resumed._welcome_menu is menu_open
        assert resumed._stream_task is None
        await resumed.on_message(socket, json.dumps({"type": "dtmf", "digit": "2"}))
        if menu_open:
            assert resumed.preferences["mode"] == "story"
            assert resumed._stream_task is not None
        else:
            assert resumed.preferences["mode"] == "chat"
            assert resumed._stream_task is None
            assert _spoken(socket.sent) == ""
    finally:
        await resumed.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("phrase", ["En français", "Parlez français"])
async def test_language_switch_keeps_the_menu_open(
    orchestrator: CaptainOrchestrator, phrase: str
):
    """Switching language is not a menu choice: 2 still starts the film after it."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, phrase, "fr-FR")
        assert session.orchestrator.language == "fr"
        assert session._welcome_menu is True
        # The options are repeated in the new language.
        assert "dites récit ou appuyez sur 2" in _spoken(socket.sent)
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "2"}))
        assert session.preferences is not None
        assert session.preferences.get("mode") == "story"
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_language_switch_with_a_question_still_closes_the_menu(
    orchestrator: CaptainOrchestrator,
):
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, "En français, où est le bateau en ce moment ?", "fr-FR")
        assert session._welcome_menu is False
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "2"}))
        assert session.preferences is not None
        assert session.preferences.get("mode") != "story"
    finally:
        await session.aclose()



@pytest.mark.parametrize(
    ("phrase", "named"),
    [
        ("What's the story with the boat?", True),
        ("I don't want the story", True),
        ("Le RÉCIT dure combien de temps ?", True),
        ("What is the history of the boat?", False),
        ("Where is the boat?", False),
    ],
)
def test_menu_names_story_matches_the_whole_word_only(phrase: str, named: bool):
    assert menu_names_story(phrase) is named


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phrase", "lang", "options"),
    [
        ("Tell me the story of the boat", "en-US", MENU_OPTIONS_EN),
        ("Le récit dure combien de temps ?", "fr-FR", MENU_OPTIONS_FR),
    ],
)
async def test_naming_the_story_keeps_the_menu_open(
    orchestrator: CaptainOrchestrator, phrase: str, lang: str, options: str
):
    """The caller gets an answer, hears the options again, and 2 still works."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, phrase, lang)
        assert session._welcome_menu is True
        intro, answer, repeated = [item["token"] for item in socket.sent if item.get("token")]
        assert "Berry-Mappemonde" in intro
        assert answer.strip()
        assert repeated.strip() == options
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "2"}))
        assert session.preferences is not None
        assert session.preferences.get("mode") == "story"
        assert session._stream_task is not None
        assert not session._stream_task.done()
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_options_after_a_money_refusal_can_be_interrupted(orchestrator: CaptainOrchestrator):
    """Only the refusal must be heard to the end, not the menu options after it."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, "Do I have to pay for the story?", "en-US")
        assert session._welcome_menu is True
        refusal, repeated = [item for item in socket.sent if item.get("token")]
        assert refusal["interruptible"] is False
        assert repeated["token"].strip() == MENU_OPTIONS_EN
        assert "interruptible" not in repeated
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_crew_transfer_does_not_repeat_the_options(
    orchestrator: CaptainOrchestrator, quick_reprompt, monkeypatch
):
    """The call is leaving for the crew, so nothing may follow the announcement."""
    monkeypatch.setattr("voice_ai.orchestrator.relay._CREW_ANNOUNCEMENT_SECONDS", 0.0)
    transfers: dict[str, CrewTransfer] = {}
    session = CaptainRelaySession(
        orchestrator,
        crew_transfers=transfers,
        call_usage=CallUsage(daily_minutes=1, max_concurrent_calls=1),
    )
    session.deadline_at = asyncio.get_running_loop().time() + 60
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, "I want to talk to the crew about the story", "en-US")
        assert session.transfer_sent is True
        assert session._welcome_menu is False
        assert session._input_timer is None
        assert MENU_OPTIONS_EN not in _spoken(socket.sent)
        await asyncio.sleep(0.05)
        assert _REPEAT_EN not in _spoken(socket.sent)
    finally:
        for transfer in transfers.values():
            transfer.expiry_timer.cancel()
        await session.aclose()


def test_phone_greeting_listens_in_both_languages(client):
    from xml.etree import ElementTree

    response = client.post("/twiml", data=FORM_PSTN, headers={"X-Twilio-Signature": SIGNATURE_PSTN})
    relay = ElementTree.fromstring(response.content).find("./Connect/ConversationRelay")
    assert relay.get("welcomeGreeting") == (
        "Captain speaking. I am an AI, and this call is transcribed. "
        "Welcome aboard Berry-Mappemonde. "
        "Do you want to talk in English? Press 1. "
        "Vous voulez parler en français ? Appuyez sur le 2."
    )
    assert relay.get("transcriptionLanguage") == "multi"
    assert relay.get("reportInputDuringAgentSpeech") == "any"
    assert relay.find("Language[@code='fr-FR']").get("voice").startswith("capitaineFrancais01-")
    assert WELCOME_MENU_EN == (
        "Captain speaking. I am an AI, and this call is transcribed. "
        "Welcome aboard Berry-Mappemonde. "
        "Speak or press 1 to chat, or say story or press 2."
    )
    assert WELCOME_MENU_FR == (
        "Le capitaine à l'appareil. Je suis une IA, et cet appel est transcrit. "
        "Bienvenue à bord de Berry-Mappemonde. "
        "Parlez ou tapez 1 pour discuter, ou dites récit ou appuyez sur 2."
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("language_key", "lang", "welcome", "options"),
    [
        ("1", "en-US", "Welcome aboard.", MENU_OPTIONS_EN),
        ("2", "fr-FR", "Bienvenue à bord.", MENU_OPTIONS_FR),
    ],
)
@pytest.mark.parametrize(("choice", "mode"), [("1", "chat"), ("2", "story")])
async def test_two_step_menu_dtmf_steps(
    orchestrator, fake_llm, language_key, lang, welcome, options, choice, mode
):
    """Step 1 chooses the language, step 2 chooses chat or story."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": language_key}))
        assert session.language == session.chosen_language == lang
        assert session._welcome_menu and session._menu_step == 2
        assert session.preferences.get("menu_step") == "2"
        assert "mode" not in session.preferences
        assert _spoken(socket.sent).endswith(f"{welcome} {options}")
        if lang == "fr-FR":
            assert {"type": "language", "ttsLanguage": lang, "transcriptionLanguage": lang} in socket.sent
        assert not fake_llm.calls
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": choice}))
        assert session._welcome_menu is False
        assert "menu_step" not in session.preferences
        assert session.preferences.get("mode") == mode
        if mode == "chat":
            assert "I'm listening" in _spoken(socket.sent) if lang == "en-US" else "Je vous écoute" in _spoken(socket.sent)
            assert session._stream_task is None
            assert not fake_llm.calls
        else:
            assert orchestrator.narration.language == lang[:2]
            assert session._stream_task is not None
            assert not session._stream_task.done()
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_key_3_is_ignored_at_both_menu_steps(orchestrator):
    """The old key 3 is gone: only 1 and 2 answer the menu."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "3"}))
        assert session._menu_step == 1 and session.chosen_language is None
        assert session.language == "en-US"
        assert "mode" not in session.preferences
        sent = len(socket.sent)
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "2"}))
        assert session._menu_step == 2 and session.language == "fr-FR"
        sent = len(socket.sent)
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "3"}))
        assert len(socket.sent) == sent
        assert session._welcome_menu and session._menu_step == 2
        assert "mode" not in session.preferences
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["en-US", "fr-FR"])
@pytest.mark.parametrize("word", ["english", "français"])
async def test_single_language_word_switches_at_both_steps(
    orchestrator, fake_llm, lang, word
):
    """A single language name switches the call and repeats the current step."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    target = "fr-FR" if word == "français" else "en-US"
    welcome = "Bienvenue à bord." if target == "fr-FR" else "Welcome aboard."
    options = MENU_OPTIONS_FR if target == "fr-FR" else MENU_OPTIONS_EN
    try:
        await session.on_message(
            socket, _pstn_setup(customParameters={"lang": lang})
        )
        assert session._menu_step == 2 and session.chosen_language == lang
        socket.sent.clear()
        await _say(session, socket, word, lang)
        assert session.language == session.chosen_language == target
        assert session._welcome_menu and session._menu_step == 2
        assert _spoken(socket.sent).endswith(f"{welcome} {options}")
        assert not fake_llm.calls
        socket.sent.clear()
        await _say(session, socket, word, target)
        assert session.language == target and session._menu_step == 2
        assert _spoken(socket.sent).endswith(f"{welcome} {options}")
        assert not fake_llm.calls
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("word", ["english", "français"])
async def test_single_language_word_switches_at_step_one(orchestrator, fake_llm, word):
    """At step 1 a single clear language name chooses the language and shows step 2."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    target = "fr-FR" if word == "français" else "en-US"
    welcome = "Bienvenue à bord." if target == "fr-FR" else "Welcome aboard."
    options = MENU_OPTIONS_FR if target == "fr-FR" else MENU_OPTIONS_EN
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, word, "en-US" if target == "fr-FR" else "fr-FR")
        assert session.language == session.chosen_language == target
        assert session._welcome_menu and session._menu_step == 2
        assert _spoken(socket.sent).endswith(f"{welcome} {options}")
        assert not fake_llm.calls
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phrase", "target"),
    [
        ("Français s'il vous plaît.", "fr-FR"),
        ("Français, s'il vous plaît.", "fr-FR"),
        ("English please.", "en-US"),
    ],
)
async def test_polite_language_answer_at_step_one_shows_step_two(
    orchestrator, fake_llm, phrase, target
):
    """A polite language-only answer selects the language and shows step 2."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    stale = "en-US" if target == "fr-FR" else "fr-FR"
    welcome = "Bienvenue à bord." if target == "fr-FR" else "Welcome aboard."
    options = MENU_OPTIONS_FR if target == "fr-FR" else MENU_OPTIONS_EN
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, phrase, stale)
        assert session.language == session.chosen_language == target
        assert session._welcome_menu and session._menu_step == 2
        assert _spoken(socket.sent).endswith(f"{welcome} {options}")
        assert "mode" not in session.preferences
        assert not fake_llm.calls
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("tag", ["en-US", "fr-FR"])
async def test_french_chat_request_at_step_one_starts_chat(orchestrator, fake_llm, tag):
    """A clear French chat request skips both steps and locks French."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, "Je voudrais discuter.", tag)
        assert session.language == session.chosen_language == "fr-FR"
        assert session._welcome_menu is False
        assert session.preferences.get("mode") == "chat"
        assert "Je vous écoute" in _spoken(socket.sent)
        assert not fake_llm.calls
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_doubt_question_locks_nothing_until_clear_speech(orchestrator, fake_llm):
    """An unclear answer at step 1 repeats the bilingual question and locks no language."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, "Okay.", "en-US")
        assert session.chosen_language is None
        assert session.language == "en-US"
        assert session._welcome_menu and session._menu_step == 1
        assert _spoken(socket.sent).endswith(LANGUAGE_MENU_OPTIONS)
        assert "mode" not in session.preferences
        assert not fake_llm.calls
        socket.sent.clear()
        await _say(session, socket, "français", "en-US")
        assert session.chosen_language == session.language == "fr-FR"
        assert session._menu_step == 2
        assert _spoken(socket.sent).endswith(f"Bienvenue à bord. {MENU_OPTIONS_FR}")
        assert not fake_llm.calls
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("opening", "lang", "target", "welcome", "options"),
    [
        ("Bonjour Captain.", "en-US", "fr-FR", "Bienvenue à bord.", MENU_OPTIONS_FR),
        ("Hello Captain.", "fr-FR", "en-US", "Welcome aboard.", MENU_OPTIONS_EN),
        ("Je suis Clément.", "en-US", "fr-FR", "Bienvenue à bord.", MENU_OPTIONS_FR),
        ("I'm Clément.", "fr-FR", "en-US", "Welcome aboard.", MENU_OPTIONS_EN),
        ("C'est Clément.", "en-US", "fr-FR", "Bienvenue à bord.", MENU_OPTIONS_FR),
    ],
)
async def test_clear_opening_skips_step_one_but_not_step_two(
    orchestrator, fake_llm, opening, lang, target, welcome, options
):
    """A clear greeting picks the language and shows step 2, without starting chat."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, opening, lang)
        assert session.language == session.chosen_language == target
        assert session._welcome_menu and session._menu_step == 2
        assert _spoken(socket.sent).endswith(f"{welcome} {options}")
        assert "mode" not in session.preferences
        assert not fake_llm.calls
        socket.sent.clear()
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "1"}))
        assert session._welcome_menu is False
        assert session.preferences.get("mode") == "chat"
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_clear_opening_with_a_chat_request_closes_the_menu(orchestrator, fake_llm):
    """The caller asked for chat with the opening, so step 2 is not needed."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, "Hello Captain, I would like to chat.", "fr-FR")
        assert session.language == session.chosen_language == "en-US"
        assert session._welcome_menu is False
        assert session.preferences.get("mode") == "chat"
        assert "listening" in _spoken(socket.sent).lower()
        assert not fake_llm.calls
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phrase", "lang", "target"),
    [
        ("Bonjour Captain, je voudrais le récit.", "en-US", "fr-FR"),
        ("Hello Captain, tell me the story.", "fr-FR", "en-US"),
    ],
)
async def test_clear_opening_with_a_story_request_starts_the_story(
    orchestrator, fake_llm, phrase, lang, target
):
    """A greeting plus a story request skips both menu steps in the spoken language."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, phrase, lang)
        assert session.language == session.chosen_language == target
        assert session._welcome_menu is False
        assert session.preferences.get("mode") == "story"
        assert orchestrator.narration.language == target[:2]
        assert session._stream_task is not None
        assert not fake_llm.calls
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "phrase", ["Comment below.", "Comment on this.", "Comment section"]
)
async def test_english_comment_openers_keep_the_session_in_english(
    orchestrator, fake_llm, phrase
):
    """English comment phrases never count as French, even on a stale tag."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        assert not opens_in_french(phrase)
        await _say(session, socket, phrase, "fr-FR")
        assert session.language == session.chosen_language == "en-US"
        assert session.preferences.get("mode") == "chat"
        assert fake_llm.calls[-1]["language"] == "en-US"
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("question", "tag"),
    [
        (
            "Bonjour Captain. Explique-moi en deux phrases le but de votre association.",
            tag,
        )
        for tag in ("fr", "en-US", "")
    ] + [
        ("Pourquoi ce projet ?", "en-US"),
        ("Quel temps fait-il ?", "en-US"),
        ("C'est quoi le projet ?", "en-US"),
        ("Qui êtes-vous ?", "en-US"),
        ("Vous êtes qui ?", "en-US"),
        ("Tu es qui ?", "en-US"),
        ("Vous faites quoi ?", "en-US"),
        ("Tu fais quoi ?", "en-US"),
    ],
)
async def test_french_opening_reaches_model_in_french(orchestrator, fake_llm, question, tag):
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, question, tag)
        assert socket.sent[0]["ttsLanguage"] == socket.sent[0]["transcriptionLanguage"] == "fr-FR"
        if question == "Quel temps fait-il ?":
            # Weather is answered locally. Check the next model turn below.
            assert not fake_llm.calls
            assert "Les vagues" in _spoken(socket.sent)
        else:
            assert fake_llm.calls[0]["user"] == question
            assert fake_llm.calls[0]["language"] == "fr-FR"
        assert session.preferences["mode"] == "chat"
        await _say(session, socket, "Et le bateau ?", "en-US")
        assert session.language == "fr-FR"
        assert fake_llm.calls[-1]["user"] == "Et le bateau ?"
        assert fake_llm.calls[-1]["language"] == "fr-FR"
        assert "Tu es le capitaine" in fake_llm.calls[0]["system"]
        await _say(session, socket, "Please speak English", "fr-FR")
        await _say(session, socket, "Why this project?", "fr-FR")
        assert session.language == fake_llm.calls[-1]["language"] == "en-US"
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_exact_january_french_question_reaches_the_model(orchestrator, fake_llm):
    question = (
        "Bonjour Captain. Je suis Clément. Explique-moi en deux phrases ce qu'est "
        "Berry-Mappemonde, et pourquoi le Berry veut relier les territoires ultramarins français."
    )
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, question, "en-US")
        assert session.language == "fr-FR"
        assert fake_llm.calls[0]["user"] == question
        assert fake_llm.calls[0]["language"] == "fr-FR"
        spoken = _spoken(socket.sent)
        assert "territoires d'outre-mer" in spoken
        assert "ultramarins" not in spoken
        assert session.history[0]["role"] == "user"
    finally:
        await session.aclose()


@pytest.mark.parametrize("opening", [
    "Why this project?", "What's the weather like?", "What is the project?",
    "Who are you?", "Comment on the project.", "Comment below.",
    "Comment on this.", "Comment section", "How far is Saint-Maur?",
    "Who is this?", "What do you do?", "What are you doing?",
])
def test_english_questions_do_not_select_french(opening):
    assert not opens_in_french(opening)
    assert opens_in_english(opening)


@pytest.mark.parametrize(
    "question",
    ["Vous êtes qui ?", "Tu es qui ?", "Vous faites quoi ?", "Tu fais quoi ?"],
)
def test_short_french_questions_are_detected(question):
    assert opens_in_french(question)
    assert not opens_in_english(question)


@pytest.mark.parametrize(
    "phrase", ["Et pourquoi ?", "Quand partez-vous ?", "Merci beaucoup", "Je voudrais discuter."]
)
def test_common_french_forms_are_detected(phrase):
    assert opens_in_french(phrase)
    assert not opens_in_english(phrase)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "question", ["Who are you?", "Who is this?", "What do you do?", "What are you doing?"]
)
async def test_short_english_questions_keep_the_session_in_english(
    orchestrator, fake_llm, question
):
    """English equivalents never trigger French on a stale fr-FR tag."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, question, "fr-FR")
        assert session.language == session.chosen_language == "en-US"
        assert fake_llm.calls[-1]["language"] == "en-US"
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("english", [False, True])
async def test_single_language_word_selects_menu_voice_and_reply(orchestrator, fake_llm, english):
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, "français", "en-US")
        assert _spoken(socket.sent).endswith(f"Bienvenue à bord. {MENU_OPTIONS_FR}")
        assert socket.sent[0]["ttsLanguage"] == socket.sent[0]["transcriptionLanguage"] == "fr-FR"
        if english:
            socket.sent.clear()
            await _say(session, socket, "english", "fr-FR")
            assert _spoken(socket.sent).endswith(f"Welcome aboard. {MENU_OPTIONS_EN}")
            assert socket.sent[0]["ttsLanguage"] == socket.sent[0]["transcriptionLanguage"] == "en-US"
        assert session._welcome_menu and not fake_llm.calls
        socket.sent.clear()
        lang, stale = ("en-US", "fr-FR") if english else ("fr-FR", "en-US")
        reply = "Here is the project." if english else "Voici le projet."
        fake_llm.tokens = [reply]
        await _say(session, socket, "Why this project?" if english else "Et ce projet ?", stale)
        assert session.language == fake_llm.calls[0]["language"] == lang
        assert any(line in _spoken(socket.sent) for line in INTRODUCTIONS[lang[:2]])
        assert _spoken(socket.sent).endswith(reply)
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_spoken_choice_beats_stale_tag_in_both_directions(orchestrator, fake_llm):
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await _say(session, socket, "Parlez français.", "en-US")
        assert session.chosen_language == "fr-FR"
        await _say(session, socket, "Pourquoi ce projet ?", "en-US")
        assert fake_llm.calls[-1]["language"] == "fr-FR"
        await _say(session, socket, "english", "fr-FR")
        await _say(session, socket, "Tell me more.", "fr-FR")
        assert fake_llm.calls[-1]["language"] == "en-US"
        await _say(session, socket, "Qui êtes-vous ?", "en-US")
        assert fake_llm.calls[-1]["language"] == "fr-FR"
    finally:
        await session.aclose()


def test_language_choice_survives_socket_reconnect(client, monkeypatch):
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", "true")
    path = _ws_url_from_twiml(client)
    headers = {"X-Twilio-Signature": compute_signature(AUTH_TOKEN, "wss://voice.example.com" + path)}
    with client.websocket_connect(path, headers=headers) as socket:
        socket.send_text(_pstn_setup())
        socket.send_json({"type": "dtmf", "digit": "2"})
        assert socket.receive_json()["ttsLanguage"] == "fr-FR"
        assert MENU_OPTIONS_FR in socket.receive_json()["token"]
        socket.close(code=1006)
    with client.websocket_connect(path, headers=headers) as socket:
        socket.send_text(_pstn_setup(connectionType="reconnect"))
        assert socket.receive_json()["ttsLanguage"] == "fr-FR"
        socket.send_json({"type": "prompt", "voicePrompt": "Et ce projet ?", "lang": "en-US"})
        assert "territoires d'outre-mer" in socket.receive_json()["token"]


@pytest.mark.asyncio
@pytest.mark.parametrize("tag", ["en-US", "fr-FR"])
async def test_initial_lang_fr_locks_against_stale_en_us_tag(orchestrator, fake_llm, tag):
    """A call started with lang=fr answers French even when STT echoes en-US."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup(customParameters={"lang": "fr"}))
        assert session.chosen_language == session.language == "fr-FR"
        assert session._welcome_menu and session._menu_step == 2
        await _say(session, socket, "Why this project?", tag)
        assert session.language == "fr-FR"
        assert fake_llm.calls[-1]["language"] == "fr-FR"
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_reconnect_without_chosen_language_reseeds_lang_fr(orchestrator, fake_llm):
    """A reconnect with no saved choice keeps the canonical initial French lock."""
    first = CaptainRelaySession(orchestrator.fork_call())
    socket = _ListSocket()
    try:
        await first.on_message(
            socket, _pstn_setup(customParameters={"lang": "fr"})
        )
        await _say(first, socket, "Et ce projet ?", "en-US")
        assert first.preferences is not None
        assert first.preferences.get("lang") == "fr"
        assert first.chosen_language == "fr-FR"
    finally:
        await first.aclose()

    now = asyncio.get_running_loop().time()
    reconnect = RelayReconnect(
        first.call_id,
        first.preferences,
        deadline_at=now + 60,
        expires_at=now + 30,
        chosen_language=None,
    )
    resumed = CaptainRelaySession(orchestrator.fork_call(), reconnect=reconnect)
    socket = _ListSocket()
    try:
        await resumed.on_message(socket, _pstn_setup(connectionType="reconnect"))
        assert resumed.chosen_language == resumed.language == "fr-FR"
        await _say(resumed, socket, "Why this project?", "en-US")
        assert resumed.language == "fr-FR"
        assert fake_llm.calls[-1]["language"] == "fr-FR"
    finally:
        await resumed.aclose()


def test_initial_lang_fr_survives_signed_reconnect(client, monkeypatch):
    """The lang=fr lock holds before and after a signed Twilio reconnect."""
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", "true")
    path = _ws_url_from_twiml(client)
    headers = {"X-Twilio-Signature": compute_signature(AUTH_TOKEN, "wss://voice.example.com" + path)}

    def next_token(socket) -> str:
        for _ in range(6):
            message = socket.receive_json()
            if message.get("token"):
                return message["token"]
        raise AssertionError("no spoken token received")

    with client.websocket_connect(path, headers=headers) as socket:
        socket.send_text(_pstn_setup(customParameters={"lang": "fr"}))
        socket.send_json(
            {"type": "prompt", "voicePrompt": "Comment below.", "lang": "en-US", "last": True}
        )
        token = next_token(socket)
        assert any(line in token for line in INTRODUCTIONS["fr"])
        assert not any(line in token for line in INTRODUCTIONS["en"])
        socket.close(code=1006)

    with client.websocket_connect(path, headers=headers) as socket:
        socket.send_text(_pstn_setup(connectionType="reconnect"))
        socket.send_json(
            {"type": "prompt", "voicePrompt": "Comment on this.", "lang": "en-US", "last": True}
        )
        token = next_token(socket)
        assert any(line in token for line in INTRODUCTIONS["fr"])
        assert not any(line in token for line in INTRODUCTIONS["en"])


@pytest.mark.asyncio
@pytest.mark.parametrize("lang, stale", [("en-US", "fr-FR"), ("fr-FR", "en-US")])
async def test_directive_locks_even_the_current_language(orchestrator, lang, stale):
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        await session.on_message(socket, json.dumps({"type": "directive", "language": lang}))
        await _say(session, socket, "Tell me more.", stale)
        assert session.language == lang
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_story_switches_back_by_voice_only(orchestrator):
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        for digit in ("2", "2"):
            await session.on_message(socket, json.dumps({"type": "dtmf", "digit": digit}))
            assert session.language == "fr-FR"
        assert session.preferences["mode"] == "story"
        await asyncio.sleep(0)
        for text, tag, lang in [
            ("english", "fr-FR", "en-US"),
            ("Tell me more.", "fr-FR", "en-US"),
            ("français", "en-US", "fr-FR"),
            ("Parlez français", "en-US", "fr-FR"),
        ]:
            await session.on_message(socket, json.dumps({
                "type": "prompt", "voicePrompt": text, "lang": tag, "last": True,
            }))
            assert session.language == lang
            assert orchestrator.narration.language == lang[:2]
            await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "3"}))
            assert session.language == lang
            await asyncio.sleep(0)
    finally:
        await session.aclose()


@pytest.fixture
def quick_reprompt(monkeypatch):
    monkeypatch.setattr("voice_ai.orchestrator.relay._INPUT_TIMEOUT_S", 0.02)
    monkeypatch.setattr("voice_ai.orchestrator.relay.estimate_spoken_seconds", lambda *a, **kw: 0)


_REPEAT_EN = "I didn't catch that. Please repeat your question."
_REPEAT_FR = "Je n'ai pas entendu votre question. Pouvez-vous la répéter ?"


@pytest.mark.asyncio
@pytest.mark.parametrize("path, expected", [
    ("menu", _REPEAT_EN + " " + LANGUAGE_MENU_OPTIONS),
    ("en", _REPEAT_EN + " " + MENU_OPTIONS_EN),
    ("fr", _REPEAT_FR + " " + MENU_OPTIONS_FR),
    ("chat", _REPEAT_EN),
])
async def test_reprompt_once_without_final_transcript(orchestrator, quick_reprompt, path, expected):
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        params = {"mode": "chat"} if path == "chat" else {}
        await session.on_message(socket, _pstn_setup(customParameters=params))
        if path in {"en", "fr"}:
            await session.on_message(
                socket, json.dumps({"type": "dtmf", "digit": "1" if path == "en" else "2"})
            )
            socket.sent.clear()
        await asyncio.wait_for(session._input_timer, 1)
        await asyncio.sleep(0.05)
        assert _spoken(socket.sent) == expected
        assert session._input_timer is None
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_invalid_directive_leaves_the_armed_timer_untouched(orchestrator, quick_reprompt):
    """An unknown directive does not cancel or re-arm the current listening timer."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        first = session._input_timer
        assert first is not None and not first.done()
        await session.on_message(socket, json.dumps({"type": "directive"}))
        assert session._input_timer is first and not first.done()
        assert session._welcome_menu and session._menu_step == 1
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode, expected", [
    ("menu", _REPEAT_FR + " " + LANGUAGE_MENU_OPTIONS),
    ("chat", _REPEAT_FR),
])
async def test_directive_rearms_listen_when_timer_was_armed(
    orchestrator, quick_reprompt, mode, expected
):
    """A directive clears the armed timer and arms a fresh one when listening."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        params = {"mode": "chat"} if mode == "chat" else {}
        await session.on_message(socket, _pstn_setup(customParameters=params))
        first = session._input_timer
        assert first is not None and not first.done()
        await session.on_message(
            socket, json.dumps({"type": "directive", "language": "fr-FR"})
        )
        await asyncio.sleep(0)
        assert first.cancelled()
        second = session._input_timer
        assert second is not None and second is not first and not second.done()
        socket.sent.clear()
        await asyncio.wait_for(second, 1)
        await asyncio.sleep(0.05)
        assert _spoken(socket.sent) == expected
        assert session._input_timer is None
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_directive_during_story_does_not_arm_a_reprompt(orchestrator, quick_reprompt):
    """A language directive mid-film restarts the film; it does not listen."""
    entered = asyncio.Event()
    release = asyncio.Event()
    blocked = True

    class _BlockingSocket(_ListSocket):
        async def send_json(self, payload: dict) -> None:
            nonlocal blocked
            await super().send_json(payload)
            if blocked and payload.get("token"):
                entered.set()
                await release.wait()

    session = CaptainRelaySession(orchestrator)
    socket = _BlockingSocket()
    try:
        await session.on_message(
            socket, _pstn_setup(customParameters={"mode": "story", "lang": "en"})
        )
        await asyncio.wait_for(entered.wait(), 1)
        assert session._narrating
        blocked = False
        await session.on_message(
            socket, json.dumps({"type": "directive", "language": "fr-FR"})
        )
        release.set()
        await asyncio.sleep(0)
        assert session._input_timer is None
        await asyncio.sleep(0.05)
        assert _REPEAT_EN not in _spoken(socket.sent)
        assert _REPEAT_FR not in _spoken(socket.sent)
        assert session._input_timer is None
    finally:
        release.set()
        await session.aclose()


@pytest.mark.asyncio
async def test_no_reprompt_during_holding_or_queued_answer(
    orchestrator, fake_llm, monkeypatch
):
    """The timer stays off while the holding passage and model answer are pending."""
    release = asyncio.Event()
    entered = asyncio.Event()
    original = fake_llm.stream

    async def slow_stream(*args, **kwargs):
        entered.set()
        await release.wait()
        async for token in original(*args, **kwargs):
            yield token

    monkeypatch.setattr(fake_llm, "stream", slow_stream)
    monkeypatch.setattr("voice_ai.orchestrator.relay._INPUT_TIMEOUT_S", 0.02)
    monkeypatch.setattr(
        "voice_ai.orchestrator.relay.estimate_spoken_seconds", lambda *a, **k: 0.05
    )
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket, _pstn_setup(customParameters={"mode": "chat", "lang": "en"})
        )
        await session.on_message(
            socket,
            json.dumps(
                {"type": "prompt", "voicePrompt": "Why this project?", "lang": "en-US", "last": True}
            ),
        )
        task = session._stream_task
        assert task is not None
        await asyncio.wait_for(entered.wait(), 1)
        await asyncio.sleep(0.06)
        assert not task.done()
        assert session._input_timer is None
        spoken = _spoken(socket.sent)
        assert CONTINUATION["en"] in spoken
        assert _REPEAT_EN not in spoken
        before_answer = _spoken(socket.sent)
        release.set()
        await asyncio.wait_for(task, 1)
        assert len(_spoken(socket.sent)) > len(before_answer)
        assert _REPEAT_EN not in _spoken(socket.sent)
        timer = session._input_timer
        assert timer is not None
        await asyncio.wait_for(timer, 1)
        await asyncio.sleep(0.05)
        assert _spoken(socket.sent).count(_REPEAT_EN) == 1
    finally:
        release.set()
        await session.aclose()


@pytest.mark.asyncio
async def test_no_reprompt_during_story(orchestrator, quick_reprompt):
    """The film never re-arms the speech timer and never gets a reprompt."""
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(
            socket, _pstn_setup(customParameters={"lang": "en"})
        )
        await session.on_message(socket, json.dumps({"type": "dtmf", "digit": "2"}))
        assert session._stream_task is not None
        assert session._input_timer is None
        await asyncio.sleep(0.06)
        assert _REPEAT_EN not in _spoken(socket.sent)
        assert session._input_timer is None
    finally:
        await session.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("question, expected", [
    ("Why this project?", _REPEAT_EN), ("Pourquoi ce projet ?", _REPEAT_FR),
])
async def test_final_cancels_timer_and_reply_rearms_once(
    orchestrator, quick_reprompt, question, expected,
):
    session = CaptainRelaySession(orchestrator)
    socket = _ListSocket()
    try:
        await session.on_message(socket, _pstn_setup())
        first = session._input_timer
        await _say(session, socket, question, "en-US")
        assert first.cancelled()
        assert expected not in _spoken(socket.sent)
        socket.sent.clear()
        await asyncio.wait_for(session._input_timer, 1)
        await asyncio.sleep(0.05)
        assert _spoken(socket.sent) == expected
    finally:
        await session.aclose()


@pytest.mark.asyncio
async def test_reprompt_waits_for_queued_intro_and_answer(orchestrator, fake_llm, monkeypatch):
    from voice_ai.narration.pacing import ManualClock

    clock = ManualClock()
    session = CaptainRelaySession(orchestrator, clock=clock)
    socket = _ListSocket()
    fake_llm.tokens = ["Here is the project."]
    monkeypatch.setattr("voice_ai.orchestrator.relay._INPUT_TIMEOUT_S", 0.01)
    monkeypatch.setattr(
        "voice_ai.orchestrator.relay.estimate_spoken_seconds",
        lambda text, **kw: 0.05 if text.strip() else 0,
    )
    try:
        await _say(session, socket, "Why this project?", "en-US")
        await asyncio.sleep(0.075)
        assert _REPEAT_EN not in _spoken(socket.sent)
        await asyncio.wait_for(session._input_timer, 1)
        assert _spoken(socket.sent).endswith(_REPEAT_EN)
    finally:
        await session.aclose()
