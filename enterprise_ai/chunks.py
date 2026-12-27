"""Split ATX Markdown into verbatim, line-addressable sections."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import chain

from .knowledge import Document

_HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*)|$)")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)")


@dataclass(frozen=True, slots=True)
class Passage:
    section: str
    text: str
    path: str
    first_line: int
    last_line: int
    date: str
    status: str
    compartment: str
    source: str

    @property
    def citation(self) -> str:
        return f"{self.path}#L{self.first_line}-L{self.last_line}"


def _headings(lines: list[str]) -> Iterator[tuple[int, int, str]]:
    fence = ""
    for number, raw in enumerate(lines):
        line = raw.rstrip("\r\n")
        marker = _FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
        elif marker:
            fence = marker[1]
        elif match := _HEADING.match(line):
            title = re.sub(r"[ \t]+#+[ \t]*$", "", match[2] or "").strip()
            yield number, len(match[1]), title


def split(doc: Document) -> Iterator[Passage]:
    """Preserve heading ancestry, line endings, repeated titles and preambles."""
    lines = doc.body.splitlines(keepends=True)
    parents: list[tuple[int, str]] = []
    start = 0
    for stop, level, title in chain(_headings(lines), [(len(lines), 0, "")]):
        end = stop
        while start < end and not lines[start].strip():
            start += 1
        while end > start and not lines[end - 1].strip():
            end -= 1
        if start < end:
            yield Passage(
                section=" / ".join(label for _, label in parents) or "(preamble)",
                text="".join(lines[start:end]),
                path=doc.path,
                first_line=doc.first_line + start,
                last_line=doc.first_line + end - 1,
                date=doc.date,
                status=doc.status,
                compartment=doc.compartment,
                source=doc.source,
            )
        while parents and parents[-1][0] >= level:
            parents.pop()
        parents.append((level, title or f"(line {doc.first_line + stop})"))
        start = stop + 1
