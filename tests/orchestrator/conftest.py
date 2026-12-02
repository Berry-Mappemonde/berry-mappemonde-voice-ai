"""Fixtures for the Captain orchestrator. No network and no live calls."""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

warnings.filterwarnings(
    "ignore",
    message="Using `httpx` with `starlette.testclient` is deprecated",
)

from voice_ai.app.llm import FakeLLMProvider
from voice_ai.orchestrator import CaptainOrchestrator
from voice_ai.resilience import JsonMemoryStore

FRESH = Path(__file__).resolve().parents[1] / "tools" / "fixtures" / "fresh"
NARRATION_FIXTURES = Path(__file__).resolve().parents[1] / "narration" / "fixtures"
CALLER_SALT = "orchestrator-test-salt"
CALLER_ID = "+15551212009"
CALL_ID = "CA123"
AUTH_TOKEN = "test-auth-token"
PUBLIC_BASE_URL = "https://voice.example.com/"


@pytest.fixture
def fake_llm() -> FakeLLMProvider:
    return FakeLLMProvider(tokens=["It is 99 meters deep."])


@pytest.fixture
def memory_path(tmp_path: Path) -> Path:
    return tmp_path / "callers.json"


@pytest.fixture
def orchestrator(
    monkeypatch: pytest.MonkeyPatch,
    fake_llm: FakeLLMProvider,
    memory_path: Path,
) -> CaptainOrchestrator:
    monkeypatch.setenv("SNAPSHOT_DIR", str(FRESH))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ELEVENLABS_VOICE_ID", raising=False)
    store = JsonMemoryStore(memory_path, ttl_seconds=3600)
    captain = CaptainOrchestrator(
        llm=fake_llm,
        caller_salt=CALLER_SALT,
        memory=store,
        filler_elapsed_s=1.5,
        llm_source="gemini",
        llm_model="gemini-2.5-flash",
    )
    yield captain
    captain.close()
