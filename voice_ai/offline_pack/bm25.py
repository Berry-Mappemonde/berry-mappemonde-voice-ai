"""Deterministic Okapi BM25 and the tokenizer used by the offline pack.

IDF is the Lucene form ``ln(1 + (N - df + 0.5) / (df + 0.5))``, so a term
that appears in every document still contributes a positive weight.
There is no randomness, no clock, and no network call.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence

# k1 saturates term frequency. b pulls long passages toward the average length.
K1 = 1.5
B = 0.75

_GROUPED_NUM_RE = re.compile(r"\b\d{1,3}(?:[ ,\u202f\u00a0]\d{3})+\b")
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def fold(text: str) -> str:
    """Case-fold and strip accents. Ligatures decompose under NFKD."""

    normalized = unicodedata.normalize("NFKD", str(text or "").casefold())
    return "".join(char for char in normalized if not unicodedata.combining(char))


def fold_text(text: str) -> str:
    """Fold ``text`` and collapse it to space-separated tokens."""

    folded = fold(text)
    return " ".join(_TOKEN_RE.findall(folded))


def tokenize(text: str) -> tuple[str, ...]:
    """Tokens for BM25.

    Grouped digits such as ``38,747`` or ``38 747`` become ``38747`` before
    the split, so a query can use the written expedition distance.
    ``2027-05-15`` stays three tokens (``2027``, ``05``, ``15``).
    """

    folded = fold(text)
    folded = _GROUPED_NUM_RE.sub(lambda match: re.sub(r"\D", "", match.group(0)), folded)
    return tuple(_TOKEN_RE.findall(folded))


class BM25Index:
    """Okapi BM25 over a fixed list of token documents."""

    def __init__(
        self,
        documents: Sequence[Sequence[str]],
        *,
        k1: float = K1,
        b: float = B,
    ) -> None:
        self.k1 = float(k1)
        self.b = float(b)
        self.tf = [Counter(document) for document in documents]
        self.dl = [sum(counts.values()) for counts in self.tf]
        self.n = len(self.tf)
        self.avgdl = (sum(self.dl) / self.n) if self.n else 0.0
        document_frequency: Counter[str] = Counter()
        for counts in self.tf:
            document_frequency.update(counts.keys())
        self.idf = {
            term: math.log(1.0 + (self.n - freq + 0.5) / (freq + 0.5))
            for term, freq in document_frequency.items()
        }

    def score(self, index: int, terms: Sequence[str]) -> float:
        """Score one document. Repeated query terms count once."""

        if self.n == 0 or not terms:
            return 0.0
        counts = self.tf[index]
        length = self.dl[index]
        average = self.avgdl or 1.0
        k1 = self.k1
        total = 0.0
        seen: set[str] = set()
        for term in terms:
            if term in seen:
                continue
            seen.add(term)
            freq = counts.get(term, 0)
            if freq == 0:
                continue
            numerator = freq * (k1 + 1.0)
            denominator = freq + k1 * (1.0 - self.b + self.b * length / average)
            total += self.idf[term] * numerator / denominator
        return total
