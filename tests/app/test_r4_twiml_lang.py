"""R4: optional /twiml lang and a localized welcomeGreeting. No network.

Omitted, blank, and unrecognized values keep the existing en-US document.
A recognized value selects the welcome line and the primary Language element.
"""

from __future__ import annotations

from xml.etree import ElementTree

import pytest
from starlette.requests import Request
from starlette.testclient import TestClient

from voice_ai.app.llm import FakeLLMProvider
from voice_ai.app.signatures import compute_signature
from voice_ai.app.twiml import (
    WELCOME_GREETING,
    WELCOME_GREETING_EN,
    WELCOME_GREETING_FR,
    build_captain_twiml,
    build_conversation_relay_twiml,
    lang_from_request,
    load_captain_voices,
    resolve_twiml_lang,
)
from voice_ai.orchestrator import CaptainOrchestrator
from voice_ai.orchestrator.app import create_captain_app
from voice_ai.voice import profile as voice_profile
from voice_ai.voice import stt_hints

AUTH_TOKEN = "test-auth-token"
PUBLIC_BASE_URL = "https://voice.example.com/"
WEBSOCKET = "wss://voice.example.com/ws?token=r4"
FORM = {"CallSid": "CA123", "From": "+15550001111", "To": "+15550002222"}
EN_VOICE = "captainEnglish01"
FR_VOICE = "capitaineFrancais01"
LEGACY_VOICE = "legacyVoice0001"
SETTINGS = "v4-0.50_0.75"
EN_ATTRIBUTE = f"{EN_VOICE}-{SETTINGS}"
FR_ATTRIBUTE = f"{FR_VOICE}-{SETTINGS}"
FRENCH_VALUES = ("fr", "fr-FR", "FR-fr", "fr_FR")
ENGLISH_VALUES = ("en", "en-US", "EN", "  en-US  ")
INVALID_VALUES = (None, "", "   ", "\n\t", "de", "es-ES", "english", "français", "en fr")
FORBIDDEN_DOMAINS = ("naviguide.fr", "escales.naviguide.fr", "blueintelligence.online")
FORBIDDEN_VERBS = ("<pay", "<gather", "<dial")
PAYMENT_WORDS = ("paypal", "donation", "paiement", "pledge", "card number", "carte bancaire")
_VOICE_ENV = (
    "ELEVENLABS_VOICE_ID",
    "ELEVENLABS_VOICE_ID_EN",
    "ELEVENLABS_VOICE_ID_FR",
    "ELEVENLABS_MODEL",
    "ELEVENLABS_STABILITY",
    "ELEVENLABS_SIMILARITY",
    "ELEVENLABS_SPEED",
)


def _signature(path: str, form: dict[str, str] | None = None) -> dict[str, str]:
    url = PUBLIC_BASE_URL.rstrip("/") + path
    return {"X-Twilio-Signature": compute_signature(AUTH_TOKEN, url, form or {})}


def _set_voices(monkeypatch: pytest.MonkeyPatch, *, french: str | None = FR_VOICE) -> None:
    for name in _VOICE_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", EN_VOICE)
    if french is not None:
        monkeypatch.setenv("ELEVENLABS_VOICE_ID_FR", french)


def _parsed(xml: str) -> tuple[ElementTree.Element, list[ElementTree.Element]]:
    root = ElementTree.fromstring(xml)
    relay = root.find("./Connect/ConversationRelay")
    assert relay is not None
    return relay, list(relay.findall("Language"))


def _assert_safe(xml: str) -> None:
    assert xml.startswith("<?xml")
    _parsed(xml)
    lowered = xml.casefold()
    for verb in FORBIDDEN_VERBS:
        assert verb not in lowered
    for domain in FORBIDDEN_DOMAINS:
        assert domain not in lowered
    for word in PAYMENT_WORDS:
        assert word not in lowered


