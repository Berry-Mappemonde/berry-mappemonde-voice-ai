"""Keep signature and telemetry tests off the developer environment."""

from __future__ import annotations

import warnings

import pytest

warnings.filterwarnings(
    "ignore",
    message="Using `httpx` with `starlette.testclient` is deprecated",
)


def _preload_test_client() -> None:
    """Import the client once while the deprecation filter above is active."""
    from starlette.testclient import TestClient

    assert TestClient.__name__ == "TestClient"


_preload_test_client()

_CLEARED = (
    "APP_ENV",
    "PUBLIC_BASE_URL",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_VALIDATE_SIGNATURES",
    "VOICE_AI_TELEMETRY_PEPPER",
)


@pytest.fixture(autouse=True)
def _clear_security_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _CLEARED:
        monkeypatch.delenv(name, raising=False)
