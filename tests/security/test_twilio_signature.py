"""X-Twilio-Signature middleware. Tokens here are fixtures, not secrets."""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path
from urllib.parse import parse_qsl

import pytest
from fastapi import Depends, FastAPI
from starlette.requests import Request
from starlette.testclient import TestClient

from voice_ai.security.signatures import (
    TwilioSignatureMiddleware,
    compute_signature,
    require_twilio_signature,
    signature_is_valid,
    signatures_required,
)

AUTH_TOKEN = "test-auth-token"
PUBLIC_URL = "https://voice.example.com/twiml"
FORM = {"CallSid": "CA123", "From": "+15550001111", "To": "+15550002222"}
# HMAC-SHA1 of PUBLIC_URL plus the form fields sorted by name, key AUTH_TOKEN.
LOCKED_SIGNATURE = "zTvheNXRmLDdKUrwDA8v6Tq7B9o="
LOCKED_DUPLICATE = "y4ti71ttpIN1jkHDLuiirVvzA4g="
PACKAGE = Path(__file__).resolve().parents[2] / "voice_ai" / "security"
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


def _build_app() -> FastAPI:
    application = FastAPI()
    application.add_middleware(TwilioSignatureMiddleware, protected_paths=("/twiml",))

    def payload(body: bytes) -> dict[str, object]:
        pairs = dict(parse_qsl(body.decode("utf-8", errors="replace"), keep_blank_values=True))
        return {"call_sid": pairs.get("CallSid"), "nbytes": len(body)}

    @application.post("/twiml")
    async def twiml(request: Request) -> dict[str, object]:
        return payload(await request.body())

    @application.post("/twiml/extra")
    async def twiml_extra(request: Request) -> dict[str, object]:
        return payload(await request.body())

    @application.post("/hook")
    async def hook(
        request: Request,
        _: None = Depends(require_twilio_signature),
    ) -> dict[str, object]:
        return payload(await request.body())

    @application.get("/healthz")
    async def healthz() -> dict[str, bool]:
        return {"ok": True}

    return application


def _enable(monkeypatch: pytest.MonkeyPatch, *, token: str | None = AUTH_TOKEN) -> None:
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", "true")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://voice.example.com")
    if token is None:
        monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    else:
        monkeypatch.setenv("TWILIO_AUTH_TOKEN", token)


def test_compute_signature_matches_the_locked_vector():
    assert compute_signature(AUTH_TOKEN, PUBLIC_URL, FORM) == LOCKED_SIGNATURE
    reversed_form = {"To": FORM["To"], "From": FORM["From"], "CallSid": FORM["CallSid"]}
    assert compute_signature(AUTH_TOKEN, PUBLIC_URL, reversed_form) == LOCKED_SIGNATURE


def test_duplicate_params_are_sorted_before_signing():
    assert compute_signature(AUTH_TOKEN, PUBLIC_URL, {"Digits": ["2", "1"]}) == LOCKED_DUPLICATE


def test_signature_is_valid_rejects_a_missing_digest():
    assert signature_is_valid("", PUBLIC_URL, FORM, LOCKED_SIGNATURE) is False
    assert signature_is_valid(AUTH_TOKEN, PUBLIC_URL, FORM, None) is False
    assert signature_is_valid(AUTH_TOKEN, PUBLIC_URL, FORM, "nope") is False


@pytest.mark.parametrize(
    ("app_env", "flag", "expected"),
    [
        ("production", None, True),
        ("Production", None, True),
        ("development", None, False),
        (None, None, False),
        ("production", "false", False),
        ("production", "off", False),
        ("development", "true", True),
        ("development", "yes", True),
        ("development", "maybe", True),
        ("production", " TRUE ", True),
    ],
)
def test_signatures_required_fails_closed_in_production(
    monkeypatch: pytest.MonkeyPatch,
    app_env: str | None,
    flag: str | None,
    expected: bool,
):
    if app_env is None:
        monkeypatch.delenv("APP_ENV", raising=False)
    else:
        monkeypatch.setenv("APP_ENV", app_env)
    if flag is None:
        monkeypatch.delenv("TWILIO_VALIDATE_SIGNATURES", raising=False)
    else:
        monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", flag)
    assert signatures_required() is expected


