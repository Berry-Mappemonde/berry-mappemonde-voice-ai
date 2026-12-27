"""Build one public FTS5 file and return cited excerpts from a read-only connection."""

from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .chunks import Passage, split
from .knowledge import STATUSES
from .public import Corpus, check_commit

_FILENAME = "public.sqlite3"
_VERSION = 1
_WORD = re.compile(r"[^\W_]+")
# Keep the query grammar literal. Common question words carry little evidence.
_STOP = frozenset(
    [
        "a", "an", "are", "by", "do", "does", "for", "how", "in", "is", "of",
        "the", "to", "what", "which", "with", "au", "aux", "de", "des", "du",
        "en", "est", "la", "le", "les", "pour", "quel", "quelle", "quels", "quelles",
    ]
)


class StaleIndexError(ValueError):
    """Rebuild from the requested revision before returning results."""


def _populate(db: sqlite3.Connection, corpus: Corpus) -> None:
    db.execute("CREATE TABLE stamp (version INTEGER, revision TEXT, compartment TEXT)")
    db.execute("INSERT INTO stamp VALUES (?, ?, 'public')", (_VERSION, corpus.commit))
    db.execute("CREATE TABLE missing (path TEXT PRIMARY KEY)")
    db.executemany("INSERT INTO missing VALUES (?)", [(p,) for p in corpus.missing_sources])
    db.execute("""
        CREATE VIRTUAL TABLE passages USING fts5(
            section, text, path UNINDEXED, first_line UNINDEXED, last_line UNINDEXED,
            date UNINDEXED, status UNINDEXED, compartment UNINDEXED, source UNINDEXED,
            tokenize = 'unicode61 remove_diacritics 2'
        )
    """)
    seen = set(corpus.missing_sources)
    for doc in sorted(corpus.documents, key=lambda item: item.path):
        if doc.compartment != "public" or not doc.source or doc.path in seen:
            raise ValueError("invalid or duplicate public document")
        seen.add(doc.path)
        for p in split(doc):
            db.execute(
                "INSERT INTO passages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    p.section, p.text, p.path, p.first_line, p.last_line,
                    p.date, p.status, p.compartment, p.source,
                ),
            )


def build(directory: Path, corpus: Corpus) -> Path:
    """Publish only a complete file. A new build never replaces an existing file."""
    check_commit(corpus.commit)
    directory.mkdir(parents=True, exist_ok=True)
    index = directory / _FILENAME
    with TemporaryDirectory(dir=directory) as staging:
        temporary = Path(staging) / _FILENAME
        with closing(sqlite3.connect(temporary)) as db, db:
            _populate(db, corpus)
        os.link(temporary, index)
    return index


@dataclass(frozen=True, slots=True)
class Search:
    _db: sqlite3.Connection
    commit: str

    def summary(self) -> dict:
        count, paths = self._db.execute(
            "SELECT count(*), count(DISTINCT path) FROM passages"
        ).fetchone()
        missing = self._db.execute("SELECT path FROM missing ORDER BY path")
        return {
            "source_commit": self.commit,
            "compartment": "public",
            "documents": paths,
            "passage_count": count,
            "missing_sources": [{"path": row[0], "source": ""} for row in missing],
        }

    def find(
        self, query: str, *, status: str | None = None, path: str | None = None, limit: int = 5
    ) -> list[Passage]:
        """Match all significant terms, then rank within each editorial status."""
        if status is not None and status not in STATUSES:
            raise ValueError("unknown document status")
        if type(limit) is not int or not 1 <= limit <= 50 or len(query) > 512:
            raise ValueError("expected 1–50 results and at most 512 query characters")
        words = dict.fromkeys(_WORD.findall(query.lower()))
        match = " AND ".join(f'"{word}"' for word in words if word not in _STOP)
        if not match:
            return []
        rows = self._db.execute(
            """
            SELECT section, text, path, first_line, last_line, date, status, compartment, source
            FROM passages
            WHERE passages MATCH :terms AND compartment = 'public' AND source <> ''
              AND (:status IS NULL OR status = :status)
              AND (:path IS NULL OR path = :path)
            ORDER BY CASE status WHEN 'validated' THEN 0 WHEN 'draft' THEN 1 ELSE 2 END,
                     rank, date DESC, path, first_line
            LIMIT :limit
            """,
            {"terms": match, "status": status, "path": path, "limit": limit},
        )
        return [Passage(*row) for row in rows]


@contextmanager
def open_index(directory: Path, commit: str) -> Iterator[Search]:
    """Require the current source revision. Never create a missing index on read."""
    check_commit(commit)
    index = directory / _FILENAME
    if index.is_symlink() or not index.is_file():
        raise ValueError("missing or unsafe public index")
    uri = index.absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA query_only = ON")
        db.execute("PRAGMA trusted_schema = OFF")
        stamps = db.execute("SELECT version, revision, compartment FROM stamp").fetchall()
        if len(stamps) != 1 or stamps[0][0] != _VERSION or stamps[0][2] != "public":
            raise ValueError("unexpected index format or compartment")
        if stamps[0][1] != commit:
            raise StaleIndexError(f"stale index at {stamps[0][1]}, expected {commit}")
        yield Search(db, commit)
