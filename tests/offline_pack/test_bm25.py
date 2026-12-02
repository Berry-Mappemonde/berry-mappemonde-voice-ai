"""Tokenizer, BM25, and language boost. No network."""

from __future__ import annotations

import pytest

from voice_ai.offline_pack import LANGUAGE_BOOST, OfflineKnowledgeRetriever
from voice_ai.offline_pack.bm25 import BM25Index, tokenize
from voice_ai.offline_pack.dataset import KnowledgePassage


def test_tokenizer_folds_accents_and_grouped_digits():
    assert tokenize("Départ officiel") == ("depart", "officiel")
    assert tokenize("Pointe-à-Pitre") == ("pointe", "a", "pitre")
    assert tokenize("l'équipage") == ("l", "equipage")
    assert tokenize("38,747") == ("38747",)
    assert tokenize("38 747") == ("38747",)
    assert tokenize("2027-05-15") == ("2027", "05", "15")


def test_bm25_prefers_the_rare_term_and_the_shorter_document():
    index = BM25Index(
        [
            tokenize("alpha beta"),
            tokenize("alpha gamma gamma gamma"),
            tokenize("alpha " + " filler" * 40),
        ]
    )
    assert index.score(1, ("gamma",)) > index.score(0, ("gamma",))
    assert index.score(0, ("beta",)) > index.score(1, ("beta",))
    short = index.score(0, ("alpha",))
    long = index.score(2, ("alpha",))
    assert short > long
    assert index.score(0, ("alpha", "alpha")) == short
    assert index.score(0, ()) == 0.0


def test_language_boost_breaks_an_equal_tie():
    passage = KnowledgePassage(
        id="alpha",
        topic="note",
        title_en="Alpha",
        title_fr="Alpha",
        text_en="Alpha marker stays here.",
        text_fr="Alpha marker stays here.",
        keywords_en=("alpha marker",),
        keywords_fr=("alpha marker",),
        facts={},
    )
    retriever = OfflineKnowledgeRetriever((passage,))
    plain = retriever.retrieve("alpha", k=1)
    boosted = retriever.retrieve("alpha", k=1, language="en", filter_language=False)
    french = retriever.retrieve("alpha", k=1, language="fr", filter_language=False)
    assert plain.passages[0].language == "en"
    assert boosted.passages[0].language == "en"
    assert boosted.passages[0].score == plain.passages[0].score * LANGUAGE_BOOST
    assert french.passages[0].language == "fr"
    assert french.passages[0].text == passage.text_fr
    assert french.passages[0].text_en == passage.text_en
    filtered = retriever.retrieve("alpha", k=1, language="fr-FR")
    assert filtered.language == "fr"
    assert filtered.passages[0].language == "fr"


def test_empty_query_returns_official_facts_and_no_hits(retriever):
    found = retriever.retrieve("???", k=2, language="en")
    assert found.passages == ()
    assert found.facts["route_nm"] == 38747
    assert found.facts["crew_count"] == 6
    assert found.facts["departure_date"] == "2027-05-15"
    assert "39384" not in str(found.facts)
    assert "2026" not in str(found.facts)


def test_arguments_are_rejected(retriever):
    with pytest.raises(TypeError):
        retriever.retrieve(None)
    with pytest.raises(TypeError):
        retriever.retrieve("route", k=True)
    with pytest.raises(ValueError):
        retriever.retrieve("route", k=0)
    with pytest.raises(ValueError):
        retriever.retrieve("route", language="es")
    with pytest.raises(ValueError):
        retriever.retrieve("route", language="")
    with pytest.raises(ValueError):
        OfflineKnowledgeRetriever(())


def test_search_matches_retrieve(retriever):
    left = retriever.search("Papeete", k=2, language="en-US")
    right = retriever.retrieve("Papeete", k=2, language="en-US")
    assert [item.id for item in left.passages] == [item.id for item in right.passages]
    assert [item.score for item in left.passages] == [item.score for item in right.passages]
    assert left.passages[0].id == "stop-papeete"
    assert left.passages[0].language == "en"
