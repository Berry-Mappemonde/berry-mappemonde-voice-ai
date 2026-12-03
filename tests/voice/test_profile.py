"""ElevenLabs v4 Captain profile. No live voice API is called."""

from __future__ import annotations

import ast
import socket
from pathlib import Path
from xml.etree import ElementTree

import httpx
import pytest

from voice_ai.voice import (
    PLACEHOLDER_VOICE_ID_EN,
    PLACEHOLDER_VOICE_ID_FR,
    CaptainVoiceProfile,
    VoiceSettings,
    build_conversation_relay_twiml,
    conversation_relay_attributes,
    load_bilingual_voices,
    load_captain_profile,
)

PACKAGE = Path(__file__).resolve().parents[2] / "voice_ai" / "voice"
FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
_BANNED_ROOTS = {
    "aiohttp",
    "elevenlabs",
    "http",
    "httpx",
    "requests",
    "socket",
    "twilio",
    "urllib3",
    "websockets",
}
WEBSOCKET_URL = "wss://voice.example.com/ws"


def test_unset_env_uses_placeholder_voice_ids():
    voices = load_bilingual_voices()
    assert voices.english.voice_id == PLACEHOLDER_VOICE_ID_EN
    assert voices.french.voice_id == PLACEHOLDER_VOICE_ID_FR
    assert voices.english.voice_attribute() == "placeholderENVoice01-v4-0.50_0.75"
    assert voices.french.voice_attribute() == "placeholderFRVoice01-v4-0.50_0.75"
    assert voices.english.locale == "en-US"
    assert voices.french.locale == "fr-FR"


def test_env_voice_ids_and_settings_are_copied_into_the_attribute(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", "ENVoiceId0123456789")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_FR", "FRVoiceId0123456789")
    monkeypatch.setenv("ELEVENLABS_STABILITY", "0.35")
    monkeypatch.setenv("ELEVENLABS_SIMILARITY", "0.8")
    monkeypatch.setenv("ELEVENLABS_MODEL", "V4")
    voices = load_bilingual_voices()
    assert voices.english.voice_attribute() == "ENVoiceId0123456789-v4-0.35_0.80"
    assert voices.french.voice_attribute() == "FRVoiceId0123456789-v4-0.35_0.80"


def test_v4_turbo_keeps_speed_at_one(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ELEVENLABS_MODEL", "v4_turbo")
    attribute = load_captain_profile("fr-FR").voice_attribute()
    assert attribute == "placeholderFRVoice01-v4_turbo-0.50_0.75"


@pytest.mark.parametrize(
    ("field_name", "low", "high"),
    [("stability", 0.0, 1.0), ("similarity", 0.0, 1.0), ("speed", 0.7, 1.2)],
)
def test_setting_bounds_are_inclusive(field_name: str, low: float, high: float):
    low_settings = VoiceSettings(**{field_name: low})
    high_settings = VoiceSettings(**{field_name: high})
    assert getattr(low_settings, field_name) == low
    assert getattr(high_settings, field_name) == high
    with pytest.raises(ValueError, match=field_name):
        VoiceSettings(**{field_name: low - 0.01})
    with pytest.raises(ValueError, match=field_name):
        VoiceSettings(**{field_name: high + 0.01})


def test_boolean_settings_are_rejected():
    with pytest.raises(TypeError):
        VoiceSettings(stability=True)  # type: ignore[arg-type]


def test_v4_attribute_refuses_a_speed_other_than_one():
    profile = CaptainVoiceProfile(
        lang="en",
        voice_id=PLACEHOLDER_VOICE_ID_EN,
        settings=VoiceSettings(speed=1.2),
    )
    with pytest.raises(ValueError, match="speed 1.0"):
        profile.voice_attribute()
    assert profile.settings.speed == 1.2


def test_a_bad_voice_id_is_rejected_without_echoing_the_value(monkeypatch: pytest.MonkeyPatch):
    raw = "not a voice id !!"
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", raw)
    with pytest.raises(ValueError, match="ELEVENLABS_VOICE_ID_EN") as caught:
        load_captain_profile("en")
    assert raw not in str(caught.value)


def test_an_unknown_model_is_rejected(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ELEVENLABS_MODEL", "flash_v2")
    with pytest.raises(ValueError, match="v4"):
        load_captain_profile("en")


def test_conversation_relay_attributes_describe_the_english_captain():
    attributes = conversation_relay_attributes(websocket_url=WEBSOCKET_URL)
    assert attributes["url"] == WEBSOCKET_URL
    assert attributes["language"] == "en-US"
    assert attributes["ttsProvider"] == "ElevenLabs"
    assert attributes["voice"] == "placeholderENVoice01-v4-0.50_0.75"
    assert attributes["transcriptionProvider"] == "Deepgram"
    assert attributes["elevenlabsTextNormalization"] == "off"
    assert attributes["welcomeGreeting"] == "Captain speaking"
    assert "Berry-Mappemonde" in attributes["hints"]
    assert "Nouméa" in attributes["hints"]


def test_twiml_carries_both_voices_and_no_payment_noun(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", "ENVoiceId0123456789")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_FR", "FRVoiceId0123456789")
    xml = build_conversation_relay_twiml(websocket_url=WEBSOCKET_URL)
    root = ElementTree.fromstring(xml)
    relay = root.find("./Connect/ConversationRelay")
    languages = root.findall("./Connect/ConversationRelay/Language")
    assert relay is not None
    assert relay.attrib["voice"] == "ENVoiceId0123456789-v4-0.50_0.75"
    assert relay.attrib["elevenlabsTextNormalization"] == "off"
    by_code = {item.attrib["code"]: item.attrib["voice"] for item in languages}
    assert by_code == {
        "en-US": "ENVoiceId0123456789-v4-0.50_0.75",
        "fr-FR": "FRVoiceId0123456789-v4-0.50_0.75",
    }
    lowered = xml.lower()
    for token in ("<pay", "<dial", "<gather", "paypal"):
        assert token not in lowered


@pytest.mark.parametrize(
    "url",
    [
        "https://voice.example.com/ws",
        "ws://voice.example.com/ws",
        "wss://user:pass@voice.example.com/ws",
    ],
)
def test_websocket_url_must_be_wss_without_credentials(url: str):
    with pytest.raises(ValueError):
        conversation_relay_attributes(websocket_url=url)


def test_per_call_query_is_kept_on_the_websocket_url():
    url = "wss://voice.example.com/ws?token=abc"
    assert conversation_relay_attributes(websocket_url=url)["url"] == url


def test_builder_does_not_open_a_socket(monkeypatch: pytest.MonkeyPatch):
    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network")

    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(httpx.Client, "__init__", boom)
    monkeypatch.setattr(httpx.AsyncClient, "__init__", boom)
    xml = build_conversation_relay_twiml(websocket_url=WEBSOCKET_URL)
    assert "<ConversationRelay" in xml


def test_package_does_not_call_the_network_or_name_a_payment_verb():
    files = [path for path in PACKAGE.rglob("*.py") if "__pycache__" not in path.parts]
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        assert "http://" not in lowered
        assert "https://" not in lowered
        for host in FORBIDDEN_HOSTS:
            assert host not in lowered, path.name
        for token in ("paypal", "stripe", "<pay", "<dial", "<gather"):
            assert token not in lowered, path.name
        tree = ast.parse(text, filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                modules = [node.module]
            for module in modules:
                root = module.split(".", 1)[0]
                assert root not in _BANNED_ROOTS, f"{path.name} imports {module}"
                assert not module.startswith("urllib.request")
                if root == "voice_ai":
                    assert module.startswith("voice_ai.voice"), module
