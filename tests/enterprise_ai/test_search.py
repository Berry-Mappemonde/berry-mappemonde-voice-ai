"""Exercise citations, the public boundary and the first-result quality gate."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace

import pytest

from enterprise_ai import public
from enterprise_ai.__main__ import main
from enterprise_ai.chunks import split
from enterprise_ai.evaluation import CASES, failures
from enterprise_ai.index import StaleIndexError, build, open_index
from enterprise_ai.knowledge import Document
from enterprise_ai.public import SOURCES, Corpus, head, read_corpus

REVISION = "b" * 40


def document(path="guide.md", body="A lighthouse.", status="draft"):
    return Document(
        path=path,
        body=body,
        owner="Editorial team",
        source=path,
        date="2026-12-02",
        status=status,
        compartment="public",
    )


def test_verbatim_lines_nested_titles_and_fenced_code():
    body = (
        "Opening.\r\n\r\n# Guide\r\n## Section ##\r\n"
        "  Équipage.\r\n````text\r\n# Literal\r\n```\r\n## Still code\r\n````\r\n"
        "### Detail\r\n~~~\r\n# Example\r\n~~~\r\n## Section\r\nLast line."
    )
    doc = replace(document(body=body), first_line=8)
    passages = list(split(doc))
    assert passages == list(split(doc))
    assert [p.section for p in passages] == [
        "(preamble)", "Guide / Section", "Guide / Section / Detail", "Guide / Section",
    ]
    assert passages[1].text.startswith("  Équipage.\r\n")
    assert passages[1].citation == "guide.md#L12-L17"
    assert passages[3].citation == "guide.md#L23-L23"
    for p in passages:
        lines = body.splitlines(keepends=True)
        assert p.text == "".join(lines[p.first_line - 8 : p.last_line - 7])
        assert (p.path, p.source, p.status, p.compartment, p.date) == (
            "guide.md", "guide.md", "draft", "public", "2026-12-02",
        )


def test_filters_and_status_priority_before_limit(tmp_path):
    docs = (
        document("archive.md", "Équipage " * 20, "superseded"),
        document("draft.md", "Équipage " * 10),
        document("guide.md", "Un équipage à bord.", "validated"),
    )
    build(tmp_path, Corpus(REVISION, docs))
    with open_index(tmp_path, REVISION) as index:
        assert [p.status for p in index.find("equipage")] == [
            "validated", "draft", "superseded",
        ]
        assert index.find("équipage", limit=1)[0].path == "guide.md"
        assert index.find("équipage", status="superseded")[0].path == "archive.md"
        assert index.find("équipage", path="draft.md")[0].status == "draft"
        assert not index.find("equipage", status="draft", path="archive.md")
        assert not index.find("equipage", path="' OR 1=1 --")
        assert not index.find('equipage" OR missing*')
        assert not index.find("! * ?")
        assert not index.find("archive.md")
        with pytest.raises(ValueError):
            index.find("equipage", status="confidential")
        with pytest.raises(ValueError):
            index.find("equipage", limit=-1)
        with pytest.raises(sqlite3.OperationalError):
            index._db.execute("UPDATE stamp SET version = 0")


def test_index_is_revision_bound_and_never_overwritten(tmp_path):
    corpus = Corpus(REVISION, (document(),))
    output = build(tmp_path, corpus)
    assert output.name == "public.sqlite3"
    assert list(tmp_path.iterdir()) == [output]
    with pytest.raises(FileExistsError):
        build(tmp_path, corpus)
    with pytest.raises(StaleIndexError, match="stale index"), open_index(tmp_path, "f" * 40):
        pytest.fail("stale results exposed")
    with sqlite3.connect(output) as db:
        db.execute("UPDATE stamp SET compartment = 'other'")
    db.close()
    with pytest.raises(ValueError, match="compartment"), open_index(tmp_path, REVISION):
        pytest.fail("wrong compartment opened")


def test_invalid_input_never_publishes_a_partial_index(tmp_path):
    with pytest.raises(ValueError, match="duplicate"):
        build(tmp_path, Corpus(REVISION, (document(), document())))
    with pytest.raises(ValueError, match="commit"):
        build(tmp_path, Corpus("HEAD", (document(),)))
    with pytest.raises(ValueError, match="missing"), open_index(tmp_path, REVISION):
        pytest.fail("read created an index")
    assert not list(tmp_path.iterdir())


def test_source_mismatch_aborts_before_any_blob_is_read(monkeypatch):
    calls = []

    def wrong_tree(*args):
        calls.append(args[0])
        return "120000 blob invalid\tdocs/Unknown.md\n"

    monkeypatch.setattr(public, "_git", wrong_tree)
    with pytest.raises(ValueError, match="public sources changed"):
        read_corpus(REVISION)
    assert calls == ["ls-tree"]


def test_missing_source_is_empty_reported_and_fails_evaluation(tmp_path, monkeypatch):
    path = "docs/VA-24-SPEECH-QUALITY.md"
    monkeypatch.setitem(SOURCES, path, replace(SOURCES[path], source=""))
    corpus = read_corpus(head())
    assert corpus.missing_sources == (path,)
    build(tmp_path, corpus)
    with open_index(tmp_path, corpus.commit) as index:
        assert index.summary()["missing_sources"] == [{"path": path, "source": ""}]
        assert not index.find("Açores", path=path)
        assert failures(index) == [case.question for case in CASES if case.path == path]


def test_public_questions_and_every_quoted_line(tmp_path):
    corpus = read_corpus(head())
    build(tmp_path, corpus)
    with open_index(tmp_path, corpus.commit) as index:
        assert index.summary() == {
            "source_commit": corpus.commit,
            "compartment": "public",
            "documents": 5,
            "passage_count": 42,
            "missing_sources": [],
        }
        assert len(CASES) == 12
        assert failures(index) == []
        for doc in corpus.documents:
            lines = doc.body.splitlines(keepends=True)
            for p in split(doc):
                assert p.source == doc.path
                assert p.status == "draft"
                assert p.text == "".join(lines[p.first_line - 1 : p.last_line])


def test_cli_citation_and_seeded_failure(tmp_path, capsys, monkeypatch):
    options = ["--directory", str(tmp_path)]
    assert main([*options, "build"]) == 0
    assert json.loads(capsys.readouterr().out)["source_commit"] == head()
    assert main([*options, "search", "JsonMemoryStore hash_caller_id", "--status", "draft"]) == 0
    result = json.loads(capsys.readouterr().out)
    hit = result["passages"][0]
    assert hit["citation"].startswith("docs/VA-34-CHAOS-ISOLATION.md#L")
    assert hit["section"].endswith("Cross-caller isolation")
    assert "hash_caller_id" in hit["text"]
    assert hit["source"] == hit["path"]
    assert hit["compartment"] == "public"
    assert "answer" not in result
    assert main([*options, "evaluate"]) == 0
    assert json.loads(capsys.readouterr().out)["failures"] == []
    seeded = replace(CASES[0], evidence="absent!")
    monkeypatch.setattr("enterprise_ai.evaluation.CASES", (seeded,))
    assert main([*options, "evaluate"]) == 1
    assert json.loads(capsys.readouterr().out)["failures"] == [CASES[0].question]
