"""Small Markdown section and pipe-table parser for the submission pack.

The parser is used by the validator. It does not fetch a page.
"""

from __future__ import annotations

import re

_HEADING = re.compile(r"^## (.+)$", re.MULTILINE)
_SEPARATOR_CELL = re.compile(r":?-{3,}:?")


def sections(markdown: str) -> dict[str, str]:
    """Map each ``##`` heading to the body that follows it.

    A later heading with the same title replaces the earlier body.
    ``###`` headings stay inside the parent section.
    """

    matches = list(_HEADING.finditer(markdown))
    found: dict[str, str] = {}
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        found[match.group(1).strip()] = markdown[start:end].strip()
    return found


def cells(line: str) -> list[str]:
    """Split one pipe-table row into stripped cells."""

    raw = line.strip().removeprefix("|").removesuffix("|")
    return [part.strip() for part in raw.split("|")]


def first_table(section: str) -> tuple[list[str], list[list[str]]] | None:
    """Return ``(headers, rows)`` for the first pipe table in ``section``."""

    lines = [line.strip() for line in section.splitlines() if line.strip().startswith("|")]
    if len(lines) < 2:
        return None
    headers = cells(lines[0])
    rows: list[list[str]] = []
    for line in lines[1:]:
        parsed = cells(line)
        if parsed and all(_SEPARATOR_CELL.fullmatch(part) for part in parsed):
            continue
        rows.append(parsed)
    return headers, rows
