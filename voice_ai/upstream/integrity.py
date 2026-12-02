"""Offline freshness, bounds, and provenance checks for snapshot JSON."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from voice_ai.upstream.allowlist import (
    FORECAST_HOST,
    MARINE_HOST,
    UpstreamViolation,
    assert_allowed_url,
    text_mentions_denied_host,
)
from voice_ai.upstream.bounds import BOUNDS, GUST_TOLERANCE_KN, KNOTS_TOLERANCE, out_of_bounds
from voice_ai.upstream.cycle import GFS_CYCLE_HOURS, is_cycle_instant
from voice_ai.upstream.schema import (
    ERROR_KEYS,
    FORECAST_PROVIDER,
    GRIB_PAYLOAD_KEYS,
    GRIB_SUMMARY_NAME,
    MARINE_PROVIDER,
    SEA_PAYLOAD_KEYS,
    SEA_STATE_NAME,
)
from voice_ai.upstream.units import (
    KMH_PER_KNOT,
    format_utc,
    parse_strict_utc,
    parse_timestamp,
    resolve_now,
)

MAX_SNAPSHOT_BYTES = 1_000_000
FUTURE_SKEW_SECONDS = 120
_URL_RE = re.compile(r"https?://[^\s\"'<>]+")
_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|token|password|secret|authorization|bearer)\b\s*[=:]\s*\S+"
)
_KEY_RE = re.compile(r"[A-Za-z0-9_.]+")
_TOP_LEVEL = frozenset(
    {"source", "fetched_at", "naviguide_cycle", "cycle", "stale", "payload", "error"}
)
_EXPECTED = {
    SEA_STATE_NAME: (MARINE_PROVIDER, MARINE_HOST, SEA_PAYLOAD_KEYS),
    GRIB_SUMMARY_NAME: (FORECAST_PROVIDER, FORECAST_HOST, GRIB_PAYLOAD_KEYS),
}
_SEA_NUMBERS = (
    ("latitude", ("position", "latitude")),
    ("longitude", ("position", "longitude")),
    ("wave.height_m", ("wave", "height_m")),
    ("wave.period_s", ("wave", "period_s")),
    ("wave.direction_deg", ("wave", "direction_deg")),
    ("current.speed_kmh", ("current", "speed_kmh")),
    ("current.speed_knots", ("current", "speed_knots")),
    ("current.direction_deg", ("current", "direction_deg")),
)
_GRIB_NUMBERS = (
    ("latitude", ("position", "latitude")),
    ("longitude", ("position", "longitude")),
    ("wind.speed_kn", ("wind", "speed_kn")),
    ("wind.direction_deg", ("wind", "direction_deg")),
    ("wind.gusts_kn", ("wind", "gusts_kn")),
    ("pressure_hpa", ("pressure_hpa",)),
    ("precipitation_mm", ("precipitation_mm",)),
)


@dataclass(frozen=True, slots=True)
class Finding:
    """One verifier problem. The message does not repeat file contents."""

    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True, slots=True)
class FileReport:
    """One of ``sea_state.json`` or ``grib_summary.json``."""

    name: str
    present: bool
    readable: bool
    stale: bool | None
    fresh: bool
    fetched_at: str | None
    cycle: str | None
    provider: str | None
    source_host: str | None
    findings: tuple[Finding, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "cycle": self.cycle,
            "fetched_at": self.fetched_at,
            "findings": [item.to_dict() for item in self.findings],
            "fresh": self.fresh,
            "name": self.name,
            "present": self.present,
            "provider": self.provider,
            "readable": self.readable,
            "source_host": self.source_host,
            "stale": self.stale,
        }


@dataclass(frozen=True, slots=True)
class IntegrityReport:
    """Directory verdict. ``ok`` is true only when both weather files are fresh."""

    ok: bool
    checked_at: str
    max_age_hours: float
    files: tuple[FileReport, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "checked_at": self.checked_at,
            "files": [item.to_dict() for item in self.files],
            "max_age_hours": self.max_age_hours,
            "ok": self.ok,
        }


class SnapshotIntegrityChecker:
    """Read a snapshot directory and report freshness, bounds, and provenance.

    The check never opens a socket and never writes the directory. ``now``
    fixes the freshness clock. The default budget is one GFS cycle (6 hours).
    """

    def __init__(
        self,
        *,
        max_age_hours: float = 6.0,
        now: datetime | str | None = None,
    ) -> None:
        if isinstance(max_age_hours, bool) or not isinstance(max_age_hours, (int, float)):
            raise TypeError("max_age_hours must be positive")
        if not math.isfinite(float(max_age_hours)) or float(max_age_hours) <= 0:
            raise ValueError("max_age_hours must be positive")
        self.max_age_hours = float(max_age_hours)
        self.now = resolve_now(now)

    def check_dir(self, directory: str | Path) -> IntegrityReport:
        path = Path(directory)
        if path.exists() and not path.is_dir():
            files = tuple(_absent(name, "not_a_directory", "path is not a directory") for name in _EXPECTED)
            return self._report(files)
        drafts = [_inspect_file(path / name, name, self.now, self.max_age_hours) for name in _EXPECTED]
        cycles = [draft.cycle for draft in drafts]
        if all(isinstance(cycle, str) for cycle in cycles) and cycles[0] != cycles[1]:
            for draft in drafts:
                draft.add("cycle_disagreement", "sea_state and grib cycles differ")
        files = tuple(draft.finish() for draft in drafts)
        return self._report(files)

    def _report(self, files: tuple[FileReport, ...]) -> IntegrityReport:
        return IntegrityReport(
            ok=all(item.fresh for item in files),
            checked_at=format_utc(self.now),
            max_age_hours=self.max_age_hours,
            files=files,
        )


class _Draft:
    def __init__(self, name: str, *, present: bool, readable: bool) -> None:
        self.name = name
        self.present = present
        self.readable = readable
        self.stale: bool | None = None
        self.fetched_at: str | None = None
        self.cycle: str | None = None
        self.provider: str | None = None
        self.source_host: str | None = None
        self.findings: list[Finding] = []

    def add(self, code: str, message: str) -> None:
        item = Finding(code, message)
        if item not in self.findings:
            self.findings.append(item)

    def finish(self) -> FileReport:
        fresh = self.readable and self.stale is False and not self.findings
        return FileReport(
            name=self.name,
            present=self.present,
            readable=self.readable,
            stale=self.stale,
            fresh=fresh,
            fetched_at=self.fetched_at,
            cycle=self.cycle,
            provider=self.provider,
            source_host=self.source_host,
            findings=tuple(self.findings),
        )


def _absent(name: str, code: str, message: str) -> FileReport:
    draft = _Draft(name, present=False, readable=False)
    draft.add(code, message)
    return draft.finish()


def _inspect_file(path: Path, name: str, now: datetime, max_age_hours: float) -> _Draft:
    draft = _Draft(name, present=path.is_file(), readable=False)
    if not path.is_file():
        draft.add("missing_file", "snapshot file is missing")
        return draft
    try:
        size = path.stat().st_size
    except OSError:
        draft.add("unreadable", "snapshot file cannot be read")
        return draft
    if size > MAX_SNAPSHOT_BYTES:
        draft.add("too_large", "snapshot file is too large")
        return draft
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        draft.add("unreadable", "snapshot file cannot be read")
        return draft
    if text_mentions_denied_host(text):
        draft.add("denied_host", "snapshot text names a denied host")
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        draft.add("unreadable", "snapshot file is not JSON")
        return draft
    if not isinstance(document, dict):
        draft.add("not_object", "snapshot file is not an object")
        return draft
    draft.readable = True
    _check_document(draft, document, name, now, max_age_hours)
    return draft


def _check_document(
    draft: _Draft,
    document: dict[str, Any],
    name: str,
    now: datetime,
    max_age_hours: float,
) -> None:
    for key in document:
        if key not in _TOP_LEVEL:
            safe = key if isinstance(key, str) and _KEY_RE.fullmatch(key) and len(key) <= 40 else None
            if safe is None or text_mentions_denied_host(safe):
                draft.add("unexpected_field", "snapshot has an unexpected field")
            else:
                draft.add("unexpected_field", f"field {safe} is not part of the snapshot schema")
    for url in _urls(document):
        _check_embedded_url(draft, url)
    source_host = _check_source(draft, document.get("source"), name)
    draft.source_host = source_host
    fetched = _strict(document.get("fetched_at"))
    cycle = _strict(document.get("cycle"))
    naviguide_cycle = _strict(document.get("naviguide_cycle"))
    draft.fetched_at = fetched
    draft.cycle = cycle
    if fetched is None:
        draft.add("bad_timestamp", "fetched_at is not a UTC timestamp")
    if cycle is None or naviguide_cycle is None:
        draft.add("bad_timestamp", "cycle is not a UTC timestamp")
    elif cycle != naviguide_cycle:
        draft.add("cycle_mismatch", "cycle and naviguide_cycle differ")
    elif not is_cycle_instant(cycle):
        draft.add("cycle_off_grid", "cycle is not a 6-hour GFS boundary")
    stale = document.get("stale")
    if isinstance(stale, bool):
        draft.stale = stale
        if stale:
            draft.add("stale_flag", "snapshot is marked stale")
    else:
        draft.add("missing_field", "stale flag is not a boolean")
    if fetched is not None:
        _check_age(draft, fetched, now, max_age_hours)
    if fetched is not None and cycle is not None and is_cycle_instant(cycle):
        _check_window(draft, fetched, cycle)
    if "error" in document:
        if stale is False:
            draft.add("unexpected_error", "a fresh snapshot carries an error")
        _check_error(draft, document.get("error"))
    payload = document.get("payload")
    if not isinstance(payload, dict):
        if stale is False:
            draft.add("missing_payload", "fresh snapshot has no payload")
        return
    _check_payload(draft, payload, name)


def _check_payload(draft: _Draft, payload: dict[str, Any], name: str) -> None:
    expected_provider, _host, allowed_keys = _EXPECTED[name]
    provider = payload.get("provider")
    if provider == expected_provider:
        draft.provider = provider
    else:
        draft.add("provenance_provider", "provider does not match this snapshot")
    for key in payload:
        if key not in allowed_keys:
            safe = key if isinstance(key, str) and _KEY_RE.fullmatch(key) and len(key) <= 40 else None
            if safe is None or text_mentions_denied_host(safe):
                draft.add("unexpected_field", "payload has an unexpected field")
            else:
                draft.add("unexpected_field", f"payload field {safe} is not part of the snapshot schema")
    if "spoken" in payload:
        _check_spoken(draft, payload.get("spoken"))
    if "time" in payload and not _observation_ok(payload.get("time")):
        draft.add("bad_timestamp", "observation time is not UTC")
    numbers = _SEA_NUMBERS if name == SEA_STATE_NAME else _GRIB_NUMBERS
    values: dict[str, float] = {}
    for field, keys in numbers:
        number = _read_number(draft, payload, field, keys)
        if number is not None:
            values[field] = number
    if "current.speed_kmh" in values and "current.speed_knots" in values:
        expected = values["current.speed_kmh"] / KMH_PER_KNOT
        if abs(expected - values["current.speed_knots"]) > KNOTS_TOLERANCE:
            draft.add("inconsistent_speed", "current speed in knots does not match km/h")
    if (
        "wind.gusts_kn" in values
        and "wind.speed_kn" in values
        and values["wind.gusts_kn"] + GUST_TOLERANCE_KN < values["wind.speed_kn"]
    ):
        draft.add("gust_below_wind", "gust is below the wind speed")


def _read_number(
    draft: _Draft,
    payload: dict[str, Any],
    field: str,
    keys: tuple[str, ...],
) -> float | None:
    current: Any = payload
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            draft.add("missing_field", f"{field} is missing")
            return None
        current = current[key]
    if isinstance(current, bool) or not isinstance(current, (int, float)):
        draft.add("non_finite", f"{field} is not a finite number")
        return None
    number = float(current)
    if not math.isfinite(number):
        draft.add("non_finite", f"{field} is not a finite number")
        return None
    low, high = BOUNDS[field]
    if out_of_bounds(field, number):
        draft.add("out_of_bounds", f"{field} is outside {low:g}..{high:g}")
    return number


def _check_source(draft: _Draft, source: Any, name: str) -> str | None:
    if not isinstance(source, str) or not source:
        draft.add("provenance_source", "source is not an allowlisted public URL")
        return None
    try:
        assert_allowed_url("GET", source)
    except UpstreamViolation as exc:
        if exc.code == "denied":
            draft.add("denied_host", "source host is denied")
        else:
            draft.add("provenance_source", "source is not an allowlisted public URL")
        return None
    host = (urlsplit(source).hostname or "").lower()
    expected = _EXPECTED[name][1]
    if host != expected:
        draft.add("provenance_host", "source host does not match this snapshot")
        return None
    return host


def _check_embedded_url(draft: _Draft, url: str) -> None:
    try:
        assert_allowed_url("GET", url)
    except UpstreamViolation as exc:
        if exc.code == "denied":
            draft.add("denied_host", "snapshot text names a denied host")
        else:
            draft.add("provenance_source", "snapshot contains a URL that is not allowlisted")


def _check_age(draft: _Draft, fetched: str, now: datetime, max_age_hours: float) -> None:
    fetched_at = parse_strict_utc(fetched)
    age = (now - fetched_at).total_seconds()
    if age >= max_age_hours * 3600.0:
        draft.add("stale_age", "snapshot is older than the freshness budget")
    if age < -FUTURE_SKEW_SECONDS:
        draft.add("future_timestamp", "fetched_at is in the future")


def _check_window(draft: _Draft, fetched: str, cycle: str) -> None:
    start = parse_strict_utc(cycle)
    fetched_at = parse_strict_utc(fetched)
    end = start + timedelta(hours=GFS_CYCLE_HOURS)
    if not (start <= fetched_at < end):
        draft.add("cycle_window", "fetched_at is outside its GFS cycle")


def _check_error(draft: _Draft, error: Any) -> None:
    if not isinstance(error, dict):
        draft.add("unsafe_error", "error metadata is not an object")
        return
    for key in error:
        if key not in ERROR_KEYS:
            draft.add("unsafe_error", "error metadata has an unexpected field")
            break
    message = error.get("message")
    if message is not None and (
        not isinstance(message, str)
        or len(message) > 300
        or text_mentions_denied_host(message)
        or _SECRET_RE.search(message) is not None
    ):
        draft.add("unsafe_error", "error message is not safe to keep")
    status = error.get("status_code")
    if status is not None and (isinstance(status, bool) or not isinstance(status, int)):
        draft.add("unsafe_error", "error status is not an integer")
    kind = error.get("type")
    if kind is not None and (not isinstance(kind, str) or not kind.isidentifier() or len(kind) > 80):
        draft.add("unsafe_error", "error type is not a plain name")
    previous = error.get("previous_fetched_at")
    if previous is not None:
        try:
            parse_strict_utc(previous)
        except ValueError:
            draft.add("bad_timestamp", "previous_fetched_at is not a UTC timestamp")


def _check_spoken(draft: _Draft, spoken: Any) -> None:
    if not isinstance(spoken, dict):
        draft.add("spoken", "spoken text is not an en/fr pair")
        return
    if set(spoken) - {"en", "fr"}:
        draft.add("spoken", "spoken text is not an en/fr pair")
        return
    if not isinstance(spoken.get("en"), str) or not isinstance(spoken.get("fr"), str):
        draft.add("spoken", "spoken text is not an en/fr pair")


def _observation_ok(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parse_timestamp(value)
    except ValueError:
        return False
    return True


def _strict(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parse_strict_utc(value)
    except ValueError:
        return None
    return value


def _urls(value: Any) -> Iterator[str]:
    for text in _strings(value):
        yield from _URL_RE.findall(text)


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
