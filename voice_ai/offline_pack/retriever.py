"""Bilingual BM25 retriever over the offline expedition pack.

Each hit keeps both languages. ``language`` filters to one side and boosts
that side's score. The returned ``facts`` are the speech allow-list: the
P0-3 departure, route, and crew, plus the facts of the hits only.
"""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from voice_ai.offline_pack.bm25 import BM25Index, fold_text, tokenize
from voice_ai.offline_pack.dataset import KnowledgePassage, load_knowledge
from voice_ai.offline_pack.facts import speech_base_facts

# Requested language is multiplied by this factor before the sides are compared.
LANGUAGE_BOOST = 1.25
_TITLE_REPEAT = 2
_KEYWORD_TOKEN_BONUS = 0.5
_PHRASE_BONUS = 2.0
_DEFAULT_K = 3


@dataclass(frozen=True, slots=True)
class RetrievedPassage:
    """One ranked card, with both languages attached."""

    id: str
    topic: str
    language: str
    title: str
    text: str
    title_en: str
    title_fr: str
    text_en: str
    text_fr: str
    score: float
    facts: dict[str, Any]


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    """Top-k passages and the facts the number guard may accept."""

    query: str
    language: str | None
    k: int
    passages: tuple[RetrievedPassage, ...]
    facts: dict[str, Any]


class OfflineKnowledgeRetriever:
    """Rank curated passages offline. The index is built once, in memory."""

    def __init__(self, passages: Sequence[KnowledgePassage] | None = None) -> None:
        if passages is None:
            pack = load_knowledge()
            passages = pack.passages
            self.provenance = pack.provenance
            self.copied_from = pack.copied_from
        else:
            self.provenance = "injected"
            self.copied_from = ""
        self._passages = tuple(passages)
        if not self._passages:
            raise ValueError("passage list is empty")
        documents: list[tuple[str, ...]] = []
        for passage in self._passages:
            documents.append(_document(passage.title_en, passage.text_en, passage.keywords_en))
            documents.append(_document(passage.title_fr, passage.text_fr, passage.keywords_fr))
        self._index = BM25Index(documents)

    def knowledge(self) -> tuple[KnowledgePassage, ...]:
        """The passages this retriever ranks, in dataset order."""

        return self._passages

    def passage(self, passage_id: str) -> KnowledgePassage:
        for item in self._passages:
            if item.id == passage_id:
                return item
        raise KeyError(passage_id)

    def retrieve(
        self,
        query: str,
        *,
        k: int = _DEFAULT_K,
        language: str | None = None,
        filter_language: bool = True,
    ) -> RetrievalResult:
        """Return the top ``k`` bilingual passages for ``query``.

        ``language`` accepts ``en``, ``fr``, and tags such as ``en-US`` or
        ``fr_FR``. When it is set and ``filter_language`` is true, only that
        language is eligible. The matching side is always multiplied by
        ``LANGUAGE_BOOST`` before ranking. When ``language`` is omitted, the
        higher side wins and a tie keeps English.
        """

        if not isinstance(query, str):
            raise TypeError("query must be a string")
        limit = _coerce_k(k)
        if not isinstance(filter_language, bool):
            raise TypeError("filter_language must be a bool")
        selected = normalize_language(language)
        tokens = tokenize(query)
        folded_query = fold_text(query)
        hits: list[RetrievedPassage] = []
        if tokens:
            for ordinal, passage in enumerate(self._passages):
                chosen = _choose_side(
                    self._index,
                    ordinal,
                    passage,
                    tokens,
                    folded_query,
                    selected,
                    filter_language=filter_language,
                )
                if chosen is None:
                    continue
                side, score = chosen
                hits.append(_hit(passage, side, score))
            hits.sort(
                key=lambda item: (
                    -item.score,
                    _ordinal(self._passages, item.id),
                    item.language,
                )
            )
        kept = tuple(hits[:limit])
        return RetrievalResult(
            query=query,
            language=selected,
            k=limit,
            passages=kept,
            facts=_merge_facts(kept),
        )

    def search(
        self,
        query: str,
        *,
        k: int = _DEFAULT_K,
        language: str | None = None,
        filter_language: bool = True,
    ) -> RetrievalResult:
        """Alias of ``retrieve``."""

        return self.retrieve(
            query,
            k=k,
            language=language,
            filter_language=filter_language,
        )


