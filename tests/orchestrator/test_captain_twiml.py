"""Live Captain /twiml uses the ElevenLabs v4 bilingual voice profile. No network."""

from __future__ import annotations

import logging
from xml.etree import ElementTree

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, PUBLIC_BASE_URL
from voice_ai.app.relay import CallTokenStore
from voice_ai.app.signatures import compute_signature
from voice_ai.app.twiml import WELCOME_GREETING
from voice_ai.cost_guard import unavailable_twiml
from voice_ai.orchestrator import CaptainOrchestrator
from voice_ai.orchestrator.app import create_captain_app
from voice_ai.voice import PLACEHOLDER_VOICE_ID_FR, stt_hints

FORM = {"CallSid": "CA123", "From": "+15550001111", "To": "+15550002222"}
SIGNATURE = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", FORM)
EN_VOICE = "captainEnglish01"
FR_VOICE = "capitaineFrancais01"
LEGACY_VOICE = "legacyVoice0001"
SETTINGS = "v4-0.50_0.75"
APP_LOGGER = "voice_ai.orchestrator.app"
_VOICE_ENV = (
    "ELEVENLABS_VOICE_ID",
    "ELEVENLABS_VOICE_ID_EN",
    "ELEVENLABS_VOICE_ID_FR",
    "ELEVENLABS_MODEL",
    "ELEVENLABS_STABILITY",
    "ELEVENLABS_SIMILARITY",
    "ELEVENLABS_SPEED",
)


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _VOICE_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("KILL_SWITCH", raising=False)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")


@pytest.fixture
def client(orchestrator: CaptainOrchestrator):
    with TestClient(create_captain_app(orchestrator=orchestrator)) as test_client:
        yield test_client


