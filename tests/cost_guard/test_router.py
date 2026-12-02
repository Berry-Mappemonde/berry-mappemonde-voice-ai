"""Signed usage callbacks and the zero-PII health route."""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree

import pytest
from starlette.testclient import TestClient

from voice_ai.app.signatures import compute_signature
from voice_ai.cost_guard.config import HEALTH_PATH, USAGE_TRIGGER_PATH
from voice_ai.cost_guard.errors import CostGuardConfigError
from voice_ai.cost_guard.router import build_router, create_cost_guard_app
from voice_ai.cost_guard.store import KillSwitchStore
from voice_ai.cost_guard.twiml import UNAVAILABLE_EN, UNAVAILABLE_FR

AUTH_TOKEN = "test-auth-token"
PUBLIC_BASE_URL = "https://voice.example.com"
WEBHOOK_URL = PUBLIC_BASE_URL + USAGE_TRIGGER_PATH

_PRICE = {
    "TriggerBy": "price",
    "UsageCategory": "totalprice",
    "DateFired": "Wed, 02 Dec 2026 16:00:00 +0000",
}


def signed_headers(
    params: dict[str, str],
    *,
    token: str = AUTH_TOKEN,
    url: str = WEBHOOK_URL,
) -> dict[str, str]:
    return {"X-Twilio-Signature": compute_signature(token, url, params)}


def _params(current: str, **extra: str) -> dict[str, str]:
    payload = dict(_PRICE)
    payload["CurrentValue"] = current
    payload.update(extra)
    return payload


def _post(
    client: TestClient,
    params: dict[str, str],
    *,
    signature: str | None | object = ...,
) -> object:
    headers: dict[str, str] = {}
    if signature is ...:
        headers = signed_headers(params)
    elif signature is not None:
        headers = {"X-Twilio-Signature": str(signature)}
    return client.post(USAGE_TRIGGER_PATH, data=params, headers=headers)


def test_router_exposes_the_two_routes(store: KillSwitchStore) -> None:
    router = build_router(store)
    found = {route.path: set(route.methods or ()) for route in router.routes}
    assert "POST" in found[USAGE_TRIGGER_PATH]
    assert "GET" not in found[USAGE_TRIGGER_PATH]
    assert "GET" in found[HEALTH_PATH]
    assert "POST" not in found[HEALTH_PATH]


def test_missing_signature_is_rejected(client: TestClient, store: KillSwitchStore) -> None:
    response = _post(client, _params("10.00"), signature=None)
    assert response.status_code == 403
    assert store.status().active is False
    assert AUTH_TOKEN not in response.text


def test_invalid_signature_is_rejected(client: TestClient, store: KillSwitchStore) -> None:
    response = _post(client, _params("10.00"), signature="not-a-valid-signature")
    assert response.status_code == 403
    assert store.status().active is False


def test_tampered_body_is_rejected(client: TestClient, store: KillSwitchStore) -> None:
    params = _params("1.00")
    signature = compute_signature(AUTH_TOKEN, WEBHOOK_URL, params)
    params["CurrentValue"] = "99.00"
    response = _post(client, params, signature=signature)
    assert response.status_code == 403
    assert store.status().active is False
    assert store.status().trigger_count == 0


def test_internal_url_signature_is_rejected(client: TestClient) -> None:
    params = _params("10.00")
    internal = "http://testserver" + USAGE_TRIGGER_PATH
    signature = compute_signature(AUTH_TOKEN, internal, params)
    response = _post(client, params, signature=signature)
    assert response.status_code == 403


