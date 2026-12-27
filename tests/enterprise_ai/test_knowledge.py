"""Examples for the public document boundary."""

from dataclasses import replace

import pytest

from enterprise_ai.knowledge import Document

TEXT = """+++
status = "draft"
compartment = "public"
owner = "Editorial team"
date = 2026-12-02
source = "docs/Guide.md"
supersedes = ["docs/Old.md"]
+++
# Guide
First paragraph.
"""


def test_toml_and_line_offset():
    doc = Document.parse("docs/Guide.md", TEXT)
    assert doc.date == "2026-12-02"
    assert doc.first_line == 9
    assert doc.supersedes == ("docs/Old.md",)
    assert doc.body == "# Guide\nFirst paragraph.\n"
    assert replace(doc, status="validated").status == "validated"
    assert replace(doc, status="superseded").status == "superseded"


@pytest.mark.parametrize("key", ["status", "compartment", "source", "date", "owner"])
def test_no_implicit_defaults(key):
    with pytest.raises(ValueError):
        Document.parse(
            "guide.md",
            "".join(line for line in TEXT.splitlines(keepends=True) if not line.startswith(key)),
        )


@pytest.mark.parametrize(
    "edit",
    [
        {"status": "confidential"},
        {"status": "trusted"},
        {"owner": " "},
        {"compartment": "president-only"},
        {"compartment": "team"},
        {"compartment": "never-indexed"},
        {"compartment": "PUBLIC"},
        {"date": "2026-02-29"},
        {"date": "20261202"},
        {"body": " "},
        {"path": "../notes.md"},
        {"path": "/tmp/notes.md"},
        {"source": ""},
        {"source": "docs/../notes.md"},
        {"source": "docs/.hidden.md"},
        {"supersedes": ("guide.md",)},
        {"supersedes": ("old.md", "old.md")},
    ],
)
def test_invalid_document_rejected_even_for_direct_construction(edit):
    with pytest.raises(ValueError):
        replace(Document.parse("guide.md", TEXT), **edit)


def test_header_cannot_be_overridden_or_silently_ignored():
    with pytest.raises(ValueError):
        Document.parse("guide.md", TEXT, metadata={"compartment": "public"})
    with pytest.raises(ValueError):
        Document.parse("guide.md", TEXT.split("#")[0].rstrip("+\n"))
    with pytest.raises(ValueError):
        Document.parse("guide.md", TEXT.replace("owner", "extra"))
    with pytest.raises(ValueError):
        Document.parse("guide.md", "# Missing header")
    with pytest.raises(ValueError):
        Document.parse("guide.md", "---\nstatus: confidential\n---\nBody", metadata={})
    with pytest.raises(TypeError):
        Document.parse("guide.md", TEXT.replace('["docs/Old.md"]', '"docs/Old.md"'))
