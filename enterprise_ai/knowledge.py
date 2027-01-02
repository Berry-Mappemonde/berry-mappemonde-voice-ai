"""Validate public Markdown before splitting or storing any of its text."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date as Date
from typing import Self

STATUSES = ("validated", "draft", "superseded")
_FIELDS = {"status", "compartment", "owner", "date", "source", "supersedes"}
_PATH = re.compile(r"(?:[a-zA-Z0-9_][\w.-]*/)*[a-zA-Z0-9_][\w.-]*\.md")


def _path(value: object) -> bool:
    return isinstance(value, str) and _PATH.fullmatch(value) is not None


@dataclass(frozen=True, slots=True)
class Document:
    """A public document with a repository path and a one-based body offset."""

    path: str
    body: str
    status: str
    compartment: str
    owner: str
    date: str
    source: str
    supersedes: tuple[str, ...] = ()
    first_line: int = 1

    def __post_init__(self) -> None:
        if self.compartment != "public" or self.status not in STATUSES:
            raise ValueError("invalid public compartment or status")
        if not _path(self.path) or not _path(self.source):
            raise ValueError("expected repository-relative Markdown paths")
        if (
            not isinstance(self.owner, str)
            or not self.owner.strip()
            or not self.owner.isprintable()
        ):
            raise ValueError("invalid document owner")
        if not isinstance(self.date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", self.date):
            raise ValueError("expected an ISO date")
        Date.fromisoformat(self.date)
        if not isinstance(self.supersedes, tuple) or not all(map(_path, self.supersedes)):
            raise ValueError("invalid supersedes list")
        if self.path in self.supersedes or len(set(self.supersedes)) != len(self.supersedes):
            raise ValueError("self-reference or repeated supersedes link")
        if not isinstance(self.body, str) or not self.body.strip() or "\x00" in self.body:
            raise ValueError("expected non-empty Markdown text")
        if type(self.first_line) is not int or self.first_line < 1:
            raise ValueError("expected a positive line number")

    @classmethod
    def parse(cls, path: str, text: str, *, metadata: Mapping | None = None) -> Self:
        """Read TOML front matter, or explicit metadata for an unmodified legacy file."""
        lines = text.splitlines(keepends=True)
        start = 0
        if lines and lines[0].strip() in {"---", "+++"}:
            if lines[0].strip() == "---":
                raise ValueError("only TOML front matter is supported")
            if metadata is not None:
                raise ValueError("cannot override document front matter")
            end = next((i for i, s in enumerate(lines[1:], 1) if s.strip() == "+++"), None)
            if end is None:
                raise ValueError("unterminated front matter")
            metadata = tomllib.loads("".join(lines[1:end]))
            start = end + 1
        if metadata is None or not (_FIELDS - {"supersedes"} <= metadata.keys() <= _FIELDS):
            raise ValueError("missing or unknown document fields")
        fields = dict(metadata)
        links = fields.pop("supersedes", [])
        if not isinstance(links, list):
            raise TypeError("expected an array of superseded paths")
        if type(fields["date"]) is Date:
            fields["date"] = fields["date"].isoformat()
        return cls(
            path, "".join(lines[start:]), first_line=start + 1, supersedes=tuple(links), **fields
        )
