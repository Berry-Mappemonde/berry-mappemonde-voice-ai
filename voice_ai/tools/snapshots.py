"""Read voice-plane snapshots from disk.

``SNAPSHOT_DIR`` selects the directory. Files are loaded with
``voice_ai.worker.read_snapshot``. Nothing in this module opens a socket.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from voice_ai.worker.snapshot import read_snapshot

_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


@dataclass(frozen=True, slots=True)
class SnapshotRecord:
    """One local snapshot file, without its upstream address."""

    name: str
    present: bool
    readable: bool
    stale: bool | None
    fetched_at: str | None
    cycle: str | None
    payload: dict[str, Any] | None
    error_type: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "present": self.present,
            "readable": self.readable,
            "stale": self.stale,
            "fetched_at": self.fetched_at,
            "cycle": self.cycle,
            "error_type": self.error_type,
        }


def resolve_snapshot_dir(directory: str | Path | None = None) -> Path | None:
    """Explicit path, otherwise ``SNAPSHOT_DIR``.

    ``None`` means the caller did not configure a directory. An empty string
    is treated the same way and falls through to the environment variable.
    """

    if isinstance(directory, Path):
        text = str(directory).strip()
        if text:
            return Path(text)
    elif isinstance(directory, str):
        text = directory.strip()
        if text:
            return Path(text)
    elif directory is not None:
        raise TypeError("snapshot_dir must be a path or None")
    configured = os.environ.get("SNAPSHOT_DIR", "").strip()
    if not configured:
        return None
    return Path(configured)


def read_local_snapshot(directory: Path, name: str) -> SnapshotRecord:
    """Load one snapshot object. Missing and unreadable files stay local."""

    path = directory / name
    if not path.is_file():
        return _missing(name)
    try:
        document = read_snapshot(directory, name)
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return _unreadable(name)
    payload = document.get("payload")
    if payload is not None and not isinstance(payload, dict):
        return _unreadable(name)
    stale = document.get("stale") is not False
    return SnapshotRecord(
        name=name,
        present=True,
        readable=True,
        stale=stale,
        fetched_at=_timestamp(document.get("fetched_at")),
        cycle=_timestamp(document.get("naviguide_cycle", document.get("cycle"))),
        payload=payload if isinstance(payload, dict) else None,
        error_type=_error_type(document.get("error")),
    )


def _missing(name: str) -> SnapshotRecord:
    return SnapshotRecord(
        name=name,
        present=False,
        readable=False,
        stale=None,
        fetched_at=None,
        cycle=None,
        payload=None,
        error_type=None,
    )


def _unreadable(name: str) -> SnapshotRecord:
    return SnapshotRecord(
        name=name,
        present=True,
        readable=False,
        stale=None,
        fetched_at=None,
        cycle=None,
        payload=None,
        error_type=None,
    )


def _timestamp(value: Any) -> str | None:
    if isinstance(value, str) and _TIMESTAMP.fullmatch(value):
        return value
    return None


def _error_type(value: Any) -> str | None:
    if not isinstance(value, dict):
        return None
    raw = value.get("type")
    if isinstance(raw, str) and raw.isidentifier() and len(raw) <= 80:
        return raw
    return None
