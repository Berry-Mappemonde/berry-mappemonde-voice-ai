"""Explicit public Git blobs. Never walk the checkout or follow working-tree links."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .knowledge import Document

_ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True, slots=True)
class Record:
    blob: str
    date: str
    source: str
    status: str = "draft"


@dataclass(frozen=True, slots=True)
class Corpus:
    commit: str
    documents: tuple[Document, ...]
    missing_sources: tuple[str, ...] = ()


# Only the reviewed public versions below can enter this corpus. Dates are
# the last edits to those files. Publication alone does not confer approval.
SOURCES = {
    "docs/VA-12-EVAL-GRID.md": Record(
        "48b91e18c94e47ae49d4ed45ec263fcb31d7741a", "2026-12-02", "docs/VA-12-EVAL-GRID.md"
    ),
    "docs/VA-18-LOAD-REPORT.md": Record(
        "52cb520fb6a88a853c88c584090445bfbcace1e9", "2026-12-08", "docs/VA-18-LOAD-REPORT.md"
    ),
    "docs/VA-24-SPEECH-QUALITY.md": Record(
        "20682e5f9675bbb6112f7789a799b289aa59c471", "2026-12-02", "docs/VA-24-SPEECH-QUALITY.md"
    ),
    "docs/VA-28-OBSERVABILITY.md": Record(
        "bc6955ac528ec18e065bd4b618293f371999333d", "2026-12-02", "docs/VA-28-OBSERVABILITY.md"
    ),
    "docs/VA-34-CHAOS-ISOLATION.md": Record(
        "4ebba3a3677db1aa7bcff6a232f23938ce147151", "2026-12-02", "docs/VA-34-CHAOS-ISOLATION.md"
    ),
}


def check_commit(commit: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("expected a full Git commit ID")


def _git(*args: str) -> str:
    return subprocess.check_output(
        ["git", "--no-replace-objects", *args], cwd=_ROOT
    ).decode("utf-8")


def head() -> str:
    return _git("rev-parse", "--verify", "HEAD^{commit}").strip()


def read_corpus(commit: str) -> Corpus:
    """Check the full source tree at one revision, then read only pinned blobs."""
    check_commit(commit)
    entries = _git("ls-tree", commit, "--", *SOURCES).splitlines()
    expected = sorted(f"100644 blob {record.blob}\t{path}" for path, record in SOURCES.items())
    if sorted(entries) != expected:
        raise ValueError("public sources changed, review the manifest before indexing")
    documents = []
    missing = []
    for path, record in SOURCES.items():
        if record.source == "":
            missing.append(path)
            continue
        if record.source not in SOURCES:
            raise ValueError("source outside public manifest")
        metadata = {
            "source": record.source,
            "status": record.status,
            "compartment": "public",
            "owner": "Association Berry-Mappemonde",
            "date": record.date,
        }
        text = _git("cat-file", "blob", record.blob)
        documents.append(Document.parse(path, text, metadata=metadata))
    return Corpus(commit, tuple(documents), tuple(missing))
