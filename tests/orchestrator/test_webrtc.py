"""Browser calling uses the live Captain and issues narrowly scoped tokens."""

from __future__ import annotations

import base64
import hmac
import json
import re
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

import httpx
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.orchestrator.conftest import AUTH_TOKEN, CALL_ID, CALLER_ID, PUBLIC_BASE_URL
from voice_ai.app.signatures import compute_signature
from voice_ai.app.twiml import WELCOME_GREETING, WELCOME_GREETING_FR
from voice_ai.cost_guard import usage
from voice_ai.cost_guard.config import ABSOLUTE_CALL_CEILING_SECONDS
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app
from voice_ai.orchestrator import relay as captain_relay
from voice_ai.webrtc import router as webrtc
from voice_ai.webrtc import token as jwt

ORIGIN = PUBLIC_BASE_URL.rstrip("/")
ACCOUNT_SID = "AC" + "1" * 32
KEY_SID = "SK" + "2" * 32
APP_SID = "AP" + "3" * 32
SECRET = "test-signing-key"
TOKEN_PATH = "/webrtc/token"
ORIGIN_HEADER = {"Origin": ORIGIN}
BROWSER_HEADERS = {"Referer": f"{ORIGIN}/call", "Sec-Fetch-Site": "same-origin"}
FORWARDED_IP = "198.51.100.7"
PROXY_IP = "192.0.2.10"
CLIENT_ID = "client:web_x"


