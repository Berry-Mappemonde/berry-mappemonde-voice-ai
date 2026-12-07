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

from voice_ai.persona.film import FilmNarration

FILM_LANGUAGES = ("en", "fr")


def open_narration_directory(
    snapshot_dir: Path,
) -> tuple[Path | None, tempfile.TemporaryDirectory[str] | None]:
    """Return a readable film directory and optional owner, or an empty waiting state."""

    documents = {}
    needs_adapter = False
    for language in FILM_LANGUAGES:
        name = f"film_chapters.{language}.json"
        path = snapshot_dir / name
        if not path.is_file():
            continue
        film = _read_playable_film(path, language)
        if film is None:
            needs_adapter = True
            continue
        original, adapted = film
        documents[name] = adapted
        needs_adapter |= adapted is not original
    if not documents:
        return None, None
    if not needs_adapter:
        return snapshot_dir, None
    owner = tempfile.TemporaryDirectory(prefix="captain-narration-")
    destination = Path(owner.name)
    try:
        for name, document in documents.items():
            payload = json.dumps(document, ensure_ascii=False)
            (destination / name).write_text(payload, encoding="utf-8")
    except OSError:
        owner.cleanup()
        raise
    return destination, owner


def has_playable_film(path: Path, language: str) -> bool:
    return _read_playable_film(path, language) is not None


def _read_playable_film(path: Path, language: str) -> tuple[Any, Any] | None:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        adapted = _with_body(document)
        film = FilmNarration.from_payload(adapted, language=language)
    except (OSError, TypeError, ValueError):
        return None
    return (document, adapted) if film.cursor is not None else None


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
