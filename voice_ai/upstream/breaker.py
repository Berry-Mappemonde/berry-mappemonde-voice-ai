"""In-process circuit breaker and backoff for one live upstream pass.

The durable six-hour budget is the GFS ledger on disk. This breaker only
stops a burst of retries inside a process. It is not persisted.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True, slots=True)
class CircuitBreakerConfig:
    """Retry and open-circuit settings for ``OpenMeteoMarineAdapter``."""

    failure_threshold: int = 3
    reset_seconds: float = 300.0
    backoff_base_seconds: float = 1.0
    backoff_factor: float = 2.0
    backoff_max_seconds: float = 30.0
    max_attempts: int = 3

    def __post_init__(self) -> None:
        _require(self.failure_threshold >= 1, "failure_threshold must be >= 1")
        _require(self.reset_seconds >= 0, "reset_seconds must be >= 0")
        _require(self.backoff_base_seconds >= 0, "backoff_base_seconds must be >= 0")
        _require(self.backoff_factor >= 1, "backoff_factor must be >= 1")
        _require(self.backoff_max_seconds >= 0, "backoff_max_seconds must be >= 0")
        _require(self.max_attempts >= 1, "max_attempts must be >= 1")
        for name in (
            "reset_seconds",
            "backoff_base_seconds",
            "backoff_factor",
            "backoff_max_seconds",
        ):
            if not math.isfinite(float(getattr(self, name))):
                raise ValueError(f"{name} must be finite")

    def backoff_seconds(self, index: int) -> float:
        """Wait after failure number ``index`` (0 is the first retry delay)."""

        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError("backoff index must be >= 0")
        delay = float(self.backoff_base_seconds) * (float(self.backoff_factor) ** index)
        if delay > self.backoff_max_seconds:
            return float(self.backoff_max_seconds)
        return delay


class CircuitBreaker:
    """Closed, open, then a single half-open probe after ``reset_seconds``."""

    def __init__(
        self,
        config: CircuitBreakerConfig | None = None,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config if config is not None else CircuitBreakerConfig()
        self._now = now if now is not None else _utc_now
        self.state = "closed"
        self.consecutive_failures = 0
        self.opened_at: datetime | None = None

    def blocking(self) -> bool:
        """True when a new attempt must not start. Does not change state."""

        if self.state == "closed":
            return False
        if self.state == "half_open":
            return True
        if self.opened_at is None:
            return True
        elapsed = (self._now() - self.opened_at).total_seconds()
        return elapsed < self.config.reset_seconds

    def permit(self) -> bool:
        """Allow one attempt. A half-open probe consumes the permit."""

        if self.state == "closed":
            return True
        if self.state == "half_open":
            return False
        if self.opened_at is None:
            return False
        elapsed = (self._now() - self.opened_at).total_seconds()
        if elapsed < self.config.reset_seconds:
            return False
        self.state = "half_open"
        return True

    def record_success(self) -> None:
        self.state = "closed"
        self.consecutive_failures = 0
        self.opened_at = None

    def record_failure(self) -> None:
        self.consecutive_failures += 1
        if self.state == "half_open" or self.consecutive_failures >= self.config.failure_threshold:
            self.state = "open"
            self.opened_at = self._now()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _utc_now() -> datetime:
    return datetime.now(UTC)
