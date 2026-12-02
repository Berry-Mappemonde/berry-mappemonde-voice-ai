"""Local film snapshots and public marine weather.

One run per GFS cycle (00, 06, 12, 18 UTC) writes four JSON files for the
voice plane. Film chapters come from data embedded in this package. Sea
state and wind come from the public Open-Meteo marine and forecast APIs
at the boat position. Longitude is folded with ``wrap_lon``. Speakable
strings go through ``expand_spoken_units``.

This worker does not call the expedition's own HTTP services.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import re
import sys
import tempfile
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx

from voice_ai.naviguide.longitude import wrap_lon
from voice_ai.naviguide.spoken_guard import expand_spoken_units
from voice_ai.worker.film_data import FILM_SOURCE, FILM_STYLE, chapters

USER_AGENT = "berry-mappemonde-voice-ai/0.1"
GFS_CYCLE_HOURS = 6
KMH_PER_KNOT = 1.852

MARINE_ENDPOINT = "https://marine-api.open-meteo.com/v1/marine"
FORECAST_ENDPOINT = "https://api.open-meteo.com/v1/forecast"

_MARINE_CURRENT = (
    "wave_height,wave_direction,wave_period,"
    "ocean_current_velocity,ocean_current_direction"
)
_FORECAST_CURRENT = (
    "wind_speed_10m,wind_direction_10m,wind_gusts_10m,pressure_msl,precipitation"
)

FILM_EN_NAME = "film_chapters.en.json"
FILM_FR_NAME = "film_chapters.fr.json"
SEA_STATE_NAME = "sea_state.json"
GRIB_SUMMARY_NAME = "grib_summary.json"
SNAPSHOT_NAMES = (FILM_EN_NAME, FILM_FR_NAME, SEA_STATE_NAME, GRIB_SUMMARY_NAME)

CYCLE_STATE_NAME = "gfs_cycle.json"
LOCK_NAME = ".snapshot.lock"

# Explicit on every request. Defaults would hide a hung read on the worker.
TIMEOUT = httpx.Timeout(connect=5.0, read=30.0, write=10.0, pool=5.0)

_ALLOWED_GET = {
    "marine-api.open-meteo.com": "/v1/marine",
    "api.open-meteo.com": "/v1/forecast",
}
_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|password|secret|authorization|bearer)\b\s*[=:]\s*\S+"
)
_TIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?Z?$")


class UpstreamViolation(RuntimeError):
    """A request this worker must never send."""


class PositionError(ValueError):
    """Boat latitude or longitude cannot be queried."""


@dataclass(frozen=True)
class SnapshotFileResult:
    """One snapshot file written by a run."""

    name: str
    stale: bool
    source: str


@dataclass(frozen=True)
class SnapshotRun:
    """Result of one worker invocation.

    ``status`` is ``fetched`` when this process performed the cycle's run, or
    ``skipped`` when that GFS cycle was already fetched. ``reason`` is
    ``cycle_already_fetched`` on a skip.
    """

    status: str
    naviguide_cycle: str
    fetched_at: str
    reason: str | None
    message: str
    files: tuple[SnapshotFileResult, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "message": self.message,
            "naviguide_cycle": self.naviguide_cycle,
            "cycle": self.naviguide_cycle,
            "fetched_at": self.fetched_at,
            "snapshots": [
                {"name": item.name, "stale": item.stale, "source": item.source}
                for item in self.files
            ],
        }


def assert_public_upstream(method: str, url: str) -> None:
    """Allow GET of the two Open-Meteo endpoints and nothing else.

    The URL is not repeated in the error. Userinfo and non-default ports
    are refused before a request can be sent.
    """

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.rstrip("/") or "/"
    allowed_path = _ALLOWED_GET.get(host)
    if (
        method.upper() != "GET"
        or parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or parsed.port is not None
        or allowed_path is None
        or path != allowed_path
    ):
        raise UpstreamViolation("upstream request refused")


def gfs_cycle_id(moment: datetime) -> str:
    """UTC start of the 6-hour GFS cycle that contains ``moment``."""

    return _utc_iso(gfs_cycle_start(moment))


def gfs_cycle_start(moment: datetime) -> datetime:
    current = _as_utc(moment)
    hour = (current.hour // GFS_CYCLE_HOURS) * GFS_CYCLE_HOURS
    return current.replace(hour=hour, minute=0, second=0, microsecond=0)


def normalize_position(latitude: float, longitude: float) -> tuple[float, float]:
    """Latitude unchanged, longitude folded with ``wrap_lon`` into [-180, 180]."""

    lat = float(latitude)
    lon = wrap_lon(float(longitude))
    if not math.isfinite(lat) or not math.isfinite(lon):
        raise PositionError("non-finite boat position")
    if not -90.0 <= lat <= 90.0:
        raise PositionError("latitude out of range")
    if not -180.0 <= lon <= 180.0:
        raise PositionError("longitude out of range")
    return lat, lon


def sea_spoken(
    height_m: float,
    period_s: float,
    direction_deg: float,
    speed_kmh: float,
    current_direction_deg: float,
) -> dict[str, str]:
    """Speakable sea state. ``nm`` is expanded before the text is stored."""

    knots = f"{float(speed_kmh) / KMH_PER_KNOT:.1f}"
    english = (
        f"Wave height {_figure(height_m)} metres, period {_figure(period_s)} seconds, "
        f"direction {_figure(direction_deg)} degrees. "
        f"Current {knots} nm per hour toward {_figure(current_direction_deg)} degrees."
    )
    french = (
        f"Hauteur de vague {_figure(height_m)} mètres, période {_figure(period_s)} secondes, "
        f"direction {_figure(direction_deg)} degrés. "
        f"Courant {knots} nm par heure vers {_figure(current_direction_deg)} degrés."
    )
    return {
        "en": expand_spoken_units(english, "en"),
        "fr": expand_spoken_units(french, "fr"),
    }


def wind_spoken(
    speed_kn: float,
    direction_deg: float,
    gusts_kn: float,
    pressure_hpa: float,
    precipitation_mm: float,
) -> dict[str, str]:
    """Speakable wind, pressure, and precipitation."""

    english = (
        f"Wind {_figure(speed_kn)} knots from {_figure(direction_deg)} degrees, "
        f"gusts {_figure(gusts_kn)} knots. "
        f"Pressure {_figure(pressure_hpa)} hPa. "
        f"Precipitation {_figure(precipitation_mm)} millimetres."
    )
    french = (
        f"Vent {_figure(speed_kn)} nœuds depuis {_figure(direction_deg)} degrés, "
        f"rafales {_figure(gusts_kn)} nœuds. "
        f"Pression {_figure(pressure_hpa)} hPa. "
        f"Précipitations {_figure(precipitation_mm)} millimètres."
    )
    return {
        "en": expand_spoken_units(english, "en"),
        "fr": expand_spoken_units(french, "fr"),
    }


def read_snapshot(directory: str | Path, name: str) -> dict[str, Any]:
    """Load one snapshot file. Local disk only."""

    if name not in SNAPSHOT_NAMES:
        raise ValueError(f"unknown snapshot {name}")
    path = Path(directory) / name
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise TypeError(f"{name} is not a snapshot object")
    return data


def read_snapshots(directory: str | Path) -> dict[str, dict[str, Any]]:
    """Load the four voice-plane snapshots. Local disk only."""

    return {name: read_snapshot(directory, name) for name in SNAPSHOT_NAMES}


def run_snapshot(
    *,
    snapshot_dir: str | Path,
    client: httpx.Client | None = None,
    now: datetime | Callable[[], datetime] | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> SnapshotRun:
    """Write one cycle, or skip when that cycle is already recorded.

    The cycle lock is held for the whole run so a second process cannot
    start the same cycle. A failed marine or forecast fetch keeps the
    previous payload and sets ``stale`` to true. The cycle is still
    consumed: the worker does not call the public APIs again until the
    next 6-hour cycle. Film files are built from embedded chapters.
    """

    directory = Path(snapshot_dir)
    moment = _resolve_now(now)
    cycle = gfs_cycle_id(moment)
    fetched_at = _utc_iso(moment)

    with _snapshot_lock(directory):
        state = _read_json(directory / CYCLE_STATE_NAME)
        if isinstance(state, dict) and state.get("naviguide_cycle") == cycle:
            previous = state.get("fetched_at")
            return SnapshotRun(
                status="skipped",
                naviguide_cycle=cycle,
                fetched_at=str(previous) if isinstance(previous, str) and previous else fetched_at,
                reason="cycle_already_fetched",
                message=f"skipped: GFS cycle {cycle} already fetched",
                files=(),
            )

        films = (
            _write_film(directory, "en", FILM_EN_NAME, cycle, fetched_at),
            _write_film(directory, "fr", FILM_FR_NAME, cycle, fetched_at),
        )
        position, position_error = _resolve_position(latitude, longitude)
        if position is None:
            missing = position_error or _position_error("boat position unavailable")
            sea = _write_failure(
                directory,
                SEA_STATE_NAME,
                source=MARINE_ENDPOINT,
                fetched_at=fetched_at,
                cycle=cycle,
                error=missing,
            )
            grib = _write_failure(
                directory,
                GRIB_SUMMARY_NAME,
                source=FORECAST_ENDPOINT,
                fetched_at=fetched_at,
                cycle=cycle,
                error=missing,
            )
        else:
            lat, lon = position
            own_client = client is None
            http = client if client is not None else _new_client()
            try:
                sea = _fetch_sea(http, directory, lat, lon, cycle, fetched_at)
                grib = _fetch_wind(http, directory, lat, lon, cycle, fetched_at)
            finally:
                if own_client:
                    http.close()
        files = (films[0], films[1], sea, grib)
        _atomic_write_json(
            directory,
            CYCLE_STATE_NAME,
            {
                "naviguide_cycle": cycle,
                "cycle": cycle,
                "fetched_at": fetched_at,
                "status": "fetched",
            },
        )

    stale = [item.name for item in files if item.stale]
    message = "fetched: " + ", ".join(stale) + " stale" if stale else "fetched"
    return SnapshotRun(
        status="fetched",
        naviguide_cycle=cycle,
        fetched_at=fetched_at,
        reason=None,
        message=message,
        files=files,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entry. Prints the run status as JSON. Does not print payloads."""

    parser = argparse.ArgumentParser(
        description=(
            "Write local film snapshots and fetch public marine weather "
            "for the current GFS cycle."
        )
    )
    parser.add_argument(
        "--snapshot-dir",
        default=None,
        help="Defaults to $SNAPSHOT_DIR or ./snapshots",
    )
    parser.add_argument("--latitude", type=float, default=None)
    parser.add_argument("--longitude", type=float, default=None)
    parser.add_argument(
        "--now",
        default=None,
        help="UTC ISO-8601 clock override for the GFS cycle gate",
    )
    args = parser.parse_args(argv)
    snapshot_dir = args.snapshot_dir or os.environ.get("SNAPSHOT_DIR") or "snapshots"
    latitude = args.latitude
    longitude = args.longitude
    if latitude is None:
        latitude = _env_float("BOAT_LATITUDE")
    if longitude is None:
        longitude = _env_float("BOAT_LONGITUDE")
    moment: datetime | None = None
    if args.now:
        moment = _parse_iso(args.now)
    try:
        result = run_snapshot(
            snapshot_dir=snapshot_dir,
            now=moment,
            latitude=latitude,
            longitude=longitude,
        )
    except (OSError, ValueError, httpx.HTTPError) as exc:
        sys.stderr.write(f"{exc.__class__.__name__}: snapshot run failed\n")
        return 1
    sys.stdout.write(json.dumps(result.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")
    return 0


def _new_client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False)


def _write_film(
    directory: Path,
    lang: str,
    name: str,
    cycle: str,
    fetched_at: str,
) -> SnapshotFileResult:
    source = f"{FILM_SOURCE}#{lang}"
    try:
        payload = _compact_film(lang)
    except ValueError as exc:
        return _write_failure(
            directory,
            name,
            source=source,
            fetched_at=fetched_at,
            cycle=cycle,
            error=_safe_error(f"film:{lang}", exc),
        )
    return _write_success(
        directory,
        name,
        source=source,
        fetched_at=fetched_at,
        cycle=cycle,
        payload=payload,
    )


def _compact_film(lang: str) -> dict[str, Any]:
    compact: list[dict[str, Any]] = []
    for row in chapters(lang):
        text = row.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        item: dict[str, Any] = {
            "id": row.get("id"),
            "tA": row.get("tA"),
            "tB": row.get("tB"),
            "text": expand_spoken_units(text, lang),
        }
        for key in ("fromName", "toName"):
            value = row.get(key)
            if isinstance(value, str):
                item[key] = expand_spoken_units(value, lang)
        compact.append(item)
    if not compact:
        raise ValueError("embedded film chapters are empty")
    return {"lang": lang, "style": FILM_STYLE, "chapters": compact}


def _fetch_sea(
    client: httpx.Client,
    directory: Path,
    latitude: float,
    longitude: float,
    cycle: str,
    fetched_at: str,
) -> SnapshotFileResult:
    source = _marine_url(latitude, longitude)
    try:
        body = _get_json(client, source)
        payload = _compact_sea(body, latitude, longitude)
    except UpstreamViolation:
        raise
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        return _write_failure(
            directory,
            SEA_STATE_NAME,
            source=source,
            fetched_at=fetched_at,
            cycle=cycle,
            error=_safe_error("sea_state", exc),
        )
    return _write_success(
        directory,
        SEA_STATE_NAME,
        source=source,
        fetched_at=fetched_at,
        cycle=cycle,
        payload=payload,
    )


def _fetch_wind(
    client: httpx.Client,
    directory: Path,
    latitude: float,
    longitude: float,
    cycle: str,
    fetched_at: str,
) -> SnapshotFileResult:
    source = _forecast_url(latitude, longitude)
    try:
        body = _get_json(client, source)
        payload = _compact_wind(body, latitude, longitude)
    except UpstreamViolation:
        raise
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        return _write_failure(
            directory,
            GRIB_SUMMARY_NAME,
            source=source,
            fetched_at=fetched_at,
            cycle=cycle,
            error=_safe_error("grib", exc),
        )
    return _write_success(
        directory,
        GRIB_SUMMARY_NAME,
        source=source,
        fetched_at=fetched_at,
        cycle=cycle,
        payload=payload,
    )


def _marine_url(latitude: float, longitude: float) -> str:
    return _endpoint(
        MARINE_ENDPOINT,
        {
            "latitude": _format_coord(latitude),
            "longitude": _format_coord(longitude),
            "current": _MARINE_CURRENT,
            "cell_selection": "sea",
            "timezone": "UTC",
        },
    )


def _forecast_url(latitude: float, longitude: float) -> str:
    return _endpoint(
        FORECAST_ENDPOINT,
        {
            "latitude": _format_coord(latitude),
            "longitude": _format_coord(longitude),
            "current": _FORECAST_CURRENT,
            "wind_speed_unit": "kn",
            "timezone": "UTC",
        },
    )


def _endpoint(endpoint: str, params: Mapping[str, str]) -> str:
    url = f"{endpoint}?{urlencode(params)}"
    assert_public_upstream("GET", url)
    return url


def _get_json(client: httpx.Client, url: str) -> dict[str, Any]:
    assert_public_upstream("GET", url)
    response = client.request(
        "GET",
        url,
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
        timeout=TIMEOUT,
        follow_redirects=False,
    )
    if response.status_code != 200:
        raise httpx.HTTPStatusError(
            f"HTTP {response.status_code}",
            request=response.request,
            response=response,
        )
    body = response.json()
    if not isinstance(body, dict):
        raise TypeError("upstream payload is not an object")
    return body


def _compact_sea(body: Mapping[str, Any], latitude: float, longitude: float) -> dict[str, Any]:
    current, units = _current_block(body)
    _expect_unit(units, "wave_height", "m")
    _expect_unit(units, "wave_direction", "°")
    _expect_unit(units, "wave_period", "s")
    _expect_unit(units, "ocean_current_velocity", "km/h")
    _expect_unit(units, "ocean_current_direction", "°")
    height = _number(current, "wave_height")
    period = _number(current, "wave_period")
    direction = _number(current, "wave_direction")
    speed = _number(current, "ocean_current_velocity")
    current_direction = _number(current, "ocean_current_direction")
    payload: dict[str, Any] = {
        "provider": "open-meteo-marine",
        "position": {"latitude": latitude, "longitude": longitude},
        "wave": {
            "height_m": height,
            "direction_deg": direction,
            "period_s": period,
        },
        "current": {
            "speed_kmh": speed,
            "speed_knots": round(speed / KMH_PER_KNOT, 1),
            "direction_deg": current_direction,
        },
        "spoken": sea_spoken(height, period, direction, speed, current_direction),
    }
    observed = _observed_time(current.get("time"))
    if observed is not None:
        payload["time"] = observed
    return payload


def _compact_wind(body: Mapping[str, Any], latitude: float, longitude: float) -> dict[str, Any]:
    current, units = _current_block(body)
    _expect_unit(units, "wind_speed_10m", "kn")
    _expect_unit(units, "wind_direction_10m", "°")
    _expect_unit(units, "wind_gusts_10m", "kn")
    _expect_unit(units, "pressure_msl", "hPa")
    _expect_unit(units, "precipitation", "mm")
    speed = _number(current, "wind_speed_10m")
    direction = _number(current, "wind_direction_10m")
    gusts = _number(current, "wind_gusts_10m")
    pressure = _number(current, "pressure_msl")
    rain = _number(current, "precipitation")
    payload: dict[str, Any] = {
        "provider": "open-meteo-forecast",
        "position": {"latitude": latitude, "longitude": longitude},
        "wind": {
            "speed_kn": speed,
            "direction_deg": direction,
            "gusts_kn": gusts,
        },
        "pressure_hpa": pressure,
        "precipitation_mm": rain,
        "spoken": wind_spoken(speed, direction, gusts, pressure, rain),
    }
    observed = _observed_time(current.get("time"))
    if observed is not None:
        payload["time"] = observed
    return payload


def _current_block(body: Mapping[str, Any]) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
    current = body.get("current")
    if not isinstance(current, dict):
        raise TypeError("upstream current block is not an object")
    if not current:
        raise ValueError("upstream current block is empty")
    units = body.get("current_units", {})
    if not isinstance(units, dict):
        raise TypeError("upstream units are not an object")
    return current, units


def _expect_unit(units: Mapping[str, Any], key: str, expected: str) -> None:
    raw = units.get(key)
    if raw is None:
        return
    if raw != expected:
        raise ValueError("unexpected upstream units")


def _number(current: Mapping[str, Any], key: str) -> float:
    if key not in current or current[key] is None:
        raise ValueError("upstream value missing")
    value = current[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("upstream value is not a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("upstream value is not a finite number")
    return number


def _observed_time(value: Any) -> str | None:
    if isinstance(value, str) and _TIME_RE.fullmatch(value):
        return value
    return None


def _figure(value: float) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return format(number, ".4f").rstrip("0").rstrip(".")


def _resolve_position(
    latitude: float | None,
    longitude: float | None,
) -> tuple[tuple[float, float] | None, dict[str, Any] | None]:
    if latitude is None or longitude is None:
        return None, _position_error("latitude and longitude are both required")
    try:
        return normalize_position(latitude, longitude), None
    except (TypeError, ValueError, PositionError) as exc:
        return None, _safe_error("position", exc)


def _position_error(message: str) -> dict[str, Any]:
    return {
        "where": "position",
        "type": "PositionError",
        "status_code": None,
        "message": message,
    }


def _write_success(
    directory: Path,
    name: str,
    *,
    source: str,
    fetched_at: str,
    cycle: str,
    payload: Any,
) -> SnapshotFileResult:
    _atomic_write_json(
        directory,
        name,
        _envelope(source, fetched_at, cycle, stale=False, payload=payload),
    )
    return SnapshotFileResult(name=name, stale=False, source=source)


def _write_failure(
    directory: Path,
    name: str,
    *,
    source: str,
    fetched_at: str,
    cycle: str,
    error: dict[str, Any],
) -> SnapshotFileResult:
    previous = _read_json(directory / name)
    if isinstance(previous, dict) and "payload" in previous:
        payload = previous.get("payload")
    else:
        payload = None
    if isinstance(previous, dict) and isinstance(previous.get("fetched_at"), str):
        error = {**error, "previous_fetched_at": previous["fetched_at"]}
    _atomic_write_json(
        directory,
        name,
        _envelope(
            source,
            fetched_at,
            cycle,
            stale=True,
            payload=payload,
            error=_public_error(error),
        ),
    )
    return SnapshotFileResult(name=name, stale=True, source=source)


def _envelope(
    source: str,
    fetched_at: str,
    cycle: str,
    *,
    stale: bool,
    payload: Any,
    error: dict[str, Any] | None = None,
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "source": source,
        "fetched_at": fetched_at,
        "naviguide_cycle": cycle,
        "cycle": cycle,
        "stale": stale,
        "payload": payload,
    }
    if error is not None:
        document["error"] = error
    return document


def _public_error(error: dict[str, Any]) -> dict[str, Any]:
    """Drop response bodies and anything that looks like a credential."""

    cleaned: dict[str, Any] = {}
    for key, value in error.items():
        if key in {"body", "headers", "response", "request", "content"}:
            continue
        if isinstance(value, str):
            cleaned[key] = _redact(value)[:300]
        elif isinstance(value, list):
            cleaned[key] = [
                _public_error(item) if isinstance(item, dict) else item for item in value
            ]
        elif isinstance(value, dict):
            cleaned[key] = _public_error(value)
        elif isinstance(value, (int, float, bool)) or value is None:
            cleaned[key] = value
    return cleaned


def _safe_error(where: str, exc: BaseException) -> dict[str, Any]:
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if isinstance(status, int):
        message = f"HTTP {status}"
    else:
        status = None
        message = _redact(str(exc)) or exc.__class__.__name__
    return {
        "where": where,
        "type": exc.__class__.__name__,
        "status_code": status,
        "message": message[:300],
    }


def _redact(text: str) -> str:
    return _SECRET_RE.sub(lambda match: f"{match.group(1)}=[redacted]", text)


def _format_coord(value: float) -> str:
    text = format(float(value), ".8f").rstrip("0").rstrip(".")
    if text in {"", "-", "-0"}:
        return "0"
    return text


def _atomic_write_json(directory: Path, name: str, document: dict[str, Any]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / name
    fd, tmp_name = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=directory)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(document, handle, ensure_ascii=False, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, destination)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


@contextmanager
def _snapshot_lock(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    lock_path = directory / LOCK_NAME
    with lock_path.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _resolve_now(now: datetime | Callable[[], datetime] | None) -> datetime:
    if now is None:
        current = datetime.now(UTC)
    elif callable(now):
        current = now()
    else:
        current = now
    return _as_utc(current)


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def _utc_iso(moment: datetime) -> str:
    return _as_utc(moment).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return _as_utc(datetime.fromisoformat(text))


def _env_float(name: str) -> float | None:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return None
    return float(raw.strip())


if __name__ == "__main__":
    raise SystemExit(main())