@pytest.fixture(autouse=True)
def webrtc_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEBRTC_ENABLED", "true")
    monkeypatch.setenv("WEBRTC_ALLOWED_ORIGINS", f"{ORIGIN}, https://other.example.com")
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", ACCOUNT_SID)
    monkeypatch.setenv("TWILIO_API_KEY_SID", KEY_SID)
    monkeypatch.setenv("TWILIO_API_KEY_SECRET", SECRET)
    monkeypatch.setenv("TWILIO_TWIML_APP_SID", APP_SID)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "10.00")
    for name in (
        "TURNSTILE_SECRET_KEY",
        "TURNSTILE_SITE_KEY",
        "WEBRTC_ALLOW_UNVERIFIED_TURNSTILE",
        "WEBRTC_TRUSTED_PROXY_CIDRS",
        "APP_ENV",
        "RENDER",
        "KILL_SWITCH",
        "VOICE_AI_COST_GUARD_STATE_PATH",
        "DAILY_CALL_MINUTES_CAP",
        "MAX_CONCURRENT_CALLS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(webrtc, "monotonic", lambda: 100)


@pytest.fixture
def allow_unverified_turnstile(monkeypatch):
    monkeypatch.setenv("WEBRTC_ALLOW_UNVERIFIED_TURNSTILE", "1")


@pytest.fixture
def client(orchestrator: CaptainOrchestrator, allow_unverified_turnstile):
    with TestClient(
        create_captain_app(orchestrator=orchestrator), client=(FORWARDED_IP, 12345)
    ) as test_client:
        yield test_client


def _decode(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def test_token_signature_expiry_scope_and_random_identity(client: TestClient, monkeypatch):
    monkeypatch.setattr(jwt.time, "time", lambda: 1_750_000_000)
    response = client.get(TOKEN_PATH, headers=ORIGIN_HEADER)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    first = response.json()["token"]
    header, claims, signature = first.split(".")
    assert json.loads(_decode(header)) == {"typ": "JWT", "alg": "HS256", "cty": "twilio-fpa;v=1"}
    assert _decode(signature) == hmac.digest(
        SECRET.encode(), f"{header}.{claims}".encode(), "sha256"
    )
    payload = json.loads(_decode(claims))
    assert payload["iss"] == KEY_SID
    assert payload["sub"] == ACCOUNT_SID
    assert payload["iat"] == 1_750_000_000
    assert payload["exp"] == payload["iat"] + ABSOLUTE_CALL_CEILING_SECONDS + 120
    identity = payload["grants"]["identity"]
    assert re.fullmatch(r"web_[0-9a-f]{32}", identity)
    assert payload["grants"] == {
        "identity": identity,
        "voice": {"outgoing": {"application_sid": APP_SID}},
    }
    second = client.get(TOKEN_PATH, headers=ORIGIN_HEADER).json()["token"]
    next_payload = json.loads(_decode(second.split(".")[1]))
    assert next_payload["grants"]["identity"] != identity
    assert next_payload["jti"] != payload["jti"]


@pytest.mark.parametrize(
    ("configured", "expected"),
    [(None, 900), ("120", 120), ("soon", 900)],
)
def test_token_response_carries_the_call_time_limit(
    orchestrator, monkeypatch, allow_unverified_turnstile, configured, expected
):
    if configured is None:
        monkeypatch.delenv("MAX_CALL_SECONDS", raising=False)
    else:
        monkeypatch.setenv("MAX_CALL_SECONDS", configured)
    with TestClient(
        create_captain_app(orchestrator=orchestrator), client=(FORWARDED_IP, 12345)
    ) as client:
        body = client.get(TOKEN_PATH, headers=ORIGIN_HEADER).json()
    assert body["max_call_seconds"] == expected
    assert set(body) == {"token", "max_call_seconds"}


@pytest.mark.parametrize(("duration", "limit"), [("10", 900), ("integral", 922)])
def test_story_tokens_cover_the_ws_budget_and_connection_margin(client, duration, limit):
    response = client.get(
        TOKEN_PATH, params={"mode": "story", "duration": duration}, headers=ORIGIN_HEADER
    )
    assert response.status_code == 200
    token = response.json()
    claims = json.loads(_decode(token["token"].split(".")[1]))
    assert token["max_call_seconds"] == limit
    assert limit + 120 <= claims["exp"] - claims["iat"] <= 1200


def test_browser_routes_are_off_by_default(orchestrator, monkeypatch):
    monkeypatch.delenv("WEBRTC_ENABLED")
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        assert client.get("/call").status_code == 404
        assert client.get(TOKEN_PATH, headers=ORIGIN_HEADER).status_code == 404


@pytest.mark.parametrize("block", ["kill-switch", "cost-guard"])
def test_call_block_precedes_signing(client: TestClient, monkeypatch, block):
    if block == "kill-switch":
        monkeypatch.setenv("KILL_SWITCH", "true")
    else:
        path = "/twilio/usage-trigger"
        form = {"TriggerBy": "price", "UsageCategory": "totalprice", "CurrentValue": "10.00"}
        signature = compute_signature(AUTH_TOKEN, ORIGIN + path, form)
        assert (
            client.post(path, data=form, headers={"X-Twilio-Signature": signature}).status_code
            == 200
        )
        assert client.get("/health/cost-guard").json()["active"] is True

    signer = Mock(side_effect=AssertionError("Blocked request reached the signer"))
    monkeypatch.setattr(webrtc, "sign_voice_token", signer)
    response = client.get(TOKEN_PATH, headers=ORIGIN_HEADER)
    assert response.status_code == 503
    assert "token" not in response.json()
    signer.assert_not_called()


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        (ORIGIN_HEADER, 200),
        (BROWSER_HEADERS, 200),
        ({"Origin": "https://other.example.com"}, 200),
        ({"Origin": "https://voice.example.com.evil.test"}, 403),
        ({**BROWSER_HEADERS, "Origin": "null"}, 403),
        ({**BROWSER_HEADERS, "Sec-Fetch-Site": "cross-site"}, 403),
        ({}, 403),
    ],
)
def test_token_requires_an_allowed_browser_origin(client, headers, expected):
    assert client.get(TOKEN_PATH, headers=headers).status_code == expected


def test_rate_limit_uses_rightmost_client_only_through_trusted_proxy(
    orchestrator, monkeypatch, allow_unverified_turnstile
):
    monkeypatch.setenv("WEBRTC_TRUSTED_PROXY_CIDRS", f"{PROXY_IP}/32")
    app = create_captain_app(orchestrator=orchestrator)
    with TestClient(app, client=(PROXY_IP, 12345)) as client:
        for index in range(5):
            headers = {**ORIGIN_HEADER, "X-Forwarded-For": f"203.0.113.{index + 1}, {FORWARDED_IP}"}
            assert client.get(TOKEN_PATH, headers=headers).status_code == 200

        monkeypatch.setattr(webrtc, "monotonic", lambda: 120)
        limited = client.get(TOKEN_PATH, headers=headers)
        assert limited.status_code == 429
        assert limited.headers["Retry-After"] == "40"
        assert client.get(
            TOKEN_PATH, headers={**ORIGIN_HEADER, "X-Forwarded-For": "198.51.100.8"}
        ).status_code == 200
        # Missing or malformed ingress data falls back to the same socket peer.
        for _ in range(5):
            assert client.get(TOKEN_PATH, headers=ORIGIN_HEADER).status_code == 200
        assert client.get(
            TOKEN_PATH, headers={**ORIGIN_HEADER, "X-Forwarded-For": f"{FORWARDED_IP}, invalid"}
        ).status_code == 429
        monkeypatch.setattr(webrtc, "monotonic", lambda: 160)
        assert client.get(TOKEN_PATH, headers=headers).status_code == 200