def _assert_captain(
    xml: str,
    *,
    greeting: str,
    primary: str,
    secondary: str,
    primary_voice: str,
    secondary_voice: str,
) -> None:
    _assert_safe(xml)
    relay, languages = _parsed(xml)
    assert relay.attrib["welcomeGreeting"] == greeting
    assert not any(character.isdigit() for character in greeting)
    assert relay.attrib["language"] == primary
    assert relay.attrib["voice"] == primary_voice
    assert relay.attrib["ttsProvider"] == "ElevenLabs"
    assert relay.attrib["transcriptionProvider"] == "Deepgram"
    assert relay.attrib["speechModel"] == "nova-3-general"
    assert relay.attrib["hints"] == stt_hints()
    assert "Berry-Mappemonde" in relay.attrib["hints"]
    assert "Nouméa" in relay.attrib["hints"]
    assert relay.attrib["elevenlabsTextNormalization"] == "off"
    assert relay.attrib["applicationReconnect"] == "true"
    assert [item.attrib["code"] for item in languages] == [primary, secondary]
    assert languages[0].attrib["voice"] == primary_voice
    assert languages[1].attrib["voice"] == secondary_voice
    for item in languages:
        assert item.attrib["ttsProvider"] == "ElevenLabs"
        assert item.attrib["transcriptionProvider"] == "Deepgram"
        assert item.attrib["speechModel"] == "nova-3-general"


@pytest.fixture
def captain_client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.delenv("KILL_SWITCH", raising=False)
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    _set_voices(monkeypatch)
    captain = CaptainOrchestrator(
        llm=FakeLLMProvider(tokens=["Captain speaking."]),
        caller_salt="r4-test-salt",
        load_narration=False,
        owns_llm=False,
    )
    with TestClient(create_captain_app(orchestrator=captain)) as test_client:
        yield test_client
    captain.close()


def _request(query: str, body: bytes = b"") -> Request:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": "/twiml",
        "raw_path": b"/twiml",
        "query_string": query.encode("ascii"),
        "headers": [],
        "client": ("127.0.0.1", 1234),
        "server": ("voice.example.com", 443),
    }

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(scope, receive)


def _fetch(
    client: TestClient,
    *,
    transport: str,
    lang: str | None = None,
    form_lang: str | None = None,
) -> str:
    form = dict(FORM)
    path = "/twiml"
    if transport == "get":
        if lang is not None:
            path = f"/twiml?lang={lang}"
        response = client.get(path, headers=_signature(path))
    elif transport == "post-query":
        if lang is not None:
            path = f"/twiml?lang={lang}"
        response = client.post(path, data=form, headers=_signature(path, form))
    elif transport == "post-form":
        if form_lang is not None:
            form["lang"] = form_lang
        elif lang is not None:
            form["lang"] = lang
        response = client.post(path, data=form, headers=_signature(path, form))
    else:
        raise AssertionError(transport)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/xml")
    return response.text


@pytest.mark.parametrize("lang", INVALID_VALUES)
def test_resolve_twiml_lang_rejects_omitted_blank_and_unknown(lang: str | None) -> None:
    assert resolve_twiml_lang(lang) is None


@pytest.mark.parametrize("lang", FRENCH_VALUES + ("  fr-FR  ", "\tFR-fr\n", "fr-CA"))
def test_resolve_twiml_lang_accepts_french(lang: str) -> None:
    assert resolve_twiml_lang(lang) == "fr"


@pytest.mark.parametrize("lang", ENGLISH_VALUES + ("en_US", "En-gb"))
def test_resolve_twiml_lang_accepts_english(lang: str) -> None:
    assert resolve_twiml_lang(lang) == "en"


def test_resolve_twiml_lang_ignores_non_strings() -> None:
    assert resolve_twiml_lang(1) is None  # type: ignore[arg-type]
    assert resolve_twiml_lang(["fr"]) is None  # type: ignore[arg-type]


