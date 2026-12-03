"""Read voice-plane snapshots for the text harness.

Local JSON only. ``SNAPSHOT_DIR`` selects the directory. When it is unset,
the packaged fixtures are used. Missing or unreadable files are skipped so a
chat can still start. Nothing here performs network I/O.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from voice_ai.worker import SNAPSHOT_NAMES, read_snapshot


def default_snapshot_dir() -> Path:
    """Fixtures shipped with the harness for local and CI runs."""
    return Path(__file__).resolve().parent / "fixtures"


def resolve_snapshot_dir(directory: str | Path | None = None) -> Path:
    """Explicit path, else ``SNAPSHOT_DIR``, else the packaged fixtures."""
    if directory is not None and str(directory).strip():
        return Path(directory)
    configured = os.environ.get("SNAPSHOT_DIR", "").strip()
    if configured:
        return Path(configured)
    return default_snapshot_dir()


def load_snapshot_facts(directory: str | Path | None = None) -> dict[str, Any]:
    """Load snapshot objects keyed by file name.

    Uses ``voice_ai.worker.read_snapshot``. A missing directory, a missing
    file, or a file that is not a snapshot object is skipped. The returned
    mapping is the fact set passed to the spoken-number guard.
    """
    folder = resolve_snapshot_dir(directory)
    facts: dict[str, Any] = {}
    if not folder.is_dir():
        return facts
    for name in SNAPSHOT_NAMES:
        if not (folder / name).is_file():
            continue
        try:
            facts[name] = read_snapshot(folder, name)
        except (OSError, UnicodeError, TypeError, ValueError):
            continue
    return facts