def test_rate_limit_ignores_all_forwarded_addresses_from_untrusted_peers(client):
    for index in range(1, 7):
        response = client.get(
            TOKEN_PATH, headers={**ORIGIN_HEADER, "X-Forwarded-For": f"203.0.113.{index}"}
        )
        assert response.status_code == (200 if index <= 5 else 429)


@pytest.mark.parametrize("deployment", [None, "RENDER", "APP_ENV"])
def test_turnstile_fails_closed_with_no_secret(orchestrator, monkeypatch, deployment):
    if deployment:
        monkeypatch.setenv("WEBRTC_ALLOW_UNVERIFIED_TURNSTILE", "1")
        monkeypatch.setenv(deployment, "true" if deployment == "RENDER" else "production")
    signer = Mock()
    monkeypatch.setattr(webrtc, "sign_voice_token", signer)
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        assert client.get("/call").status_code == 503
        response = client.get(TOKEN_PATH, headers=ORIGIN_HEADER)
    assert response.status_code == 503
    assert "token" not in response.json()
    signer.assert_not_called()


def test_explicit_test_flag_allows_calling_without_turnstile(client):
    assert client.get("/call").status_code == 200
    assert client.get(TOKEN_PATH, headers=ORIGIN_HEADER).status_code == 200


def test_page_enables_turnstile_and_verifies_challenges(orchestrator, monkeypatch):
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "private-challenge-key")
    monkeypatch.setenv("TURNSTILE_SITE_KEY", "public-widget-key")
    verifications = []

    def siteverify(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://challenges.cloudflare.com/turnstile/v0/siteverify"
        form = parse_qs(request.content.decode())
        assert form["secret"] == ["private-challenge-key"]
        assert form["remoteip"] == [FORWARDED_IP]
        challenge = form["response"][0]
        verifications.append(challenge)
        if challenge == "offline":
            return httpx.Response(503)
        return httpx.Response(
            200,
            json={
                "success": challenge != "invalid",
                "action": "webrtc-call",
                "hostname": "other.example.com"
                if challenge == "wrong-host"
                else urlsplit(ORIGIN).hostname,
            },
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        webrtc.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(**kwargs, transport=httpx.MockTransport(siteverify)),
    )
    with TestClient(
        create_captain_app(orchestrator=orchestrator), client=(FORWARDED_IP, 12345)
    ) as client:
        page = client.get("/call")
        assert page.status_code == 200
        assert 'data-site-key="public-widget-key"' in page.text
        assert "private-challenge-key" not in page.text
        assert "@twilio/voice-sdk@2.18.5/" in page.text
        assert client.get(TOKEN_PATH, headers=ORIGIN_HEADER).status_code == 403
        for challenge, expected in [
            ("invalid", 403),
            ("wrong-host", 403),
            ("offline", 503),
            ("valid", 200),
        ]:
            response = client.get(
                TOKEN_PATH, headers={**ORIGIN_HEADER, "X-Turnstile-Token": challenge}
            )
            assert response.status_code == expected
        assert verifications == ["invalid", "wrong-host", "offline", "valid"]


def test_tokens_are_blocked_after_sixty_cumulative_minutes(
    orchestrator, monkeypatch, allow_unverified_turnstile
):
    now = 0.0
    monkeypatch.setattr(usage, "monotonic", lambda: now)
    calls = usage.CallUsage.from_env()
    assert calls.start() is None
    assert calls.start() is None
    now = 30 * 60
    calls.finish()
    calls.finish()
    signer = Mock()
    monkeypatch.setattr(webrtc, "sign_voice_token", signer)
    app = create_captain_app(orchestrator=orchestrator, call_usage=calls)
    with TestClient(app, client=(FORWARDED_IP, 12345)) as client:
        assert client.get(TOKEN_PATH, headers=ORIGIN_HEADER).status_code == 503
    signer.assert_not_called()


def test_tokens_are_blocked_while_two_websockets_are_active(client, monkeypatch):
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", "0")
    tokens = client.app.state.tokens
    with (
        client.websocket_connect(f"/ws?token={tokens.issue()}"),
        client.websocket_connect(f"/ws?token={tokens.issue()}"),
    ):
        assert client.get(TOKEN_PATH, headers=ORIGIN_HEADER).status_code == 503
    assert client.get(TOKEN_PATH, headers=ORIGIN_HEADER).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "Please text me the link",
        "Please hand me to the crew",
        "I want to donate and talk to the crew",
    ],
)
async def test_client_callers_get_no_sms_or_handoff(orchestrator, text):
    turn = await orchestrator.handle_utterance(
        text, caller_id=CLIENT_ID, call_id=CALL_ID, sms_to=CALLER_ID
    )
    assert turn.sms is None
    assert turn.handoff is None
    assert turn.llm_invoked is False
    assert not orchestrator.handoff.tickets
    assert not orchestrator.sms.sent


