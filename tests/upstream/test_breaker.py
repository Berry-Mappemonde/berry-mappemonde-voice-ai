"""Circuit breaker state and the backoff schedule."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from voice_ai.upstream.breaker import CircuitBreaker, CircuitBreakerConfig


class Clock:
    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment

    def advance(self, seconds: float) -> None:
        self.moment += timedelta(seconds=seconds)


def test_default_backoff_is_capped() -> None:
    config = CircuitBreakerConfig()
    assert config.failure_threshold == 3
    assert config.reset_seconds == 300
    assert config.max_attempts == 3
    assert config.backoff_seconds(0) == 1
    assert config.backoff_seconds(1) == 2
    assert config.backoff_seconds(2) == 4
    assert config.backoff_seconds(8) == 30


def test_breaker_opens_at_the_threshold_and_allows_one_probe() -> None:
    clock = Clock(datetime(2026, 12, 2, 7, 30, tzinfo=UTC))
    breaker = CircuitBreaker(
        CircuitBreakerConfig(failure_threshold=2, reset_seconds=60),
        now=clock,
    )
    assert breaker.blocking() is False
    assert breaker.permit() is True
    breaker.record_failure()
    assert breaker.state == "closed"
    assert breaker.permit() is True
    breaker.record_failure()
    assert breaker.state == "open"
    assert breaker.consecutive_failures == 2
    assert breaker.blocking() is True
    assert breaker.permit() is False

    clock.advance(59)
    assert breaker.permit() is False
    clock.advance(1)
    assert breaker.blocking() is False
    assert breaker.permit() is True
    assert breaker.state == "half_open"
    assert breaker.permit() is False

    breaker.record_success()
    assert breaker.state == "closed"
    assert breaker.consecutive_failures == 0
    assert breaker.permit() is True


def test_half_open_failure_opens_the_circuit_again() -> None:
    clock = Clock(datetime(2026, 12, 2, 7, 30, tzinfo=UTC))
    breaker = CircuitBreaker(
        CircuitBreakerConfig(failure_threshold=1, reset_seconds=30),
        now=clock,
    )
    assert breaker.permit() is True
    breaker.record_failure()
    assert breaker.state == "open"
    clock.advance(30)
    assert breaker.permit() is True
    breaker.record_failure()
    assert breaker.state == "open"
    assert breaker.permit() is False


def test_config_rejects_a_non_positive_threshold() -> None:
    with pytest.raises(ValueError):
        CircuitBreakerConfig(failure_threshold=0)
    with pytest.raises(ValueError):
        CircuitBreakerConfig().backoff_seconds(-1)
