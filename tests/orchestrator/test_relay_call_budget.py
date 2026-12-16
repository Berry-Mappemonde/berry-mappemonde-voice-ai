"""The relay hangup is resolve_call_budget, then a 900-second ceiling."""

from __future__ import annotations

import pytest

from voice_ai.cost_guard.call_budget import resolve_call_budget
from voice_ai.cost_guard.config import (
    ABSOLUTE_CALL_CEILING_SECONDS,
    CALL_CEILING_SECONDS_ENV,
    DAILY_CALL_MINUTES_CAP_ENV,
)
from voice_ai.orchestrator.relay import RELAY_TIMEOUT_CEILING_SECONDS, relay_timeout_seconds

_ENV = (
    "MAX_CALL_SECONDS",
    CALL_CEILING_SECONDS_ENV,
    "VOICE_AI_CALL_QA_MARGIN_SECONDS",
    DAILY_CALL_MINUTES_CAP_ENV,
)


@pytest.fixture(autouse=True)
def _quiet_budget_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)


def test_relay_timeout_calls_resolve_call_budget_and_caps_at_900(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, object]] = []
    real = resolve_call_budget

    def wrapped(*args: object, **kwargs: object) -> object:
        seen.append(dict(kwargs))
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("voice_ai.orchestrator.relay.resolve_call_budget", wrapped)
    seconds = relay_timeout_seconds({"duration": "integral"}, 17)
    assert seen == [{"mode": "full", "floor_seconds": 17}]
    assert seconds == RELAY_TIMEOUT_CEILING_SECONDS == 900
    assert real(mode="full", floor_seconds=17).max_call_seconds == ABSOLUTE_CALL_CEILING_SECONDS
    assert seconds < ABSOLUTE_CALL_CEILING_SECONDS


def test_a_lower_configured_ceiling_still_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CALL_CEILING_SECONDS_ENV, "600")
    assert relay_timeout_seconds({"duration": "10"}, 17) == 600


def test_unspecified_and_short_lengths_stay_inside_the_ceiling() -> None:
    assert relay_timeout_seconds({}, 17) == 17
    assert relay_timeout_seconds({}, 900) == 900
    assert relay_timeout_seconds({}, 5000) == 900
    assert relay_timeout_seconds({"duration": "10"}, 17) == 10 * 60 + 180


def test_daily_cap_can_shorten_the_relay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DAILY_CALL_MINUTES_CAP_ENV, "1")
    assert relay_timeout_seconds({"duration": "integral"}, 17) == 60
