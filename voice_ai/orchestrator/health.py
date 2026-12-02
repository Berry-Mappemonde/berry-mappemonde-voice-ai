"""Snapshot freshness for ``/healthz``.

The report lists file names and freshness only. It does not include snapshot
payloads, source addresses, caller ids, salts, or process environment values.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from voice_ai.tools.snapshots import read_local_snapshot
from voice_ai.worker.snapshot import SNAPSHOT_NAMES

_FILE_FIELDS = ("name", "present", "readable", "stale", "fetched_at")


def health_report(snapshot_dir: Path | None) -> dict[str, Any]:
    """Return freshness for the four voice-plane snapshots."""

    files = [_file_report(snapshot_dir, name) for name in SNAPSHOT_NAMES]
    fresh = [
        item
        for item in files
        if item["present"] and item["readable"] and item["stale"] is False
    ]
    return {
        "status": "ok" if snapshot_dir is not None else "degraded",
        "snapshot_dir_configured": snapshot_dir is not None,
        "fresh_count": len(fresh),
        "secrets": [],
        "snapshots": files,
    }


def _file_report(snapshot_dir: Path | None, name: str) -> dict[str, Any]:
    if snapshot_dir is None:
        return {
            "name": name,
            "present": False,
            "readable": False,
            "stale": None,
            "fetched_at": None,
        }
    record = read_local_snapshot(snapshot_dir, name)
    report = {
        "name": record.name,
        "present": record.present,
        "readable": record.readable,
        "stale": record.stale,
        "fetched_at": record.fetched_at,
    }
    return {key: report[key] for key in _FILE_FIELDS}
