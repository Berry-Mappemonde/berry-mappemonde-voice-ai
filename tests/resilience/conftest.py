"""Clocks and caller ids for resilience tests. No network."""

from __future__ import annotations

import pytest

PHONE = "+1 555 555 0199"
SALT = "test-salt-value"


class ManualClock:
    """Deterministic clock. Tests move ``now`` forward."""

    def __init__(self, now: float = 1_700_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock()


@pytest.fixture
def phone() -> str:
    return PHONE


@pytest.fixture
def salt() -> str:
    return SALT
