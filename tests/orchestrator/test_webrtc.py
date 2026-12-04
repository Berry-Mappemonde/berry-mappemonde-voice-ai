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

from tests.orchestrator.conftest import AUTH_TOKEN, CALL_ID, CALLER_ID, PUBLIC_BASE_URL
from voice_ai.app.signatures import compute_signature
from voice_ai.orchestrator import CaptainOrchestrator, create_captain_app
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
        "TURNSTILE_SECRET",
        "TURNSTILE_SITE_KEY",
        "KILL_SWITCH",
        "VOICE_AI_COST_GUARD_STATE_PATH",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(webrtc, "monotonic", lambda: 100)


@pytest.fixture
def client(orchestrator: CaptainOrchestrator):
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
    assert payload["exp"] == payload["iat"] + 300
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
    [(None, 300), ("120", 120), ("soon", 300)],
)
def test_token_response_carries_the_call_time_limit(
    orchestrator, monkeypatch, configured, expected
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


def test_rate_limit_ignores_spoofed_leftmost_forwarded_address(client, monkeypatch):
    for index in range(5):
        headers = {**ORIGIN_HEADER, "X-Forwarded-For": f"203.0.113.{index + 1}, {FORWARDED_IP}"}
        assert client.get(TOKEN_PATH, headers=headers).status_code == 200

    spoofed = {**ORIGIN_HEADER, "X-Forwarded-For": f"192.0.2.1, {FORWARDED_IP}"}
    limited = client.get(TOKEN_PATH, headers=spoofed)
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "20"
    # A missing forwarded header uses the TestClient peer, the same address.
    assert client.get(TOKEN_PATH, headers=ORIGIN_HEADER).status_code == 429
    new_ip = {**ORIGIN_HEADER, "X-Forwarded-For": "198.51.100.8"}
    assert client.get(TOKEN_PATH, headers=new_ip).status_code == 200
    monkeypatch.setattr(webrtc, "monotonic", lambda: 120)
    assert client.get(TOKEN_PATH, headers=spoofed).status_code == 200


def test_page_enables_turnstile_and_verifies_challenges(orchestrator, monkeypatch):
    monkeypatch.setenv("TURNSTILE_SECRET", "private-challenge-key")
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
        (None, "en-US", "Captain speaking"),
        ("fr", "fr-FR", "Le capitaine à l'appareil. Bienvenue à bord de Berry-Mappemonde."),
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
