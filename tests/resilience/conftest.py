"""Clocks and caller ids for resilience tests. No network."""

from __future__ import annotations

import threading

import pytest

from voice_ai.resilience import JsonMemoryStore

PHONE = "+1 555 555 0199"
SALT = "test-salt-value"


class ManualClock:
    """Deterministic clock. Tests move ``now`` forward."""

    def __init__(self, now: float = 1_700_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class MemoryDisk:
    """The disk under the memory file. It counts the writes, and can stall or fail."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.writes = 0
        self.failure: OSError | None = None
        self.writing = threading.Event()
        self._answers = threading.Event()
        self._answers.set()
        self._gave_up = False
        write = JsonMemoryStore._write

        def controlled(store: JsonMemoryStore, records: dict) -> None:
            self.writes += 1
            self.writing.set()
            # The limit makes a regression fail a test instead of hanging it.
            if not self._answers.wait(timeout=10):
                self._gave_up = True
            if self.failure is not None:
                raise self.failure
            write(store, records)

        monkeypatch.setattr(JsonMemoryStore, "_write", controlled)

    @property
    def stalled(self) -> bool:
        """True while a write is held and no write has been let go."""
        return self.writing.is_set() and not self._answers.is_set() and not self._gave_up

    def stall(self) -> None:
        self.writing.clear()
        self._answers.clear()

    def answer(self) -> None:
        self._answers.set()


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock()


@pytest.fixture
def phone() -> str:
    return PHONE


@pytest.fixture
def salt() -> str:
    return SALT