def test_localized_greetings_have_no_digits_and_match_the_constants() -> None:
    assert WELCOME_GREETING_EN == (
        "Captain speaking. I am an AI, and this call is transcribed. "
        "Welcome aboard Berry-Mappemonde."
    )
    assert WELCOME_GREETING_FR == (
        "Le capitaine à l'appareil. Je suis une IA, et cet appel est transcrit. "
        "Bienvenue à bord de Berry-Mappemonde."
    )
    # A call without a usable language opens in English.
    assert WELCOME_GREETING == WELCOME_GREETING_EN
    for greeting in (WELCOME_GREETING, WELCOME_GREETING_EN, WELCOME_GREETING_FR):
        assert greeting.strip() == greeting
        assert not any(character.isdigit() for character in greeting)
        assert len(greeting) <= 200


@pytest.mark.parametrize("lang", INVALID_VALUES)
def test_omitted_or_invalid_lang_keeps_the_english_captain_document(
    monkeypatch: pytest.MonkeyPatch,
    lang: str | None,
) -> None:
    _set_voices(monkeypatch)
    default = build_captain_twiml(websocket_url=WEBSOCKET)
    rendered = build_captain_twiml(websocket_url=WEBSOCKET, lang=lang)
    assert rendered == default
    assert rendered == voice_profile.build_conversation_relay_twiml(
        websocket_url=WEBSOCKET,
        profiles=load_captain_voices(),
        welcome_greeting=WELCOME_GREETING,
    )
    _assert_captain(
        rendered,
        greeting=WELCOME_GREETING,
        primary="en-US",
        secondary="fr-FR",
        primary_voice=EN_ATTRIBUTE,
        secondary_voice=FR_ATTRIBUTE,
    )
    assert "Bienvenue" not in rendered


@pytest.mark.parametrize("lang", ENGLISH_VALUES)
def test_english_lang_uses_the_english_greeting_and_language_order(
    monkeypatch: pytest.MonkeyPatch,
    lang: str,
) -> None:
    _set_voices(monkeypatch)
    default = build_captain_twiml(websocket_url=WEBSOCKET)
    rendered = build_captain_twiml(websocket_url=WEBSOCKET, lang=lang)
    assert rendered.replace(WELCOME_GREETING_EN, WELCOME_GREETING).replace(
        '<Parameter name="lang" value="en" />', ""
    ) == default
    _assert_captain(
        rendered,
        greeting=WELCOME_GREETING_EN,
        primary="en-US",
        secondary="fr-FR",
        primary_voice=EN_ATTRIBUTE,
        secondary_voice=FR_ATTRIBUTE,
    )


@pytest.mark.parametrize("lang", FRENCH_VALUES)
def test_french_lang_uses_the_french_greeting_and_language_order(
    monkeypatch: pytest.MonkeyPatch,
    lang: str,
) -> None:
    _set_voices(monkeypatch)
    rendered = build_captain_twiml(websocket_url=WEBSOCKET, lang=lang)
    _assert_captain(
        rendered,
        greeting=WELCOME_GREETING_FR,
        primary="fr-FR",
        secondary="en-US",
        primary_voice=FR_ATTRIBUTE,
        secondary_voice=EN_ATTRIBUTE,
    )
    assert WELCOME_GREETING_EN not in rendered


def test_french_keeps_the_english_voice_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_voices(monkeypatch, french=None)
    rendered = build_captain_twiml(websocket_url=WEBSOCKET, lang="fr-FR")
    _assert_captain(
        rendered,
        greeting=WELCOME_GREETING_FR,
        primary="fr-FR",
        secondary="en-US",
        primary_voice=EN_ATTRIBUTE,
        secondary_voice=EN_ATTRIBUTE,
    )


