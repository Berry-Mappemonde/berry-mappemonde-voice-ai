"""Open-Meteo marine and forecast adapter.

Parsing and storing recorded JSON never opens a socket. A live GET exists
only on :meth:`OpenMeteoMarineAdapter.fetch_live` when ``allow_network`` is
true and the caller passes a client. This module does not construct one.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from voice_ai.upstream.allowlist import (
    FORECAST_ENDPOINT,
    MARINE_ENDPOINT,
    UpstreamViolation,
    assert_allowed_url,
)
from voice_ai.upstream.breaker import CircuitBreaker, CircuitBreakerConfig
from voice_ai.upstream.cycle import (
    CYCLE_STATE_NAME,
    cycle_record,
    gfs_cycle_id,
    read_cycle_id,
)
from voice_ai.upstream.disk import atomic_write_json, read_json, snapshot_lock
from voice_ai.upstream.geo import format_coord, normalize_position
from voice_ai.upstream.parse import parse_forecast_payload, parse_marine_payload
from voice_ai.upstream.schema import (
    GRIB_SUMMARY_NAME,
    SEA_STATE_NAME,
    USER_AGENT,
    envelope,
)
from voice_ai.upstream.units import PayloadError, format_utc, parse_strict_utc, resolve_now

MARINE_CURRENT = (
    "wave_height,wave_direction,wave_period,"
    "ocean_current_velocity,ocean_current_direction"
)
FORECAST_CURRENT = (
    "wind_speed_10m,wind_direction_10m,wind_gusts_10m,pressure_msl,precipitation"
)

_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|password|secret|authorization|bearer)\b\s*[=:]\s*\S+"
)
_DROP_ERROR_KEYS = frozenset({"body", "headers", "response", "request", "content"})


class OfflineModeError(RuntimeError):
    """Live fetch was requested without the explicit opt-in."""


class FetchError(RuntimeError):
    """A public upstream read failed. The message is safe to store."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class UpstreamTimeout:
    """Timeouts applied by the opt-in CLI client. Values are seconds."""

    connect: float = 5.0
    read: float = 30.0
    write: float = 10.0
    pool: float = 5.0


TIMEOUT = UpstreamTimeout()


@dataclass(frozen=True, slots=True)
class StoreResult:
    """Result of writing recorded payloads. ``wrote`` is false when the cycle was already stored."""

    status: str
    reason: str | None
    cycle: str
    fetched_at: str
    wrote: bool


@dataclass(frozen=True, slots=True)
class FetchResult:
    """Result of one live pass. ``network_calls`` counts client requests, not DNS lookups."""

    status: str
    reason: str | None
    cycle: str
    fetched_at: str
    network_calls: int


