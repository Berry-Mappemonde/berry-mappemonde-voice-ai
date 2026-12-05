"""Snapshot freshness for ``/healthz``.

The report lists file names and freshness only. It does not include snapshot
payloads, source addresses, caller ids, salts, or process environment values.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from voice_ai.orchestrator.films import FILM_LANGUAGES, has_playable_film
from voice_ai.tools.snapshots import read_local_snapshot
from voice_ai.worker.snapshot import SNAPSHOT_NAMES

_FILE_FIELDS = ("name", "present", "readable", "stale", "fetched_at")


def health_report(snapshot_dir: Path | None) -> dict[str, Any]:
    """Report disk writability and whether a fresh film can be narrated."""

    files = [_file_report(snapshot_dir, name) for name in SNAPSHOT_NAMES]
    fresh = {item["name"] for item in files if item["readable"] and item["stale"] is False}
    writable = snapshot_dir is not None and _directory_is_writable(snapshot_dir)
    ready = []
    if snapshot_dir is not None:
        for language in FILM_LANGUAGES:
            name = f"film_chapters.{language}.json"
            if name in fresh and has_playable_film(snapshot_dir / name, language):
                ready.append(name)
    status = "degraded"
    if writable:
        status = "ok" if ready else "warming_up"
    return {
        "status": status,
        "snapshot_dir_configured": snapshot_dir is not None,
        "snapshot_dir_writable": writable,
        "fresh_count": len(fresh),
        "ready_count": len(ready),
        "ready_snapshots": ready,
        "secrets": [],
        "snapshots": files,
    }


def _directory_is_writable(directory: Path) -> bool:
    try:
        with tempfile.TemporaryFile(dir=directory):
            return True
    except OSError:
        return False


def _file_report(snapshot_dir: Path | None, name: str) -> dict[str, Any]:
    try:
        record = None if snapshot_dir is None else read_local_snapshot(snapshot_dir, name)
    except OSError:
        record = None
    if record is None:
        return {
            "name": name,
            "present": False,
            "readable": False,
            "stale": None,
            "fetched_at": None,
        }
    report = {
        "name": record.name,
        "present": record.present,
        "readable": record.readable,
        "stale": record.stale,
        "fetched_at": record.fetched_at,
    }
    return {key: report[key] for key in _FILE_FIELDS}
