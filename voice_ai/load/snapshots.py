"""Local snapshot directory for the load harness.

Sea state and wind are copied from the repository fixtures. Film files are
rewritten with many short sentences so each caller can stop on its own
cursor. Nothing here contacts a host.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

_FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "tools" / "fixtures" / "fresh"
_FETCHED_AT = "2026-12-02T06:00:00Z"


def letter_token(index: int) -> str:
    """Spreadsheet-style letters for sentence ``index`` (0 -> ``a``)."""

    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError("sentence index must be a non-negative integer")
    alphabet = "abcdefghijklmnopqrstuvwxyz"
    value = index + 1
    chars: list[str] = []
    while value:
        value, remainder = divmod(value - 1, 26)
        chars.append(alphabet[remainder])
    return "".join(reversed(chars))


def sentence_text(index: int, language: str) -> str:
    """One film sentence with no digits, stable for a cursor index."""

    word = letter_token(index)
    if language == "fr":
        return f"La note du voyage est {word}."
    return f"The voyage note is {word}."


def build_snapshot_dir(root: Path, *, sentences: int) -> Path:
    """Write four local snapshot files under ``root`` and return the directory."""

    if sentences < 1:
        raise ValueError("film sentences must be positive")
    sea = _FIXTURES / "sea_state.json"
    wind = _FIXTURES / "grib_summary.json"
    if not sea.is_file() or not wind.is_file():
        raise FileNotFoundError("local sea and wind fixtures are missing")
    directory = root / "snapshots"
    directory.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(sea, directory / "sea_state.json")
    shutil.copyfile(wind, directory / "grib_summary.json")
    for language in ("en", "fr"):
        text = " ".join(sentence_text(index, language) for index in range(sentences))
        document = {
            "source": "local-fixture",
            "fetched_at": _FETCHED_AT,
            "naviguide_cycle": _FETCHED_AT,
            "cycle": _FETCHED_AT,
            "stale": False,
            "payload": {
                "lang": language,
                "style": "spoken",
                "chapters": [
                    {
                        "id": "leg-0",
                        "fromName": "Saint-Maur",
                        "toName": "Open water",
                        "text": text,
                    }
                ],
            },
        }
        name = f"film_chapters.{language}.json"
        (directory / name).write_text(json.dumps(document), encoding="utf-8")
    return directory