class OpenMeteoMarineAdapter:
    """Parse Open-Meteo marine and forecast JSON into the snapshot schema.

    The class name covers both public products: marine becomes ``sea_state``
    and the forecast (wind, pressure, precipitation) becomes ``grib``.
    """

    def __init__(self, breaker: CircuitBreaker | None = None) -> None:
        self.breaker = breaker if breaker is not None else CircuitBreaker(CircuitBreakerConfig())
        self._network_calls = 0

    def marine_url(self, latitude: float, longitude: float) -> str:
        lat, lon = normalize_position(latitude, longitude)
        return _endpoint(
            MARINE_ENDPOINT,
            [
                ("latitude", format_coord(lat)),
                ("longitude", format_coord(lon)),
                ("current", MARINE_CURRENT),
                ("cell_selection", "sea"),
                ("timezone", "UTC"),
            ],
        )

    def forecast_url(self, latitude: float, longitude: float) -> str:
        lat, lon = normalize_position(latitude, longitude)
        return _endpoint(
            FORECAST_ENDPOINT,
            [
                ("latitude", format_coord(lat)),
                ("longitude", format_coord(lon)),
                ("current", FORECAST_CURRENT),
                ("wind_speed_unit", "kn"),
                ("timezone", "UTC"),
            ],
        )

    def parse_marine(
        self,
        body: Mapping[str, Any],
        *,
        latitude: float,
        longitude: float,
    ) -> dict[str, Any]:
        return parse_marine_payload(body, latitude=latitude, longitude=longitude)

    def parse_forecast(
        self,
        body: Mapping[str, Any],
        *,
        latitude: float,
        longitude: float,
    ) -> dict[str, Any]:
        return parse_forecast_payload(body, latitude=latitude, longitude=longitude)

    def build(
        self,
        marine_body: Mapping[str, Any],
        forecast_body: Mapping[str, Any],
        *,
        latitude: float,
        longitude: float,
        now: datetime | str | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Return both snapshot documents. No disk and no network."""

        moment = resolve_now(now)
        cycle = gfs_cycle_id(moment)
        fetched_at = format_utc(moment)
        lat, lon = normalize_position(latitude, longitude)
        sea = envelope(
            source=self.marine_url(lat, lon),
            fetched_at=fetched_at,
            cycle=cycle,
            payload=self.parse_marine(marine_body, latitude=lat, longitude=lon),
            stale=False,
        )
        grib = envelope(
            source=self.forecast_url(lat, lon),
            fetched_at=fetched_at,
            cycle=cycle,
            payload=self.parse_forecast(forecast_body, latitude=lat, longitude=lon),
            stale=False,
        )
        return {SEA_STATE_NAME: sea, GRIB_SUMMARY_NAME: grib}

    def store(
        self,
        directory: str | Path,
        marine_body: Mapping[str, Any],
        forecast_body: Mapping[str, Any],
        *,
        latitude: float,
        longitude: float,
        now: datetime | str | None = None,
    ) -> StoreResult:
        """Write both files unless this GFS cycle is already recorded.

        A second call in the same cycle does not rewrite the files. Parsing
        happens before the lock so a bad payload does not create a directory.
        """

        moment = resolve_now(now)
        documents = self.build(
            marine_body,
            forecast_body,
            latitude=latitude,
            longitude=longitude,
            now=moment,
        )
        cycle = gfs_cycle_id(moment)
        fetched_at = format_utc(moment)
        path = Path(directory)
        with snapshot_lock(path):
            if read_cycle_id(path) == cycle:
                return StoreResult(
                    status="skipped",
                    reason="cycle_already_fetched",
                    cycle=cycle,
                    fetched_at=_ledger_stamp(path, fetched_at),
                    wrote=False,
                )
            atomic_write_json(path, SEA_STATE_NAME, documents[SEA_STATE_NAME])
            atomic_write_json(path, GRIB_SUMMARY_NAME, documents[GRIB_SUMMARY_NAME])
            atomic_write_json(path, CYCLE_STATE_NAME, cycle_record(cycle, fetched_at))
        return StoreResult(
            status="stored",
            reason=None,
            cycle=cycle,
            fetched_at=fetched_at,
            wrote=True,
        )

    def fetch_live(
        self,
        directory: str | Path,
        *,
        latitude: float,
        longitude: float,
        now: datetime | str | None = None,
        client: Any = None,
        allow_network: bool = False,
        sleeper: Callable[[float], None] | None = None,
    ) -> FetchResult:
        """One live pass for this cycle, or no request at all.

        ``allow_network`` defaults to false. The default raises
        ``OfflineModeError`` before the client is used. The CLI is the only
        caller that sets it, and only behind ``--fetch-live``.
        """

        if not allow_network:
            raise OfflineModeError("live fetch is opt-in")
        if client is None:
            raise OfflineModeError("live fetch requires an explicit client")
        moment = resolve_now(now)
        cycle = gfs_cycle_id(moment)
        fetched_at = format_utc(moment)
        lat, lon = normalize_position(latitude, longitude)
        path = Path(directory)
        if path.is_dir() and read_cycle_id(path) == cycle:
            return FetchResult(
                status="skipped",
                reason="cycle_already_fetched",
                cycle=cycle,
                fetched_at=_ledger_stamp(path, fetched_at),
                network_calls=0,
            )
        if self.breaker.blocking():
            return FetchResult(
                status="blocked",
                reason="circuit_open",
                cycle=cycle,
                fetched_at=fetched_at,
                network_calls=0,
            )
        pause = sleeper if sleeper is not None else _sleep
        marine_url = self.marine_url(lat, lon)
        forecast_url = self.forecast_url(lat, lon)
        self._network_calls = 0
        with snapshot_lock(path):
            if read_cycle_id(path) == cycle:
                return FetchResult(
                    status="skipped",
                    reason="cycle_already_fetched",
                    cycle=cycle,
                    fetched_at=_ledger_stamp(path, fetched_at),
                    network_calls=0,
                )
            sea_body, sea_error = self._fetch_one(client, marine_url, pause, where="sea_state")
            grib_body, grib_error = self._fetch_one(client, forecast_url, pause, where="grib")
            sea_payload, sea_stale, sea_public = _payload_or_failure(
                path,
                SEA_STATE_NAME,
                sea_body,
                sea_error,
                lat,
                lon,
                marine=True,
            )
            grib_payload, grib_stale, grib_public = _payload_or_failure(
                path,
                GRIB_SUMMARY_NAME,
                grib_body,
                grib_error,
                lat,
                lon,
                marine=False,
            )
            _write_endpoint(
                path,
                SEA_STATE_NAME,
                source=marine_url,
                fetched_at=fetched_at,
                cycle=cycle,
                payload=sea_payload,
                stale=sea_stale,
                error=sea_public,
            )
            _write_endpoint(
                path,
                GRIB_SUMMARY_NAME,
                source=forecast_url,
                fetched_at=fetched_at,
                cycle=cycle,
                payload=grib_payload,
                stale=grib_stale,
                error=grib_public,
            )
            atomic_write_json(path, CYCLE_STATE_NAME, cycle_record(cycle, fetched_at))
        failed = sea_stale or grib_stale
        return FetchResult(
            status="failed" if failed else "stored",
            reason="upstream_failed" if failed else None,
            cycle=cycle,
            fetched_at=fetched_at,
            network_calls=self._network_calls,
        )

    def _fetch_one(
        self,
        client: Any,
        url: str,
        sleeper: Callable[[float], None],
        *,
        where: str,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        assert_allowed_url("GET", url)
        last_error: dict[str, Any] | None = None
        attempts = self.breaker.config.max_attempts
        for attempt in range(attempts):
            if not self.breaker.permit():
                return None, _circuit_error(where)
            try:
                body = self._request_json(client, url)
            except FetchError as exc:
                self.breaker.record_failure()
                last_error = _fetch_error(where, exc)
                if attempt + 1 >= attempts or self.breaker.state == "open":
                    break
                sleeper(self.breaker.config.backoff_seconds(attempt))
                continue
            except PayloadError as exc:
                self.breaker.record_failure()
                return None, _public_error(
                    {
                        "where": where,
                        "type": "PayloadError",
                        "status_code": None,
                        "message": str(exc)[:300],
                    }
                )
            else:
                self.breaker.record_success()
                return body, None
        if last_error is None:
            return None, _circuit_error(where)
        return None, last_error

    def _request_json(self, client: Any, url: str) -> dict[str, Any]:
        assert_allowed_url("GET", url)
        self._network_calls += 1
        try:
            response = client.request(
                "GET",
                url,
                headers={"Accept": "application/json", "User-Agent": USER_AGENT},
                follow_redirects=False,
            )
        except UpstreamViolation:
            raise
        except Exception as exc:
            if isinstance(exc, (AssertionError, PayloadError, FetchError, OfflineModeError)):
                raise
            raise FetchError("upstream request failed") from None
        status = getattr(response, "status_code", None)
        if status != 200:
            code = status if isinstance(status, int) else None
            message = f"HTTP {code}" if code is not None else "upstream request failed"
            raise FetchError(message, status_code=code)
        _reject_huge(response)
        try:
            body = response.json()
        except AssertionError:
            raise
        except Exception:  # noqa: BLE001 - response text must not escape the adapter
            raise PayloadError("upstream payload is not an object") from None
        if not isinstance(body, dict):
            raise PayloadError("upstream payload is not an object")
        return body


def _endpoint(endpoint: str, params: list[tuple[str, str]]) -> str:
    url = f"{endpoint}?{urlencode(params)}"
    assert_allowed_url("GET", url)
    return url


def _sleep(seconds: float) -> None:
    import time

    time.sleep(seconds)


def _ledger_stamp(directory: Path, fallback: str) -> str:
    document = read_json(directory / CYCLE_STATE_NAME)
    if isinstance(document, dict) and isinstance(document.get("fetched_at"), str):
        return document["fetched_at"]
    return fallback


def _payload_or_failure(
    directory: Path,
    name: str,
    body: dict[str, Any] | None,
    error: dict[str, Any] | None,
    latitude: float,
    longitude: float,
    *,
    marine: bool,
) -> tuple[Any, bool, dict[str, Any] | None]:
    if error is None and body is not None:
        try:
            if marine:
                payload = parse_marine_payload(body, latitude=latitude, longitude=longitude)
            else:
                payload = parse_forecast_payload(body, latitude=latitude, longitude=longitude)
        except PayloadError as exc:
            error = {
                "where": "sea_state" if marine else "grib",
                "type": "PayloadError",
                "status_code": None,
                "message": str(exc)[:300],
            }
        else:
            return payload, False, None
    previous, previous_fetched = _previous(directory, name)
    public = dict(error) if error is not None else _fetch_error(name, FetchError("upstream request failed"))
    if previous_fetched is not None:
        public = {**public, "previous_fetched_at": previous_fetched}
    return previous, True, _public_error(public)


def _previous(directory: Path, name: str) -> tuple[Any, str | None]:
    document = read_json(directory / name)
    if not isinstance(document, dict):
        return None, None
    payload = document.get("payload")
    if not isinstance(payload, dict):
        payload = None
    fetched = document.get("fetched_at")
    if not isinstance(fetched, str):
        return payload, None
    try:
        parse_strict_utc(fetched)
    except ValueError:
        return payload, None
    return payload, fetched


def _write_endpoint(
    directory: Path,
    name: str,
    *,
    source: str,
    fetched_at: str,
    cycle: str,
    payload: Any,
    stale: bool,
    error: dict[str, Any] | None,
) -> None:
    atomic_write_json(
        directory,
        name,
        envelope(
            source=source,
            fetched_at=fetched_at,
            cycle=cycle,
            payload=payload,
            stale=stale,
            error=error,
        ),
    )


def _circuit_error(where: str) -> dict[str, Any]:
    return _public_error(
        {
            "where": where,
            "type": "CircuitOpen",
            "status_code": None,
            "message": "circuit open",
        }
    )


def _fetch_error(where: str, exc: FetchError) -> dict[str, Any]:
    return _public_error(
        {
            "where": where,
            "type": "FetchError",
            "status_code": exc.status_code,
            "message": str(exc)[:300],
        }
    )


def _public_error(error: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in error.items():
        if key in _DROP_ERROR_KEYS:
            continue
        if isinstance(value, str):
            cleaned[key] = _SECRET_RE.sub(lambda match: f"{match.group(1)}=[redacted]", value)[:300]
        elif isinstance(value, (int, float, bool)) or value is None:
            cleaned[key] = value
    return cleaned


def _reject_huge(response: Any) -> None:
    headers = getattr(response, "headers", None)
    if headers is None or not hasattr(headers, "get"):
        return
    raw = headers.get("content-length")
    if isinstance(raw, str) and raw.isdigit() and int(raw) > 1_000_000:
        raise FetchError("upstream payload is too large")
