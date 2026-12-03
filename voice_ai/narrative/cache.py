"""Disk cache for narrative plans.

The preferred directory is ``/var/data/narrative_cache``, or
``VOICE_AI_NARRATIVE_CACHE_DIR`` when that variable is set. A directory that
cannot be created or written falls back to a temporary directory, then to
memory. Reads and writes stay on the local disk.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

CACHE_ENV = "VOICE_AI_NARRATIVE_CACHE_DIR"
DEFAULT_CACHE_DIR = Path("/var/data/narrative_cache")


def _can_write(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".narrative_write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError:
        return False
    return True


def resolve_cache_dir(explicit: Path | None = None) -> tuple[Path | None, str]:
    """Return ``(directory, mode)`` where mode is ``disk``, ``fallback`` or ``memory``."""

    if explicit is not None:
        candidate = Path(explicit)
        if _can_write(candidate):
            return candidate, "disk"
    else:
        env = os.environ.get(CACHE_ENV, "").strip()
        candidate = Path(env) if env else DEFAULT_CACHE_DIR
        if _can_write(candidate):
            return candidate, "disk"
    try:
        temporary = Path(tempfile.mkdtemp(prefix="narrative-cache-"))
    except OSError:
        return None, "memory"
    if _can_write(temporary):
        return temporary, "fallback"
    return None, "memory"


class NarrativeCache:
    """JSON objects keyed by a caller string. The file name is a hash."""

    def __init__(self, directory: Path | None = None, *, use_default: bool = True) -> None:
        if directory is None and not use_default:
            self.directory = None
            self.mode = "memory"
        else:
            self.directory, self.mode = resolve_cache_dir(directory)
        self._memory: dict[str, Any] = {}

    def _path(self, key: str) -> Path | None:
        if self.directory is None:
            return None
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.directory / digest[:2] / f"{digest}.json"

    def get_json(self, key: str) -> Any | None:
        cached = self._memory.get(key)
        if cached is not None:
            return cached
        path = self._path(key)
        if path is None or not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def put_json(self, key: str, payload: Any) -> str:
        """Store ``payload``. Returns the mode that accepted the write."""

        path = self._path(key)
        if path is not None:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                blob = json.dumps(payload, ensure_ascii=False, sort_keys=True)
                temporary = path.with_suffix(".json.tmp")
                temporary.write_text(blob, encoding="utf-8")
                os.replace(temporary, path)
                self._memory[key] = json.loads(blob)
                return self.mode
            except OSError:
                self.mode = "memory"
                self.directory = None
        self._memory[key] = json.loads(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        return "memory"