def test_client_caller_skips_persistent_memory(orchestrator, memory_path: Path, monkeypatch):
    monkeypatch.setattr(orchestrator, "_film_position", lambda: ("ch-1", 3))
    orchestrator.persist_caller(CLIENT_ID, "Browser call")
    assert not memory_path.exists()
    orchestrator.persist_caller(CALLER_ID, "Phone call")
    assert memory_path.is_file()


@pytest.mark.parametrize(
    ("language", "locale", "greeting"),
    [
        (None, "en-US", WELCOME_GREETING),
        ("fr", "fr-FR", WELCOME_GREETING_FR),
    ],
)
def test_signed_client_call_selects_language_and_greeting(client, language, locale, greeting):
    form = {"CallSid": CALL_ID, "From": CLIENT_ID}
    if language is not None:
        form["lang"] = language
    signature = compute_signature(AUTH_TOKEN, ORIGIN + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    relay = ElementTree.fromstring(response.content).find("./Connect/ConversationRelay")
    assert relay is not None
    assert relay.get("language") == locale
    assert relay.get("welcomeGreeting") == greeting
    assert relay.findall("Language")[0].get("code") == locale


def _signed_twiml(client, **values):
    form = {"CallSid": CALL_ID, "From": CLIENT_ID, **values}
    signature = compute_signature(AUTH_TOKEN, ORIGIN + "/twiml", form)
    response = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    relay = ElementTree.fromstring(response.content).find("./Connect/ConversationRelay")
    assert relay is not None
    return relay


def test_twiml_preferences_and_bilingual_settings_reach_signed_relay(client, monkeypatch):
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", "true")
    relay = _signed_twiml(client, lang="fr", mode="story", duration="2", unsupported="discard")
    languages = {child.get("code"): child.attrib for child in relay.findall("Language")}
    assert set(languages) == {"fr-FR", "en-US"}
    assert relay.get("voice") == languages["fr-FR"]["voice"]
    for settings in languages.values():
        assert settings["ttsProvider"] == "ElevenLabs"
        assert settings["transcriptionProvider"] == "Deepgram"
        assert settings["speechModel"] == "nova-3-general"
        assert re.fullmatch(r"\w+-v4(?:_turbo)?-\d\.\d{2}_\d\.\d{2}", settings["voice"])
    for name, value in {
        "interruptible": "any",
        "welcomeGreetingInterruptible": "any",
        "interruptSensitivity": "medium",
        "applicationReconnect": "true",
        "dtmfDetection": "true",
        "elevenlabsTextNormalization": "off",
    }.items():
        assert relay.get(name) == value
    hints = "Berry-Mappemonde,Saint-Maur,La Rochelle,Ajaccio,Fort-de-France,Pointe-à-Pitre,Gustavia,"
    hints += "Marigot,Cayenne,Saint-Pierre,Papeete,Mata-Utu,Nouméa,Dzaoudzi,Tromelin,Saint-Gilles,"
    hints += "Europa,milles nautiques"
    assert set(hints.split(",")) <= set(relay.get("hints").split(","))

    custom = {child.get("name"): child.get("value") for child in relay.findall("Parameter")}
    assert custom == {"lang": "fr", "mode": "story", "duration": "2"}
    public_url = relay.get("url")
    path = _relay_path(public_url)
    headers = {"X-Twilio-Signature": compute_signature(AUTH_TOKEN, public_url)}
    with client.websocket_connect(path, headers=headers) as socket:
        for kind in ("info", "speaker-events", "tokens-played", "error", {"future": True}):
            socket.send_json({"type": kind})
        socket.send_json({"type": "setup", "callSid": CALL_ID, "customParameters": custom})
        first_line = socket.receive_json()
        assert first_line["type"] == "text"
        assert first_line["token"]
        assert "<" not in first_line["token"]
        call = client.app.state._calls_by_session[CALL_ID]
        assert call.language == "fr"
        assert call.narration.language == "fr"
        assert call._story_minutes == 2


@pytest.mark.parametrize(
    ("values", "parameters"),
    [({"lang": "de", "mode": "other", "duration": "999"}, {}),
     ({"lang": "FR-fr", "mode": "chat", "duration": "integral"}, {"lang": "fr", "mode": "chat"}),
     ({"mode": "story", "duration": "99"}, {"mode": "story"})],
)
def test_twiml_only_emits_allowlisted_parameters(client, values, parameters):
    relay = _signed_twiml(client, **values)
    assert {node.get("name"): node.get("value") for node in relay.findall("Parameter")} == parameters


def _relay_path(public_url):
    parsed = urlsplit(public_url)
    return f"{parsed.path}?{parsed.query}"


@pytest.mark.parametrize("trailing_slash", [False, True])
def test_ws_validates_the_public_wss_url_before_consuming_the_token(
    client, monkeypatch, trailing_slash
):
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", "true")
    relay = _signed_twiml(client, lang="fr", mode="chat")
    public_url = relay.get("url")
    path = _relay_path(public_url)
    for signed_url in (None, f"ws://testserver{path}", public_url.replace("wss:", "https:"),
                       public_url + "&extra=1"):
        headers = {} if signed_url is None else {
            "X-Twilio-Signature": compute_signature(AUTH_TOKEN, signed_url),
        }
        with pytest.raises(WebSocketDisconnect) as rejected, client.websocket_connect(
            path, headers=headers
        ):
            pytest.fail("Invalid WebSocket signature was accepted")
        assert rejected.value.code == 1008
    # No forked call was added
    assert len(client.app.state.calls) == 0

    signed_url = public_url.replace("/ws?", "/ws/?") if trailing_slash else public_url
    headers = {
        "X-Twilio-Signature": compute_signature(AUTH_TOKEN, signed_url),
        "X-Forwarded-Host": "untrusted.example.com",
        "X-Forwarded-Proto": "http",
    }
    with client.websocket_connect(path, headers=headers) as socket:
        socket.send_json({"type": "setup", "customParameters": {"lang": "fr", "mode": "chat"}, "callSid": CALL_ID})
        socket.send_json({"type": "prompt", "voicePrompt": "Bonjour", "last": True})
        assert socket.receive_json()["type"] == "text"
        call = client.app.state._calls_by_session[CALL_ID]
        assert call.language == "fr"
        assert call.narration.spoken == ()


@pytest.mark.parametrize("reconnect_sid", [CALL_ID, "different-call"])
def test_signed_reconnect_checks_call_sid_and_keeps_the_original_deadline(
    client, monkeypatch, reconnect_sid
):
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", "true")
    sessions = Mock(wraps=captain_relay.CaptainRelaySession)
    monkeypatch.setattr(captain_relay, "CaptainRelaySession", sessions)
    relay = _signed_twiml(client, lang="fr", mode="chat")
    url = relay.get("url")
    path = _relay_path(url)
    headers = {"X-Twilio-Signature": compute_signature(AUTH_TOKEN, url)}
    with client.websocket_connect(path, headers=headers) as socket:
        socket.send_json({
            "type": "setup", "callSid": CALL_ID, "customParameters": {"lang": "fr", "mode": "chat"},
        })
        socket.send_json({"type": "prompt", "voicePrompt": "Bonjour", "last": True})
        assert socket.receive_json()["type"] == "text"
        socket.close(code=1006)

    with client.websocket_connect(path, headers=headers) as socket:
        socket.send_json({"type": "setup", "callSid": reconnect_sid, "connectionType": "reconnect"})
        if reconnect_sid == CALL_ID:
            socket.send_json({"type": "prompt", "voicePrompt": "Bonjour", "last": True})
            assert socket.receive_json()["type"] == "text"
            call = client.app.state._calls_by_session[CALL_ID]
            assert call.language == "fr"
            assert call.narration.spoken == ()
            reconnect = sessions.call_args.kwargs["reconnect"]
            assert reconnect.preferences == {"lang": "fr", "mode": "chat"}
            assert reconnect.deadline_at > reconnect.expires_at
        else:
            with pytest.raises(WebSocketDisconnect) as rejected:
                socket.receive_json()
            assert rejected.value.code == 1008

    with pytest.raises(WebSocketDisconnect) as rejected, client.websocket_connect(
        path, headers=headers
    ):
        pytest.fail("A consumed reconnect token was accepted again")
    assert rejected.value.code == 1008


EDGE_IP = "192.0.2.77"


async def _pass_turnstile(*_args: object) -> None:
    return None


@pytest.mark.parametrize(
    ("deployment", "cidrs", "warned"),
    [
        ("RENDER", "", True),
        ("APP_ENV", "", True),
        (None, "", False),
        ("RENDER", f"{PROXY_IP}/32", False),
    ],
)
def test_deployed_browser_calling_warns_without_trusted_proxies(
    orchestrator, monkeypatch, caplog, deployment, cidrs, warned
):
    if deployment:
        monkeypatch.setenv(deployment, "true" if deployment == "RENDER" else "production")
    monkeypatch.setenv("WEBRTC_TRUSTED_PROXY_CIDRS", cidrs)
    with caplog.at_level("WARNING", logger=webrtc.logger.name):
        create_captain_app(orchestrator=orchestrator)
    messages = [record.getMessage() for record in caplog.records]
    assert any("WEBRTC_TRUSTED_PROXY_CIDRS is empty" in message for message in messages) is warned


@pytest.mark.parametrize("trusted", ["", f"{EDGE_IP}/32"])
def test_untrusted_peer_is_not_logged_off_the_platform_or_once_configured(
    orchestrator, monkeypatch, caplog, allow_unverified_turnstile, trusted
):
    # Without an ingress in front, or once proxies are set, the peer may be a caller.
    if trusted:
        monkeypatch.setenv("RENDER", "true")
        monkeypatch.setenv("WEBRTC_TRUSTED_PROXY_CIDRS", trusted)
        monkeypatch.setenv("TURNSTILE_SECRET_KEY", "private-challenge-key")
        monkeypatch.setattr(webrtc, "_verify_turnstile", _pass_turnstile)
    app = create_captain_app(orchestrator=orchestrator)
    with caplog.at_level("WARNING", logger=webrtc.logger.name), TestClient(
        app, client=(FORWARDED_IP, 12345)
    ) as client:
        client.get(TOKEN_PATH, headers={**ORIGIN_HEADER, "X-Forwarded-For": "203.0.113.1"})
    assert not [r for r in caplog.records if "untrusted peer" in r.getMessage()]


def test_untrusted_peer_with_forwarded_header_is_logged_once(
    orchestrator, monkeypatch, caplog, allow_unverified_turnstile
):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(webrtc, "_verify_turnstile", _pass_turnstile)
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "private-challenge-key")
    monkeypatch.setenv("TURNSTILE_SITE_KEY", "public-site-key")
    app = create_captain_app(orchestrator=orchestrator)
    with caplog.at_level("WARNING", logger=webrtc.logger.name), TestClient(
        app, client=(PROXY_IP, 12345)
    ) as client:
        for index in range(3):
            headers = {**ORIGIN_HEADER, "X-Forwarded-For": f"203.0.113.{index + 1}"}
            assert client.get(TOKEN_PATH, headers=headers).status_code == 200
        # No forwarded header: nothing to tell the operator.
        assert client.get(TOKEN_PATH, headers=ORIGIN_HEADER).status_code == 200
    logged = [r.getMessage() for r in caplog.records if "untrusted peer" in r.getMessage()]
    assert len(logged) == 1
    assert PROXY_IP in logged[0]
    # The logged address is the proxy, never a forwarded caller address.
    assert "203.0.113." not in logged[0]