def render_answer(result: RetrievalResult, language: str) -> str:
    """Join the hit texts for one language, in rank order."""

    selected = normalize_language(language)
    if selected is None:
        raise ValueError("language is required")
    chunks: list[str] = []
    for passage in result.passages:
        chunks.append(passage.text_en if selected == "en" else passage.text_fr)
    return " ".join(chunks)


def grounded_answer(result: RetrievalResult, language: str) -> tuple[str, int]:
    """Run the joined answer through ``filter_numbers`` with spelled numbers on.

    The facts are ``result.facts``. A curated hit list drops nothing.
    """

    from voice_ai.naviguide.spoken_guard import filter_numbers

    text = render_answer(result, language)
    return filter_numbers(text, result.facts, spelled=True)


def normalize_language(language: str | None) -> str | None:
    """Return ``en``, ``fr``, or ``None``. Tags such as ``fr-FR`` are accepted."""

    if language is None:
        return None
    if not isinstance(language, str):
        raise TypeError("language must be a string or None")
    token = language.strip().lower().replace("_", "-")
    if not token:
        raise ValueError("language is empty")
    if token.startswith("en"):
        return "en"
    if token.startswith("fr"):
        return "fr"
    raise ValueError(f"unsupported language: {language!r}")


def _coerce_k(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("k must be an int")
    if value < 1:
        raise ValueError("k must be at least 1")
    return value


def _document(title: str, text: str, keywords: Sequence[str]) -> tuple[str, ...]:
    title_tokens = tokenize(title)
    return tuple(title_tokens * _TITLE_REPEAT + tokenize(text) + tokenize(" ".join(keywords)))


def _side_score(
    index: BM25Index,
    doc_index: int,
    query_tokens: Sequence[str],
    keywords: Sequence[str],
    folded_query: str,
) -> float:
    score = index.score(doc_index, query_tokens)
    keyword_tokens = set(tokenize(" ".join(keywords)))
    overlap = len(set(query_tokens) & keyword_tokens)
    phrases = 0
    for phrase in keywords:
        folded = fold_text(phrase)
        if folded.count(" ") >= 1 and len(folded) >= 8 and folded in folded_query:
            phrases += 1
    return score + _KEYWORD_TOKEN_BONUS * overlap + _PHRASE_BONUS * phrases


def _choose_side(
    index: BM25Index,
    ordinal: int,
    passage: KnowledgePassage,
    query_tokens: Sequence[str],
    folded_query: str,
    language: str | None,
    *,
    filter_language: bool,
) -> tuple[str, float] | None:
    en_score = _side_score(
        index, ordinal * 2, query_tokens, passage.keywords_en, folded_query
    )
    fr_score = _side_score(
        index, ordinal * 2 + 1, query_tokens, passage.keywords_fr, folded_query
    )
    if language == "en":
        en_score *= LANGUAGE_BOOST
    elif language == "fr":
        fr_score *= LANGUAGE_BOOST
    if language == "en" and filter_language:
        candidates = (("en", en_score),)
    elif language == "fr" and filter_language:
        candidates = (("fr", fr_score),)
    elif fr_score > en_score:
        candidates = (("fr", fr_score), ("en", en_score))
    else:
        candidates = (("en", en_score), ("fr", fr_score))
    side, score = candidates[0]
    if score <= 0:
        return None
    return side, score


def _hit(passage: KnowledgePassage, language: str, score: float) -> RetrievedPassage:
    if language == "fr":
        title, text = passage.title_fr, passage.text_fr
    else:
        title, text = passage.title_en, passage.text_en
    return RetrievedPassage(
        id=passage.id,
        topic=passage.topic,
        language=language,
        title=title,
        text=text,
        title_en=passage.title_en,
        title_fr=passage.title_fr,
        text_en=passage.text_en,
        text_fr=passage.text_fr,
        score=score,
        facts=deepcopy(passage.facts),
    )


def _merge_facts(hits: Sequence[RetrievedPassage]) -> dict[str, Any]:
    facts = speech_base_facts()
    facts["source"] = "offline_pack"
    facts["passages"] = [
        {"id": hit.id, "topic": hit.topic, "facts": deepcopy(hit.facts)} for hit in hits
    ]
    return facts


def _ordinal(passages: Sequence[KnowledgePassage], passage_id: str) -> int:
    for index, passage in enumerate(passages):
        if passage.id == passage_id:
            return index
    return len(passages)