def test_valid_signature_is_accepted_and_the_body_is_replayed(monkeypatch: pytest.MonkeyPatch):
    _enable(monkeypatch)
    signature = compute_signature(AUTH_TOKEN, PUBLIC_URL, FORM)
    with TestClient(_build_app()) as client:
        response = client.post("/twiml", data=FORM, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    assert response.json()["call_sid"] == "CA123"


def test_dependency_accepts_the_same_signature(monkeypatch: pytest.MonkeyPatch):
    _enable(monkeypatch)
    url = "https://voice.example.com/hook"
    signature = compute_signature(AUTH_TOKEN, url, FORM)
    with TestClient(_build_app()) as client:
        response = client.post("/hook", data=FORM, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    assert response.json()["call_sid"] == "CA123"


def test_invalid_and_missing_signatures_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    _enable(monkeypatch)
    caplog.set_level("WARNING", logger="voice_ai.security.signatures")
    signature = compute_signature(AUTH_TOKEN, PUBLIC_URL, FORM)
    with TestClient(_build_app()) as client:
        invalid = client.post("/twiml", data=FORM, headers={"X-Twilio-Signature": "not-a-valid-signature"})
        missing = client.post("/twiml", data=FORM)
        internal = compute_signature(AUTH_TOKEN, "http://testserver/twiml", FORM)
        wrong_host = client.post("/twiml", data=FORM, headers={"X-Twilio-Signature": internal})
    assert invalid.status_code == 403
    assert missing.status_code == 403
    assert wrong_host.status_code == 403
    assert invalid.json()["detail"] == "Forbidden"
    text = caplog.text
    assert "signature_invalid" in text
    assert "signature_missing" in text
    assert AUTH_TOKEN not in text
    assert FORM["From"] not in text
    assert signature not in text
    assert "not-a-valid-signature" not in text


def test_unset_token_is_rejected(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture):
    _enable(monkeypatch, token=None)
    caplog.set_level("WARNING", logger="voice_ai.security.signatures")
    with TestClient(_build_app()) as client:
        response = client.post("/twiml", data=FORM, headers={"X-Twilio-Signature": LOCKED_SIGNATURE})
        health = client.get("/healthz")
    assert response.status_code == 403
    assert health.status_code == 200
    assert "token_unset" in caplog.text
    assert FORM["From"] not in caplog.text


def test_production_default_is_fail_closed_and_a_valid_signature_still_passes(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://voice.example.com/")
    signature = compute_signature(AUTH_TOKEN, PUBLIC_URL, FORM)
    with TestClient(_build_app()) as client:
        rejected = client.post("/twiml", data=FORM)
        accepted = client.post("/twiml", data=FORM, headers={"X-Twilio-Signature": signature})
        health = client.get("/healthz")
    assert rejected.status_code == 403
    assert accepted.status_code == 200
    assert health.status_code == 200


def test_dev_bypass_flag_skips_validation(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", "false")
    with TestClient(_build_app()) as client:
        response = client.post("/twiml", data=FORM)
    assert response.status_code == 200
    assert response.json()["call_sid"] == "CA123"


def test_development_default_skips_validation_until_the_flag_is_on(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("APP_ENV", "development")
    with TestClient(_build_app()) as client:
        opened = client.post("/twiml", data=FORM)
    assert opened.status_code == 200
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", "true")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://voice.example.com")
    with TestClient(_build_app()) as client:
        closed = client.post("/twiml", data=FORM)
    assert closed.status_code == 403


def test_request_url_is_signed_when_the_public_base_is_unset(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURES", "true")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    signature = compute_signature(AUTH_TOKEN, "http://testserver/twiml", FORM)
    with TestClient(_build_app()) as client:
        response = client.post("/twiml", data=FORM, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200


def test_nested_webhook_path_is_protected(monkeypatch: pytest.MonkeyPatch):
    _enable(monkeypatch)
    url = "https://voice.example.com/twiml/extra"
    signature = compute_signature(AUTH_TOKEN, url, FORM)
    with TestClient(_build_app()) as client:
        rejected = client.post("/twiml/extra", data=FORM)
        accepted = client.post("/twiml/extra", data=FORM, headers={"X-Twilio-Signature": signature})
    assert rejected.status_code == 403
    assert accepted.status_code == 200


def test_json_body_hash_is_required_and_a_tampered_body_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
):
    _enable(monkeypatch)
    body = b'{"ok":true}'
    digest = hashlib.sha256(body).hexdigest()
    url = f"https://voice.example.com/twiml?bodySHA256={digest}"
    signature = compute_signature(AUTH_TOKEN, url, None)
    headers = {"content-type": "application/json", "X-Twilio-Signature": signature}
    with TestClient(_build_app()) as client:
        accepted = client.post(f"/twiml?bodySHA256={digest}", content=body, headers=headers)
        tampered = client.post(f"/twiml?bodySHA256={digest}", content=b'{"ok":false}', headers=headers)
        missing_hash = client.post("/twiml", content=body, headers=headers)
    assert accepted.status_code == 200
    assert accepted.json()["nbytes"] == len(body)
    assert tampered.status_code == 403
    assert missing_hash.status_code == 403


def test_unreadable_form_body_is_rejected(monkeypatch: pytest.MonkeyPatch):
    _enable(monkeypatch)
    headers = {
        "content-type": "application/x-www-form-urlencoded",
        "X-Twilio-Signature": LOCKED_SIGNATURE,
    }
    with TestClient(_build_app()) as client:
        response = client.post("/twiml", content=b"\xff", headers=headers)
    assert response.status_code == 403


def test_package_does_not_call_the_network_or_name_a_payment_verb():
    files = [path for path in PACKAGE.rglob("*.py") if "__pycache__" not in path.parts]
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        # The only scheme literal builds a public webhook URL. It is not a request.
        without_scheme_prefix = lowered.replace('f"https://{base}"', "")
        assert "http://" not in lowered
        assert "https://" not in without_scheme_prefix
        for host in FORBIDDEN_HOSTS:
            assert host not in lowered, path.name
        for token in ("paypal", "stripe", "<pay", "<dial", "<gather"):
            assert token not in lowered, path.name
        _assert_imports(path, text, allowed_prefix="voice_ai.security")


def _assert_imports(path: Path, text: str, *, allowed_prefix: str) -> None:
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
                assert module == "voice_ai" or module.startswith(allowed_prefix), module