def test_legacy_voice_id_stays_the_english_voice_when_lang_is_french(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in _VOICE_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", LEGACY_VOICE)
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_FR", FR_VOICE)
    rendered = build_captain_twiml(websocket_url=WEBSOCKET, lang="fr")
    legacy = f"{LEGACY_VOICE}-{SETTINGS}"
    _assert_captain(
        rendered,
        greeting=WELCOME_GREETING_FR,
        primary="fr-FR",
        secondary="en-US",
        primary_voice=FR_ATTRIBUTE,
        secondary_voice=legacy,
    )


def test_injected_lang_cannot_add_a_verb(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_voices(monkeypatch)
    rendered = build_captain_twiml(websocket_url=WEBSOCKET, lang='en"><Pay/><Dial/><Gather/>')
    default = build_captain_twiml(websocket_url=WEBSOCKET)
    assert rendered == default
    _assert_safe(rendered)


def test_legacy_document_default_is_unchanged() -> None:
    rendered = build_conversation_relay_twiml(websocket_url=WEBSOCKET, voice_id="test-voice")
    assert rendered == build_conversation_relay_twiml(
        websocket_url=WEBSOCKET,
        voice_id="test-voice",
        lang=None,
    )
    assert rendered == build_conversation_relay_twiml(
        websocket_url=WEBSOCKET,
        voice_id="test-voice",
        lang="nope",
    )
    relay, languages = _parsed(rendered)
    assert relay.attrib["welcomeGreeting"] == WELCOME_GREETING
    assert relay.attrib["language"] == "en-US"
    assert relay.attrib["voice"] == "test-voice"
    assert [item.attrib["code"] for item in languages] == ["fr-FR"]
    assert languages[0].attrib["voice"] == "test-voice"
    assert "speechModel" not in relay.attrib


def test_legacy_document_localizes_french() -> None:
    rendered = build_conversation_relay_twiml(
        websocket_url=WEBSOCKET, voice_id="test-voice", lang="fr"
    )
    relay, languages = _parsed(rendered)
    assert relay.attrib["welcomeGreeting"] == WELCOME_GREETING_FR
    assert relay.attrib["language"] == "fr-FR"
    assert relay.attrib["voice"] == "test-voice"
    assert [item.attrib["code"] for item in languages] == ["en-US"]
    assert languages[0].attrib["voice"] == "test-voice"
    _assert_safe(rendered)


@pytest.mark.asyncio
async def test_query_lang_strips_whitespace_and_wins_over_the_form() -> None:
    spaced = _request("lang=%20FR-fr%20", b"lang=en")
    plus = _request("lang=+fr+")
    blank = _request("lang=+++", b"lang=en-US")
    invalid = _request("lang=de", b"lang=fr")
    assert await lang_from_request(spaced) == "fr"
    assert await lang_from_request(plus) == "fr"
    assert await lang_from_request(blank) == "en"
    assert await lang_from_request(invalid) is None


@pytest.mark.parametrize("transport", ("get", "post-query", "post-form"))
def test_http_omitted_lang_keeps_the_default_captain_document(
    captain_client: TestClient,
    transport: str,
) -> None:
    xml = _fetch(captain_client, transport=transport)
    relay, languages = _parsed(xml)
    assert relay.attrib["welcomeGreeting"] == WELCOME_GREETING
    assert relay.attrib["language"] == "en-US"
    assert relay.attrib["voice"] == EN_ATTRIBUTE
    assert relay.attrib["speechModel"] == "nova-3-general"
    assert [item.attrib["code"] for item in languages] == ["en-US", "fr-FR"]
    assert languages[0].attrib["voice"] == EN_ATTRIBUTE
    assert languages[1].attrib["voice"] == FR_ATTRIBUTE
    assert relay.attrib["url"].startswith("wss://voice.example.com/ws?token=")
    _assert_safe(xml)


@pytest.mark.parametrize("transport", ("post-form",))
@pytest.mark.parametrize("lang", ("", "   ", "de", "es-ES", 'fr"><Gather/>'))
def test_http_blank_or_invalid_lang_matches_a_call_without_lang(
    captain_client: TestClient,
    transport: str,
    lang: str,
) -> None:
    baseline = _fetch(captain_client, transport="post-form")
    rendered = _fetch(captain_client, transport=transport, lang=lang)
    assert rendered.replace(_token(rendered), _token(baseline)) == baseline
    relay, _languages = _parsed(rendered)
    assert relay.attrib["welcomeGreeting"] == WELCOME_GREETING
    assert relay.attrib["language"] == "en-US"


@pytest.mark.parametrize("transport", ("get", "post-query", "post-form"))
@pytest.mark.parametrize("lang", ("fr", "fr-FR", "FR-fr"))
def test_http_french_lang_on_query_and_form(
    captain_client: TestClient,
    transport: str,
    lang: str,
) -> None:
    xml = _fetch(captain_client, transport=transport, lang=lang)
    relay, languages = _parsed(xml)
    _assert_captain(
        xml,
        greeting=WELCOME_GREETING_FR,
        primary="fr-FR",
        secondary="en-US",
        primary_voice=FR_ATTRIBUTE,
        secondary_voice=EN_ATTRIBUTE,
    )
    assert relay.attrib["url"].startswith("wss://voice.example.com/ws?token=")
    assert languages[0].attrib["code"] == "fr-FR"


@pytest.mark.parametrize("transport", ("get", "post-query", "post-form"))
@pytest.mark.parametrize("lang", ("en", "en-US", "EN"))
def test_http_english_lang_on_query_and_form(
    captain_client: TestClient,
    transport: str,
    lang: str,
) -> None:
    xml = _fetch(captain_client, transport=transport, lang=lang)
    _assert_captain(
        xml,
        greeting=WELCOME_GREETING_EN,
        primary="en-US",
        secondary="fr-FR",
        primary_voice=EN_ATTRIBUTE,
        secondary_voice=FR_ATTRIBUTE,
    )


def test_http_form_whitespace_and_query_precedence(captain_client: TestClient) -> None:
    spaced = _fetch(captain_client, transport="post-form", form_lang="  fr-FR  ")
    relay, languages = _parsed(spaced)
    assert relay.attrib["welcomeGreeting"] == WELCOME_GREETING_FR
    assert [item.attrib["code"] for item in languages] == ["fr-FR", "en-US"]

    form = {**FORM, "lang": "en"}
    response = captain_client.post(
        "/twiml?lang=fr",
        data=form,
        headers=_signature("/twiml?lang=fr", form),
    )
    assert response.status_code == 200
    winner, winner_languages = _parsed(response.text)
    assert winner.attrib["welcomeGreeting"] == WELCOME_GREETING_FR
    assert [item.attrib["code"] for item in winner_languages] == ["fr-FR", "en-US"]
    _assert_safe(response.text)


def test_library_route_default_greeting_is_english(client: TestClient) -> None:
    response = client.post("/twiml", data=FORM, headers=_signature("/twiml", FORM))
    assert response.status_code == 200
    relay, languages = _parsed(response.text)
    assert relay.attrib["welcomeGreeting"] == WELCOME_GREETING
    assert relay.attrib["language"] == "en-US"
    assert [item.attrib["code"] for item in languages] == ["fr-FR"]
    assert "Bienvenue" not in response.text


def test_library_route_get_and_post_localize_lang(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "test-voice")
    french = _fetch(client, transport="post-form", lang="fr-FR")
    english = _fetch(client, transport="get", lang="EN")
    invalid = _fetch(client, transport="get", lang="de")
    french_relay, french_languages = _parsed(french)
    english_relay, english_languages = _parsed(english)
    invalid_relay, invalid_languages = _parsed(invalid)
    assert french_relay.attrib["welcomeGreeting"] == WELCOME_GREETING_FR
    assert french_relay.attrib["language"] == "fr-FR"
    assert french_relay.attrib["voice"] == "test-voice"
    assert [item.attrib["code"] for item in french_languages] == ["en-US"]
    assert french_languages[0].attrib["voice"] == "test-voice"
    assert english_relay.attrib["welcomeGreeting"] == WELCOME_GREETING_EN
    assert english_relay.attrib["language"] == "en-US"
    assert [item.attrib["code"] for item in english_languages] == ["fr-FR"]
    assert invalid_relay.attrib["welcomeGreeting"] == WELCOME_GREETING
    assert invalid_relay.attrib["language"] == "en-US"
    assert [item.attrib["code"] for item in invalid_languages] == ["fr-FR"]
    for body in (french, english, invalid):
        _assert_safe(body)


def _token(xml: str) -> str:
    relay, _languages = _parsed(xml)
    return relay.attrib["url"].split("token=", 1)[1]
