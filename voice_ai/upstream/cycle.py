"""GFS cycle identity and the durable one-fetch-per-cycle ledger."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from voice_ai.upstream.disk import read_json
from voice_ai.upstream.units import as_utc, format_utc, parse_strict_utc

CYCLE_STATE_NAME = "gfs_cycle.json"
GFS_CYCLE_HOURS = 6


def gfs_cycle_start(moment: datetime) -> datetime:
    """UTC start of the six-hour cycle that contains ``moment``."""

    current = as_utc(moment)
    hour = (current.hour // GFS_CYCLE_HOURS) * GFS_CYCLE_HOURS
    return current.replace(hour=hour, minute=0, second=0, microsecond=0)


def gfs_cycle_id(moment: datetime) -> str:
    """Strict UTC timestamp of :func:`gfs_cycle_start`."""

    return format_utc(gfs_cycle_start(moment))


def is_cycle_instant(value: str) -> bool:
    """True when ``value`` is exactly a cycle boundary in strict UTC form."""

    try:
        moment = parse_strict_utc(value)
    except ValueError:
        return False
    return gfs_cycle_id(moment) == value


def read_cycle_id(directory: Path) -> str | None:
    document = read_json(directory / CYCLE_STATE_NAME)
    if not isinstance(document, dict):
        return None
    cycle = document.get("naviguide_cycle")
    if isinstance(cycle, str):
        return cycle
    return None


def cycle_record(cycle: str, fetched_at: str) -> dict[str, str]:
    return {
        "cycle": cycle,
        "fetched_at": fetched_at,
        "naviguide_cycle": cycle,
        "status": "fetched",
    }
