"""Read-only NAVIGUIDE snapshot worker.

One run per GFS cycle (00, 06, 12, 18 UTC) fetches public data and writes
compact JSON for the voice plane. The call path never reaches NAVIGUIDE.

Allowed calls, and nothing else:

* ``GET /voyage/official/film`` (``style=written``, then ``style=raw`` if that
  response is an error or has no chapter text)
* ``GET /voyage/official/at`` when the caller did not pass a boat position
* ``GET /voyage/official/grib`` at the boat position
* ``POST /wave`` and ``POST /current`` with a position body

``POST /voyage/official/film`` and every admin route are refused before the
request is sent. Longitudes on those queries go through
``voice_ai.naviguide.longitude.wrap_lon`` (the public [-180, 180] fold).
Speakable strings go through ``expand_spoken_units``.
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
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse, urlunparse

import httpx

from voice_ai.naviguide.longitude import wrap_lon
from voice_ai.naviguide.spoken_guard import expand_spoken_units

DEFAULT_BASE_URL = "https://naviguide.fr"
USER_AGENT = "berry-mappemonde-voice-ai/0.1"
FILM_SECONDS = 150
GFS_CYCLE_HOURS = 6

FILM_PATH = "/voyage/official/film"
POSITION_PATH = "/voyage/official/at"
GRIB_PATH = "/voyage/official/grib"
WAVE_PATH = "/wave"
CURRENT_PATH = "/current"

FILM_EN_NAME = "film_chapters.en.json"
FILM_FR_NAME = "film_chapters.fr.json"
SEA_STATE_NAME = "sea_state.json"
GRIB_SUMMARY_NAME = "grib_summary.json"
SNAPSHOT_NAMES = (FILM_EN_NAME, FILM_FR_NAME, SEA_STATE_NAME, GRIB_SUMMARY_NAME)

CYCLE_STATE_NAME = "gfs_cycle.json"
LOCK_NAME = ".snapshot.lock"

# Explicit on every request. Defaults would hide a hung read on the worker.
TIMEOUT = httpx.Timeout(connect=5.0, read=30.0, write=10.0, pool=5.0)

_ALLOWED_GET = frozenset({FILM_PATH, POSITION_PATH, GRIB_PATH})
_ALLOWED_POST = frozenset({WAVE_PATH, CURRENT_PATH})
_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|password|secret|authorization|bearer)\b\s*[=:]\s*\S+"
)

_WAVE_FIELDS = (
    "significant_wave_height_m",
    "mean_wave_period",
    "mean_wave_direction",
    "note",
    "source",
    "timestamp",
    "simulation",
)
_CURRENT_FIELDS = (
    "speed_ms",
    "speed_knots",
    "speed_kmh",
    "direction_deg",
    "note",
    "source",
    "timestamp",
    "simulation",
)
_WIND_FIELDS = (
    "windKnots",
    "dirFromDeg",
    "model",
    "summary",
    "pressHpa",
    "rainMm",
    "hs",
    "waveModel",
    "currentModel",
)


class ReadOnlyViolation(RuntimeError):
    """A request the snapshot worker must never send."""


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
            "fetched_at": self.fetched_at,
            "snapshots": [
                {"name": item.name, "stale": item.stale, "source": item.source}
                for item in self.files
            ],
        }


def assert_read_only(method: str, path: str) -> None:
    """Refuse anything other than the public read-only snapshot calls.

    ``POST /voyage/official/film`` writes a film and is never sent. Admin
    routes are never sent.
    """

    method_name = method.upper()
    normalized = _normalize_path(path)
    if "admin" in normalized.lower():
        raise ReadOnlyViolation(f"admin route refused: {method_name} {normalized}")
    if method_name == "GET" and normalized in _ALLOWED_GET:
        return
    if method_name == "POST" and normalized in _ALLOWED_POST:
        return
    if method_name == "POST" and normalized == FILM_PATH:
        raise ReadOnlyViolation("POST /voyage/official/film is refused")
    raise ReadOnlyViolation(f"{method_name} {normalized} is refused")


def gfs_cycle_id(moment: datetime) -> str:
    """UTC start of the 6-hour GFS cycle that contains ``moment``."""

    start = gfs_cycle_start(moment)
    return _utc_iso(start)


def gfs_cycle_start(moment: datetime) -> datetime:
    current = _as_utc(moment)
    hour = (current.hour // GFS_CYCLE_HOURS) * GFS_CYCLE_HOURS
    return current.replace(hour=hour, minute=0, second=0, microsecond=0)


def normalize_base_url(url: str) -> str:
    """Origin only. Userinfo and query strings are dropped and never sent."""

    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("NAVIGUIDE_BASE_URL must be an absolute http(s) URL")
    host = parsed.hostname
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    return urlunparse((parsed.scheme, netloc, "", "", "", ""))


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
    base_url: str | None = None,
    client: httpx.Client | None = None,
    now: datetime | Callable[[], datetime] | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> SnapshotRun:
    """Fetch one cycle, or skip when that cycle is already recorded.

    The cycle lock is held for the whole fetch so a second process cannot
    start the same run. A failed endpoint keeps the previous payload and
    sets ``stale`` to true. The cycle is still consumed: the worker does
    not call NAVIGUIDE again until the next 6-hour cycle.
    """

    directory = Path(snapshot_dir)
    moment = _resolve_now(now)
    cycle = gfs_cycle_id(moment)
    fetched_at = _utc_iso(moment)
    configured = base_url or os.environ.get("NAVIGUIDE_BASE_URL") or DEFAULT_BASE_URL
    origin = normalize_base_url(configured)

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

        own_client = client is None
        http = client if client is not None else _new_client()
        try:
            reader = _NaviguideReader(http, origin)
            written = (
                _fetch_film(reader, directory, "en", FILM_EN_NAME, cycle, fetched_at),
                _fetch_film(reader, directory, "fr", FILM_FR_NAME, cycle, fetched_at),
            )
            position, position_error = _resolve_position(
                reader, fetched_at, latitude, longitude
            )
            if position is None:
                sea = _write_failure(
                    directory,
                    SEA_STATE_NAME,
                    source=f"{origin}{WAVE_PATH}, {origin}{CURRENT_PATH}",
                    fetched_at=fetched_at,
                    cycle=cycle,
                    error=position_error
                    or {
                        "where": "position",
                        "type": "EmptyPayload",
                        "status_code": None,
                        "message": "boat position unavailable",
                    },
                )
                grib = _write_failure(
                    directory,
                    GRIB_SUMMARY_NAME,
                    source=f"{origin}{GRIB_PATH}",
                    fetched_at=fetched_at,
                    cycle=cycle,
                    error=position_error
                    or {
                        "where": "position",
                        "type": "EmptyPayload",
                        "status_code": None,
                        "message": "boat position unavailable",
                    },
                )
            else:
                lat, lon = position
                grib = _fetch_grib(reader, directory, lat, lon, cycle, fetched_at)
                sea = _fetch_sea(reader, directory, lat, lon, cycle, fetched_at)
            files = (written[0], written[1], sea, grib)
            _atomic_write_json(
                directory,
                CYCLE_STATE_NAME,
                {
                    "naviguide_cycle": cycle,
                    "fetched_at": fetched_at,
                    "status": "fetched",
                },
            )
        finally:
            if own_client:
                http.close()

    stale = [item.name for item in files if item.stale]
    if stale:
        message = "fetched: " + ", ".join(stale) + " stale"
    else:
        message = "fetched"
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
        description="Fetch one read-only NAVIGUIDE snapshot for the current GFS cycle."
    )
    parser.add_argument(
        "--snapshot-dir",
        default=None,
        help="Defaults to $SNAPSHOT_DIR or ./snapshots",
    )
    parser.add_argument("--base-url", default=None, help="Defaults to $NAVIGUIDE_BASE_URL")
    parser.add_argument("--latitude", type=float, default=None)
    parser.add_argument("--longitude", type=float, default=None)
    parser.add_argument(
        "--now",
        default=None,
        help="UTC ISO-8601 clock override for the GFS cycle gate",
    )
    args = parser.parse_args(argv)
    snapshot_dir = args.snapshot_dir or os.environ.get("SNAPSHOT_DIR") or "snapshots"
    base_url = args.base_url or os.environ.get("NAVIGUIDE_BASE_URL") or DEFAULT_BASE_URL
    moment: datetime | None = None
    if args.now:
        moment = _parse_iso(args.now)
    try:
        result = run_snapshot(
            snapshot_dir=snapshot_dir,
            base_url=base_url,
            now=moment,
            latitude=args.latitude,
            longitude=args.longitude,
        )
    except (OSError, ValueError, httpx.HTTPError) as exc:
        sys.stderr.write(f"{exc.__class__.__name__}: snapshot run failed\n")
        return 1
    sys.stdout.write(json.dumps(result.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")
    return 0


class _NaviguideReader:
    def __init__(self, client: httpx.Client, base_url: str) -> None:
        self._client = client
        self.base_url = base_url

    def get_json(self, path: str, params: dict[str, Any]) -> Any:
        response = self._send("GET", path, params=params)
        response.raise_for_status()
        return response.json()

    def post_json(self, path: str, payload: dict[str, Any]) -> Any:
        if path not in _ALLOWED_POST:
            raise ReadOnlyViolation(f"POST {path} is refused")
        response = self._send("POST", path, json=payload)
        response.raise_for_status()
        return response.json()

    def open(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return self._send(method, path, **kwargs)

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        assert_read_only(method, path)
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        return self._client.request(
            method,
            f"{self.base_url}{path}",
            headers=headers,
            timeout=TIMEOUT,
            follow_redirects=False,
            **kwargs,
        )


def _new_client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False)


def _fetch_film(
    reader: _NaviguideReader,
    directory: Path,
    lang: str,
    name: str,
    cycle: str,
    fetched_at: str,
) -> SnapshotFileResult:
    attempts: list[dict[str, Any]] = []
    for style in ("written", "raw"):
        params = {"lang": lang, "seconds": str(FILM_SECONDS), "style": style}
        try:
            response = reader.open("GET", FILM_PATH, params=params)
        except ReadOnlyViolation:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            attempts.append(_safe_error(f"film:{lang}:{style}", exc))
            continue
        if response.status_code >= 400:
            attempts.append(
                {
                    "where": f"film:{lang}:{style}",
                    "type": "HTTPStatusError",
                    "status_code": response.status_code,
                    "message": f"HTTP {response.status_code}",
                }
            )
            continue
        try:
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            attempts.append(_safe_error(f"film:{lang}:{style}", exc))
            continue
        if _film_usable(body):
            return _write_success(
                directory,
                name,
                source=_url(reader.base_url, FILM_PATH, params),
                fetched_at=fetched_at,
                cycle=cycle,
                payload=_compact_film(body, lang, style),
            )
        attempts.append(
            {
                "where": f"film:{lang}:{style}",
                "type": "EmptyPayload",
                "status_code": response.status_code,
                "message": "film chapters empty",
            }
        )
    return _write_failure(
        directory,
        name,
        source=_url(
            reader.base_url,
            FILM_PATH,
            {"lang": lang, "seconds": str(FILM_SECONDS), "style": "written"},
        ),
        fetched_at=fetched_at,
        cycle=cycle,
        error={
            "where": f"film:{lang}",
            "type": "FilmFetchFailed",
            "status_code": None,
            "message": "written and raw film fetches failed",
            "attempts": attempts,
        },
    )


def _fetch_grib(
    reader: _NaviguideReader,
    directory: Path,
    latitude: float,
    longitude: float,
    cycle: str,
    fetched_at: str,
) -> SnapshotFileResult:
    params = {
        "lat": _format_coord(latitude),
        "lon": _format_coord(longitude),
        "t": fetched_at,
    }
    source = _url(reader.base_url, GRIB_PATH, params)
    try:
        body = reader.get_json(GRIB_PATH, params)
    except ReadOnlyViolation:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        return _write_failure(
            directory,
            GRIB_SUMMARY_NAME,
            source=source,
            fetched_at=fetched_at,
            cycle=cycle,
            error=_safe_error("grib", exc),
        )
    if not isinstance(body, dict) or not body:
        return _write_failure(
            directory,
            GRIB_SUMMARY_NAME,
            source=source,
            fetched_at=fetched_at,
            cycle=cycle,
            error={
                "where": "grib",
                "type": "EmptyPayload",
                "status_code": None,
                "message": "grib payload empty",
            },
        )
    return _write_success(
        directory,
        GRIB_SUMMARY_NAME,
        source=source,
        fetched_at=fetched_at,
        cycle=cycle,
        payload=_compact_grib(body, latitude, longitude),
    )


def _fetch_sea(
    reader: _NaviguideReader,
    directory: Path,
    latitude: float,
    longitude: float,
    cycle: str,
    fetched_at: str,
) -> SnapshotFileResult:
    source = f"{reader.base_url}{WAVE_PATH}, {reader.base_url}{CURRENT_PATH}"
    body = _position_body(latitude, longitude)
    errors: list[dict[str, Any]] = []
    wave: Any = None
    current: Any = None
    for path, slot in ((WAVE_PATH, "wave"), (CURRENT_PATH, "current")):
        try:
            payload = reader.post_json(path, body)
        except ReadOnlyViolation:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            errors.append(_safe_error(slot, exc))
            continue
        if not isinstance(payload, dict) or not payload:
            errors.append(
                {
                    "where": slot,
                    "type": "EmptyPayload",
                    "status_code": None,
                    "message": f"{slot} payload empty",
                }
            )
            continue
        if slot == "wave":
            wave = payload
        else:
            current = payload
    if errors or wave is None or current is None:
        return _write_failure(
            directory,
            SEA_STATE_NAME,
            source=source,
            fetched_at=fetched_at,
            cycle=cycle,
            error={
                "where": "sea_state",
                "type": "SeaStateFetchFailed",
                "status_code": None,
                "message": "wave or current fetch failed",
                "attempts": errors,
            },
        )
    return _write_success(
        directory,
        SEA_STATE_NAME,
        source=source,
        fetched_at=fetched_at,
        cycle=cycle,
        payload=_compact_sea(wave, current, latitude, longitude),
    )


def _resolve_position(
    reader: _NaviguideReader,
    fetched_at: str,
    latitude: float | None,
    longitude: float | None,
) -> tuple[tuple[float, float] | None, dict[str, Any] | None]:
    if latitude is not None or longitude is not None:
        if latitude is None or longitude is None:
            return None, {
                "where": "position",
                "type": "PositionError",
                "status_code": None,
                "message": "latitude and longitude are both required",
            }
        try:
            return normalize_position(latitude, longitude), None
        except (TypeError, ValueError, PositionError) as exc:
            return None, _safe_error("position", exc)
    try:
        body = reader.get_json(POSITION_PATH, {"t": fetched_at})
    except ReadOnlyViolation:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        return None, _safe_error("position", exc)
    found = _extract_position(body)
    if found is None:
        return None, {
            "where": "position",
            "type": "EmptyPayload",
            "status_code": None,
            "message": "boat position unavailable",
        }
    return found, None


def _extract_position(body: Any) -> tuple[float, float] | None:
    if not isinstance(body, dict):
        return None
    candidates = [body]
    for key in ("position", "around", "sample"):
        nested = body.get(key)
        if isinstance(nested, dict):
            candidates.append(nested)
    for item in candidates:
        lat = item.get("lat", item.get("latitude"))
        lon = item.get("lon", item.get("longitude"))
        if lat is None or lon is None:
            continue
        try:
            return normalize_position(lat, lon)
        except (TypeError, ValueError, PositionError):
            return None
    return None


def _compact_film(body: dict[str, Any], lang: str, style: str) -> dict[str, Any]:
    chapters: list[dict[str, Any]] = []
    for chapter in body.get("chapters") or []:
        if not isinstance(chapter, dict):
            continue
        text = chapter.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        item: dict[str, Any] = {
            "id": chapter.get("id"),
            "tA": chapter.get("tA"),
            "tB": chapter.get("tB"),
            "text": expand_spoken_units(text, lang),
        }
        for key in ("fromName", "toName"):
            value = chapter.get(key)
            if isinstance(value, str):
                item[key] = expand_spoken_units(value, lang)
        chapters.append(item)
    return {"lang": lang, "style": style, "seconds": FILM_SECONDS, "chapters": chapters}


def _compact_sea(
    wave: dict[str, Any],
    current: dict[str, Any],
    latitude: float,
    longitude: float,
) -> dict[str, Any]:
    payload = {
        "position": {"latitude": latitude, "longitude": longitude},
        "wave": _select(wave, _WAVE_FIELDS),
        "current": _select(current, _CURRENT_FIELDS),
    }
    return _with_spoken(payload)


def _compact_grib(body: dict[str, Any], latitude: float, longitude: float) -> dict[str, Any]:
    products: list[dict[str, Any]] = []
    for product in body.get("products") or []:
        if not isinstance(product, dict):
            continue
        products.append(_select(product, ("model", "status")))
    wind = body.get("wind")
    payload: dict[str, Any] = {
        "position": {"latitude": latitude, "longitude": longitude},
        "status": body.get("status"),
        "cycle": body.get("cycle"),
        "warning": body.get("warning"),
        "refreshing": body.get("refreshing"),
        "wind": _select(wind, _WIND_FIELDS) if isinstance(wind, dict) else None,
        "products": products,
    }
    return _with_spoken(payload)


def _with_spoken(payload: dict[str, Any]) -> dict[str, Any]:
    blob = " ".join(_collect_strings(payload))
    expanded = _expand_tree(payload, "en")
    if not isinstance(expanded, dict):
        expanded = {}
    expanded["spoken"] = {
        "en": expand_spoken_units(blob, "en"),
        "fr": expand_spoken_units(blob, "fr"),
    }
    return expanded


def _expand_tree(value: Any, lang: str) -> Any:
    if isinstance(value, str):
        return expand_spoken_units(value, lang)
    if isinstance(value, list):
        return [_expand_tree(item, lang) for item in value]
    if isinstance(value, dict):
        return {str(key): _expand_tree(item, lang) for key, item in value.items()}
    return value


def _collect_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        found: list[str] = []
        for item in value:
            found.extend(_collect_strings(item))
        return found
    if isinstance(value, dict):
        found = []
        for item in value.values():
            found.extend(_collect_strings(item))
        return found
    return []


def _select(data: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {key: data[key] for key in fields if key in data and data[key] is not None}


def _film_usable(body: Any) -> bool:
    if not isinstance(body, dict):
        return False
    chapters = body.get("chapters")
    if not isinstance(chapters, list):
        return False
    for chapter in chapters:
        text = chapter.get("text") if isinstance(chapter, dict) else None
        if isinstance(text, str) and text.strip():
            return True
    return False


def _position_body(latitude: float, longitude: float) -> dict[str, float]:
    return {"latitude": latitude, "longitude": longitude}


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


def _url(base: str, path: str, params: dict[str, Any]) -> str:
    return f"{base}{path}?{urlencode(params)}"


def _format_coord(value: float) -> str:
    text = format(float(value), ".8f").rstrip("0").rstrip(".")
    if text in {"", "-", "-0"}:
        return "0"
    return text


def _normalize_path(path: str) -> str:
    bare = path.split("?", 1)[0].strip()
    if not bare:
        return "/"
    return "/" + bare.strip("/")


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


if __name__ == "__main__":
    raise SystemExit(main())
