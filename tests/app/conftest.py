"""Shared fixtures for the Conversation Relay app tests. No network, no live calls."""

from __future__ import annotations

import warnings

import pytest

warnings.filterwarnings(
    "ignore",
    message="Using `httpx` with `starlette.testclient` is deprecated",
)
from starlette.testclient import TestClient

from voice_ai.app.llm import FakeLLMProvider
from voice_ai.app.main import create_app

AUTH_TOKEN = "test-auth-token"
PUBLIC_BASE_URL = "https://voice.example.com/"


@pytest.fixture
def fake_llm() -> FakeLLMProvider:
    return FakeLLMProvider(tokens=["Captain ", "speaking."])


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_llm: FakeLLMProvider):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return create_app(llm=fake_llm)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
