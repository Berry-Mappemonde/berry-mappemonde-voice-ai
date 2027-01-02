"""Fixtures for cost-guard webhook tests. No network and no live calls."""

from __future__ import annotations

import threading
import time
import warnings
from collections.abc import Callable

import pytest

warnings.filterwarnings(
    "ignore",
    message="Using `httpx` with `starlette.testclient` is deprecated",
)
from starlette.testclient import TestClient

from voice_ai.cost_guard.router import create_cost_guard_app
from voice_ai.cost_guard.store import KillSwitchState, KillSwitchStore

AUTH_TOKEN = "test-auth-token"
PUBLIC_BASE_URL = "https://voice.example.com"
CAP = "10.00"


class StateDisk:
    """The disk under the state file. It can stall, like a slow network disk."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._answers = threading.Event()
        self._answers.set()
        self._holds = threading.Event()
        self._gave_up = False
        load = KillSwitchStore._load

        def controlled(store: KillSwitchStore) -> KillSwitchState:
            if not self._answers.is_set() and not self._gave_up:
                self._holds.set()
                # The limit makes a regression fail a test instead of hanging it.
                self._gave_up = not self._answers.wait(timeout=10)
            return load(store)

        monkeypatch.setattr(KillSwitchStore, "_load", controlled)

    @property
    def stalled(self) -> bool:
        """True while a read is held and no read has been let go."""
        return self._holds.is_set() and not self._answers.is_set() and not self._gave_up

    def stall(self) -> None:
        """Hold the next read, and return once one is held."""
        self._holds.clear()
        self._answers.clear()
        assert self._holds.wait(timeout=5), "nothing read the state file"

    def answer(self) -> None:
        self._answers.set()


def eventually(condition: Callable[[], bool]) -> bool:
    """True once ``condition`` holds, within five seconds."""
    deadline = time.monotonic() + 5
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def watches() -> int:
    """How many threads are reading a state file."""
    return sum(thread.name == "cost-guard" for thread in threading.enumerate())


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
