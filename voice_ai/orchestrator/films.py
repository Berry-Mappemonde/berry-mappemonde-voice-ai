"""Point live narration at local film snapshots.

Worker snapshots store chapters under ``payload``. Live narration reads
``body``. When a file already has ``body``, the snapshot directory is used
as-is. Otherwise a process-local copy gains a ``body`` view of ``payload``.
The original files are not modified.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

_FILM_NAMES = ("film_chapters.en.json", "film_chapters.fr.json")


def open_narration_directory(
    snapshot_dir: Path,
) -> tuple[Path, tempfile.TemporaryDirectory[str] | None]:
    """Return a directory ``LiveNarration.load`` can read, plus an optional owner."""

    if not _needs_adapter(snapshot_dir):
        return snapshot_dir, None
    owner = tempfile.TemporaryDirectory(prefix="captain-narration-")
    destination = Path(owner.name)
    for name in _FILM_NAMES:
        source = snapshot_dir / name
        if not source.is_file():
            continue
        document = json.loads(source.read_text(encoding="utf-8"))
        payload = json.dumps(_with_body(document), ensure_ascii=False)
        (destination / name).write_text(payload, encoding="utf-8")
    return destination, owner


def _needs_adapter(snapshot_dir: Path) -> bool:
    found = False
    adapt = False
    for name in _FILM_NAMES:
        path = snapshot_dir / name
        if not path.is_file():
            continue
        found = True
        document = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict) or not isinstance(document.get("body"), (dict, list)):
            adapt = True
    if not found:
        raise FileNotFoundError(
            f"{snapshot_dir} has no film_chapters.en.json or film_chapters.fr.json"
        )
    return adapt


def _with_body(document: Any) -> Any:
    if not isinstance(document, dict):
        return document
    if isinstance(document.get("body"), (dict, list)):
        return document
    payload = document.get("payload")
    if isinstance(payload, (dict, list)):
        copied = dict(document)
        copied["body"] = payload
        return copied
    return document