def test_missing_auth_token_is_rejected(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    response = _post(client, _params("10.00"))
    assert response.status_code == 403


def test_missing_public_base_url_is_rejected(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    response = _post(client, _params("10.00"))
    assert response.status_code == 403


def test_below_cap_stays_idle_and_reports_health(
    client: TestClient, store: KillSwitchStore
) -> None:
    response = _post(client, _params("9.99"))
    assert response.status_code == 200
    assert "application/json" in response.headers["content-type"]
    assert response.json() == {
        "active": False,
        "cap_usd": "10.00",
        "last_triggered_at": None,
        "trigger_count": 0,
    }
    health = client.get(HEALTH_PATH)
    assert health.status_code == 200
    assert health.json() == response.json()
    assert health.headers["cache-control"] == "no-store"
    assert store.status().active is False


def test_cap_trip_returns_twiml_and_reset_clears_health(
    client: TestClient,
    store: KillSwitchStore,
) -> None:
    response = _post(
        client,
        _params("10.00", AccountSid="ACtest", From="+15550001111"),
    )
    assert response.status_code == 200
    assert "text/xml" in response.headers["content-type"]
    root = ElementTree.fromstring(response.text)
    assert [child.tag for child in list(root)] == ["Say", "Say", "Hangup"]
    assert root[0].text == UNAVAILABLE_EN
    assert root[1].text == UNAVAILABLE_FR
    for tag in ("Pay", "Gather", "Dial"):
        assert ("<" + tag).lower() not in response.text.lower()
    assert "ACtest" not in response.text
    assert "1555" not in response.text
    assert AUTH_TOKEN not in response.text
    health = client.get(HEALTH_PATH)
    assert health.json() == {
        "active": True,
        "cap_usd": "10.00",
        "last_triggered_at": "2026-12-02T16:00:00Z",
        "trigger_count": 1,
    }
    assert "ACtest" not in health.text
    assert "1555" not in health.text
    store.reset()
    cleared = client.get(HEALTH_PATH)
    assert cleared.json()["active"] is False
    assert cleared.json()["trigger_count"] == 1
    assert cleared.json()["last_triggered_at"] == "2026-12-02T16:00:00Z"


def test_latch_survives_a_lower_callback_and_ignores_reset_fields(
    client: TestClient,
    store: KillSwitchStore,
) -> None:
    assert _post(client, _params("11.00")).status_code == 200
    follow = _post(client, _params("1.00", Reset="true", active="false"))
    assert follow.status_code == 200
    assert "text/xml" in follow.headers["content-type"]
    assert store.status().active is True
    assert store.status().trigger_count == 1


def test_signed_count_payload_is_400_and_does_not_trip(
    client: TestClient,
    store: KillSwitchStore,
) -> None:
    response = _post(client, _params("1000", TriggerBy="count"))
    assert response.status_code == 400
    assert store.status().active is False


def test_duplicate_field_is_rejected(client: TestClient, store: KillSwitchStore) -> None:
    body = b"CurrentValue=10.00&CurrentValue=11.00"
    response = client.post(
        USAGE_TRIGGER_PATH,
        content=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 403
    assert store.status().active is False


def test_wrong_media_type_is_rejected(client: TestClient) -> None:
    response = client.post(
        USAGE_TRIGGER_PATH,
        content=b"{}",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 403


def test_health_has_no_reset_route(client: TestClient) -> None:
    assert client.get(USAGE_TRIGGER_PATH).status_code == 405
    assert client.post(HEALTH_PATH).status_code == 405
    assert client.post(HEALTH_PATH + "/reset").status_code == 404


def test_corrupt_state_fails_closed_on_health(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text("{", encoding="utf-8")
    store = KillSwitchStore("5.00", path=path)
    with TestClient(create_cost_guard_app(store)) as client:
        response = client.get(HEALTH_PATH)
    assert response.status_code == 503
    assert "active" not in response.text
    assert path.read_text(encoding="utf-8") == "{"


def test_file_store_trip_is_visible_to_a_new_store(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    path = tmp_path / "state.json"
    store = KillSwitchStore("10.00", path=path)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://voice.example.com")
    with TestClient(create_cost_guard_app(store)) as client:
        response = _post(client, _params("10.00", From="+15550001111"))
        assert response.status_code == 200
    text = path.read_text(encoding="utf-8")
    assert "1555" not in text
    assert AUTH_TOKEN not in text
    reopened = KillSwitchStore("10.00", path=path)
    assert reopened.status().active is True
    reopened.reset()
    assert KillSwitchStore("10.00", path=path).status().active is False


def test_app_requires_a_configured_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VOICE_AI_COST_CAP_USD", raising=False)
    with pytest.raises(CostGuardConfigError):
        create_cost_guard_app()