def _relay(client: TestClient, **extra_form: str) -> tuple[ElementTree.Element, dict[str, dict[str, str]]]:
    form = {**FORM, **extra_form}
    signature = compute_signature(AUTH_TOKEN, PUBLIC_BASE_URL.rstrip("/") + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/xml")
    root = ElementTree.fromstring(response.text)
    relay = root.find("./Connect/ConversationRelay")
    assert relay is not None
    languages = {element.attrib["code"]: element.attrib for element in relay.findall("Language")}
    return relay, languages


def test_twiml_uses_v4_bilingual_voices_nova3_and_hints(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", EN_VOICE)
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_FR", FR_VOICE)
    relay, languages = _relay(client, mode="chat")

    assert relay.attrib["language"] == "en-US"
    assert relay.attrib["ttsProvider"] == "ElevenLabs"
    assert relay.attrib["transcriptionProvider"] == "Deepgram"
    assert relay.attrib["voice"] == f"{EN_VOICE}-{SETTINGS}"
    assert relay.attrib["speechModel"] == "nova-3-general"
    assert relay.attrib["hints"] == stt_hints()
    assert relay.attrib["hints"]
    assert relay.attrib["welcomeGreeting"] == WELCOME_GREETING
    assert relay.attrib["applicationReconnect"] == "true"
    assert relay.attrib["url"].startswith("wss://voice.example.com/ws?token=")

    assert set(languages) == {"en-US", "fr-FR"}
    assert languages["en-US"]["voice"] == f"{EN_VOICE}-{SETTINGS}"
    assert languages["fr-FR"]["voice"] == f"{FR_VOICE}-{SETTINGS}"
    for attributes in languages.values():
        assert attributes["ttsProvider"] == "ElevenLabs"
        assert attributes["transcriptionProvider"] == "Deepgram"
        assert attributes["speechModel"] == "nova-3-general"


def test_twiml_issues_a_fresh_token_per_call(client: TestClient) -> None:
    first, _ = _relay(client)
    second, _ = _relay(client)
    assert first.attrib["url"] != second.attrib["url"]


def test_legacy_voice_id_is_the_english_fallback(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", LEGACY_VOICE)
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_FR", FR_VOICE)
    relay, languages = _relay(client)
    assert relay.attrib["voice"] == f"{LEGACY_VOICE}-{SETTINGS}"
    assert languages["en-US"]["voice"] == f"{LEGACY_VOICE}-{SETTINGS}"
    assert languages["fr-FR"]["voice"] == f"{FR_VOICE}-{SETTINGS}"


def test_french_falls_back_to_the_english_voice_id(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", EN_VOICE)
    relay, languages = _relay(client)
    assert languages["fr-FR"]["voice"] == f"{EN_VOICE}-{SETTINGS}"
    assert PLACEHOLDER_VOICE_ID_FR not in ElementTree.tostring(relay, encoding="unicode")


def test_french_falls_back_to_the_legacy_voice_id(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", LEGACY_VOICE)
    relay, languages = _relay(client)
    assert relay.attrib["voice"] == f"{LEGACY_VOICE}-{SETTINGS}"
    assert languages["en-US"]["voice"] == f"{LEGACY_VOICE}-{SETTINGS}"
    assert languages["fr-FR"]["voice"] == f"{LEGACY_VOICE}-{SETTINGS}"


def test_french_prefers_english_over_legacy_for_its_fallback(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", LEGACY_VOICE)
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", EN_VOICE)
    _relay_element, languages = _relay(client)
    assert languages["fr-FR"]["voice"] == f"{EN_VOICE}-{SETTINGS}"


def test_english_voice_id_wins_over_the_legacy_one(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", LEGACY_VOICE)
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", EN_VOICE)
    relay, languages = _relay(client)
    assert relay.attrib["voice"] == f"{EN_VOICE}-{SETTINGS}"
    assert languages["en-US"]["voice"] == f"{EN_VOICE}-{SETTINGS}"


def test_unsigned_twiml_is_still_refused(client: TestClient) -> None:
    response = client.post("/twiml", data=FORM)
    assert response.status_code == 403
    assert "ConversationRelay" not in response.text


def test_kill_switch_still_refuses_before_the_profile(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KILL_SWITCH", "true")
    response = client.post("/twiml", data=FORM, headers={"X-Twilio-Signature": SIGNATURE})
    assert response.status_code == 200
    assert "ConversationRelay" not in response.text
    assert "<Hangup" in response.text


def _app_errors(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == APP_LOGGER and record.levelno >= logging.ERROR
    ]


def _startup_errors(
    orchestrator: CaptainOrchestrator,
    caplog: pytest.LogCaptureFixture,
) -> list[str]:
    caplog.clear()
    caplog.set_level(logging.INFO, logger=APP_LOGGER)
    create_captain_app(orchestrator=orchestrator)
    return _app_errors(caplog)


def test_startup_logs_nothing_when_the_profile_is_valid(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", EN_VOICE)
    assert _startup_errors(orchestrator, caplog) == []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ELEVENLABS_VOICE_ID_EN", "bad-voice-id"),
        ("ELEVENLABS_VOICE_ID_FR", "short"),
        ("ELEVENLABS_VOICE_ID", "has spaces in it"),
        ("ELEVENLABS_MODEL", "v3"),
        ("ELEVENLABS_STABILITY", "1.5"),
        ("ELEVENLABS_SIMILARITY", "nan"),
        ("ELEVENLABS_SPEED", "1.1"),
        ("PUBLIC_BASE_URL", "http://voice.example.com"),
        ("PUBLIC_BASE_URL", "https://user:pw@voice.example.com"),
    ],
)
def test_startup_logs_one_error_naming_the_bad_setting(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    name: str,
    value: str,
) -> None:
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", EN_VOICE)
    monkeypatch.setenv(name, value)
    errors = _startup_errors(orchestrator, caplog)
    assert len(errors) == 1
    assert name in errors[0]
    assert value not in errors[0]


def test_startup_flags_missing_voice_ids_and_public_base_url(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("PUBLIC_BASE_URL")
    errors = _startup_errors(orchestrator, caplog)
    assert len(errors) == 1
    assert "ELEVENLABS_VOICE_ID_EN" in errors[0]
    assert "PUBLIC_BASE_URL" in errors[0]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ELEVENLABS_VOICE_ID_EN", "bad-voice-id"),
        ("ELEVENLABS_VOICE_ID", "bad-voice-id"),
        ("ELEVENLABS_SPEED", "1.1"),
        ("PUBLIC_BASE_URL", "http://voice.example.com"),
    ],
)
def test_unbuildable_twiml_returns_unavailable_never_500(
    orchestrator: CaptainOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    name: str,
    value: str,
) -> None:
    monkeypatch.setenv(name, value)
    base = value if name == "PUBLIC_BASE_URL" else PUBLIC_BASE_URL
    signature = compute_signature(AUTH_TOKEN, base.rstrip("/") + "/twiml", FORM)
    tokens = CallTokenStore()
    issued: list[str] = []
    original_issue = tokens.issue

    def _issue() -> str:
        token = original_issue()
        issued.append(token)
        return token

    tokens.issue = _issue  # type: ignore[method-assign]
    application = create_captain_app(orchestrator=orchestrator, tokens=tokens)
    caplog.clear()
    caplog.set_level(logging.INFO, logger=APP_LOGGER)
    with TestClient(application, raise_server_exceptions=False) as test_client:
        response = test_client.post("/twiml", data=FORM, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/xml")
    assert response.text == unavailable_twiml()
    errors = _app_errors(caplog)
    assert len(errors) == 1
    assert "captain twiml could not be built" in errors[0]
    assert len(issued) == 1
    assert tokens.consume(issued[0]) is False
