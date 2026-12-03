"""X-Twilio-Signature checks for POST /twiml. Tokens here are fixtures, not secrets."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from voice_ai.app.llm import FakeLLMProvider
from voice_ai.app.main import create_app
from voice_ai.app.signatures import compute_signature, redact_secrets

AUTH_TOKEN = "test-auth-token"
WEBHOOK_URL = "https://voice.example.com/twiml"
FORM = {"CallSid": "CA123", "From": "+15550001111", "To": "+15550002222"}
# HMAC-SHA1 of WEBHOOK_URL plus the form fields sorted by name, key AUTH_TOKEN.
SIGNATURE = "zTvheNXRmLDdKUrwDA8v6Tq7B9o="
DUPLICATE_PARAMS = {"Digits": ["2", "1"]}
# Same algorithm, with duplicate Digits values sorted before they are appended.
DUPLICATE_SIGNATURE = "y4ti71ttpIN1jkHDLuiirVvzA4g="


def _post(client: TestClient, *, signature: str | None, data: dict | None = None):
    headers = {}
    if signature is not None:
        headers["X-Twilio-Signature"] = signature
    return client.post("/twiml", data=FORM if data is None else data, headers=headers)


def test_compute_signature_matches_known_vector():
    assert compute_signature(AUTH_TOKEN, WEBHOOK_URL, FORM) == SIGNATURE


def test_duplicate_params_are_sorted_before_signing():
    assert compute_signature(AUTH_TOKEN, WEBHOOK_URL, DUPLICATE_PARAMS) == DUPLICATE_SIGNATURE


def test_valid_signature_is_accepted(client: TestClient):
    response = _post(client, signature=SIGNATURE)
    assert response.status_code == 200
    assert "text/xml" in response.headers["content-type"]
    assert "<ConversationRelay" in response.text


def test_invalid_signature_is_rejected(client: TestClient):
    response = _post(client, signature="not-a-valid-signature")
    assert response.status_code == 403


def test_signature_for_the_internal_url_is_rejected(client: TestClient):
    internal = compute_signature(AUTH_TOKEN, "http://testserver/twiml", FORM)
    response = _post(client, signature=internal)
    assert response.status_code == 403


def test_missing_signature_header_is_rejected(client: TestClient):
    response = _post(client, signature=None)
    assert response.status_code == 403


def test_missing_auth_token_is_rejected(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://voice.example.com")
    application = create_app(llm=FakeLLMProvider())
    with TestClient(application) as client:
        response = _post(client, signature=SIGNATURE)
    assert response.status_code == 403


def test_redact_secrets_hides_call_tokens():
    raw = 'wss://voice.example.com/ws?token=abc_DEF-123&x=1 token=second'
    assert redact_secrets(raw) == "wss://voice.example.com/ws?token=redacted&x=1 token=second"