def test_untrusted_peer_logging_is_capped(monkeypatch, caplog):
    peers: set[str] = set()
    with caplog.at_level("WARNING", logger=webrtc.logger.name):
        for index in range(webrtc._MAX_LOGGED_PEERS + 4):
            request = Mock()
            request.client.host = f"10.0.0.{index + 1}"
            request.headers.getlist.return_value = ["203.0.113.9"]
            assert webrtc._client_ip(request, (), peers) == f"10.0.0.{index + 1}"
    logged = [r for r in caplog.records if "untrusted peer" in r.getMessage()]
    assert len(logged) == webrtc._MAX_LOGGED_PEERS


def test_rate_limit_skips_every_trusted_hop_to_find_the_caller(
    orchestrator, monkeypatch, allow_unverified_turnstile
):
    # The ingress and an edge proxy in front of it are both trusted.
    monkeypatch.setenv("WEBRTC_TRUSTED_PROXY_CIDRS", f"{PROXY_IP}/32, {EDGE_IP}/32")
    app = create_captain_app(orchestrator=orchestrator)
    with TestClient(app, client=(PROXY_IP, 12345)) as client:
        # A spoofed first entry is ignored: the edge appended the real caller.
        caller = {**ORIGIN_HEADER, "X-Forwarded-For": f"203.0.113.50, {FORWARDED_IP}, {EDGE_IP}"}
        for _ in range(5):
            assert client.get(TOKEN_PATH, headers=caller).status_code == 200
        assert client.get(TOKEN_PATH, headers=caller).status_code == 429
        # Another caller through the same edge keeps their own limit.
        other = {**ORIGIN_HEADER, "X-Forwarded-For": f"198.51.100.8, {EDGE_IP}"}
        assert client.get(TOKEN_PATH, headers=other).status_code == 200


