"""Fixtures for cost-guard webhook tests. No network and no live calls."""

from __future__ import annotations

import warnings

import pytest

warnings.filterwarnings(
    "ignore",
    message="Using `httpx` with `starlette.testclient` is deprecated",
)
from starlette.testclient import TestClient

from voice_ai.app.signatures import compute_signature
from voice_ai.cost_guard.config import USAGE_TRIGGER_PATH
from voice_ai.cost_guard.router import create_cost_guard_app
from voice_ai.cost_guard.store import KillSwitchStore

AUTH_TOKEN = "test-auth-token"
PUBLIC_BASE_URL = "https://voice.example.com"
WEBHOOK_URL = PUBLIC_BASE_URL + USAGE_TRIGGER_PATH
CAP = "10.00"


@pytest.fixture
def store() -> KillSwitchStore:
    return KillSwitchStore(CAP)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, store: KillSwitchStore):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    application = create_cost_guard_app(store)
    with TestClient(application) as test_client:
        yield test_client


def signed_headers(
    params: dict[str, str],
    *,
    token: str = AUTH_TOKEN,
    url: str = WEBHOOK_URL,
) -> dict[str, str]:
    return {"X-Twilio-Signature": compute_signature(token, url, params)}
