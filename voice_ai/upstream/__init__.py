"""Public upstream marine and forecast snapshots.

Importing this package does not open a socket. Live HTTP is opt-in on
``OpenMeteoMarineAdapter.fetch_live`` and on ``python -m voice_ai.upstream
--fetch-live``.
"""

from voice_ai.upstream.adapter import (
    TIMEOUT,
    FetchResult,
    OfflineModeError,
    OpenMeteoMarineAdapter,
    StoreResult,
    UpstreamTimeout,
)
from voice_ai.upstream.allowlist import (
    ALLOWED_PATHS,
    FORBIDDEN_HOSTS,
    FORECAST_ENDPOINT,
    MARINE_ENDPOINT,
    UpstreamViolation,
    assert_allowed_url,
)
from voice_ai.upstream.breaker import CircuitBreaker, CircuitBreakerConfig
from voice_ai.upstream.cycle import GFS_CYCLE_HOURS, gfs_cycle_id
from voice_ai.upstream.geo import PositionError
from voice_ai.upstream.integrity import IntegrityReport, SnapshotIntegrityChecker
from voice_ai.upstream.units import PayloadError

__all__ = [
    "ALLOWED_PATHS",
    "FORBIDDEN_HOSTS",
    "FORECAST_ENDPOINT",
    "GFS_CYCLE_HOURS",
    "MARINE_ENDPOINT",
    "TIMEOUT",
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "FetchResult",
    "IntegrityReport",
    "OfflineModeError",
    "OpenMeteoMarineAdapter",
    "PayloadError",
    "PositionError",
    "SnapshotIntegrityChecker",
    "StoreResult",
    "UpstreamTimeout",
    "UpstreamViolation",
    "assert_allowed_url",
    "gfs_cycle_id",
]
