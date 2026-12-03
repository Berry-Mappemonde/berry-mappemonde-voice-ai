"""Local JSON snapshots. No network."""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

LOCK_NAME = ".snapshot.lock"


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None


def atomic_write_json(directory: Path, name: str, document: dict[str, Any]) -> None:
    """Replace ``name`` with a complete JSON document. Readers never see a prefix."""

    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / name
    fd, tmp_name = tempfile.mkstemp(prefix=f".{name}.", suffix=".tmp", dir=directory)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(
                document,
                handle,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, destination)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


@contextmanager
def snapshot_lock(directory: Path) -> Iterator[None]:
    """Exclusive lock shared with the snapshot worker's ``.snapshot.lock``."""

    directory.mkdir(parents=True, exist_ok=True)
    lock_path = directory / LOCK_NAME
    with lock_path.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