def test_forwarded_entries_split_across_headers_read_in_order():
    trusted = (webrtc.ip_network(f"{PROXY_IP}/32"), webrtc.ip_network(f"{EDGE_IP}/32"))
    request = Mock()
    request.client.host = PROXY_IP
    request.headers.getlist.return_value = [f"203.0.113.50, {FORWARDED_IP}", EDGE_IP]
    assert webrtc._client_ip(request, trusted) == FORWARDED_IP


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        # The appended entry is the caller unless it sits in a trusted range.
        ("203.0.113.5", "203.0.113.5"),
        (" 203.0.113.5 ", "203.0.113.5"),
        ("203.0.113.5, ::ffff:198.51.100.7", FORWARDED_IP),
        (f"203.0.113.5, ::ffff:{EDGE_IP}", "203.0.113.5"),
        (f"203.0.113.5,,{EDGE_IP}", PROXY_IP),
        ("203.0.113.5,", PROXY_IP),
        ("", PROXY_IP),
        ("[2001:db8::1]:443", PROXY_IP),
        ("2001:db8::1", "2001:db8::1"),
    ],
)
def test_forwarded_entries_resolve_from_the_right(header, expected):
    trusted = (webrtc.ip_network(f"{PROXY_IP}/32"), webrtc.ip_network(f"{EDGE_IP}/32"))
    request = Mock()
    request.client.host = PROXY_IP
    request.headers.getlist.return_value = [header]
    assert webrtc._client_ip(request, trusted) == expected


def test_forwarded_chain_of_only_trusted_hops_falls_back_to_the_socket_peer():
    trusted = (webrtc.ip_network(f"{PROXY_IP}/32"), webrtc.ip_network(f"{EDGE_IP}/32"))
    request = Mock()
    request.client.host = PROXY_IP
    request.headers.getlist.return_value = [f"{EDGE_IP}, {PROXY_IP}"]
    assert webrtc._client_ip(request, trusted) == PROXY_IP
    request.headers.getlist.return_value = [f"{FORWARDED_IP}, bad, {EDGE_IP}"]
    assert webrtc._client_ip(request, trusted) == PROXY_IP
