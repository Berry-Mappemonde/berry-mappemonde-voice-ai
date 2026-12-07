"""Detect raw caller ids and other personal data in stored text.

Findings are short codes. The matched text is not returned, so a report can
list what went wrong without copying the value into the suite output.
"""

from __future__ import annotations

from pathlib import Path


def finding_codes(blob: str, raw_ids: tuple[str, ...]) -> tuple[str, ...]:
    """Return PII codes present in ``blob``. An empty tuple means the text is clean."""

    if not isinstance(blob, str):
        raise TypeError("blob must be a string")
    found: list[str] = []
    for raw in raw_ids:
        if raw and raw in blob:
            found.append("raw-caller-id")
            break
    for raw in raw_ids:
        digits = "".join(character for character in raw if character.isdigit())
        if len(digits) >= 8 and digits in blob:
            found.append("caller-digits")
            break
    if "@" in blob:
        found.append("email")
    if "+" in blob:
        found.append("plus-prefix")
    return tuple(found)


def scan_tree(directory: Path, raw_ids: tuple[str, ...]) -> tuple[str, ...]:
    """Scan every file under ``directory``. Missing directories are clean."""

    if not directory.exists():
        return ()
    found: list[str] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8", errors="replace")
        found.extend(finding_codes(text, raw_ids))
    return tuple(found)
