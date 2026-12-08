"""Offline corpus: Captain persona lines and in-repo film fixtures.

Persona lines come from ``voice_ai.persona`` spoken refusals. Film lines are
the ``text`` fields of JSON fixtures whose names start with ``film_``.
Snapshot metadata, including any source URL, is not spoken and is not linted.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from voice_ai.persona.guard import MONEY_REFUSALS
from voice_ai.speech_qa.language import soft_lang
from voice_ai.speech_qa.lint import (
    DEFAULT_MAX_CHARS,
    DEFAULT_MAX_WORDS,
    SpeechIssue,
    SpeechLint,
    SpeechQualityLinter,
    _split_sentences,
    require_budget,
)

_FILENAME_LANG = re.compile(r"\.(en|fr)\.json$", re.IGNORECASE)
_FR_WORDS = re.compile(
    r"\b(le|la|les|des|une|un|du|au|aux|est|et|vers|quitte|arrivée|départ|"
    r"milles|jours|bateau|dans|pour|avec|étape)\b",
    re.IGNORECASE,
)
_EN_WORDS = re.compile(
    r"\b(the|and|of|to|from|boat|left|arrival|miles|day|days|then|with)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class SpeechSample:
    """One spoken turn collected for the audit."""

    kind: str
    language: str
    source: str
    sample_id: str
    text: str
    is_narrative: bool = False


@dataclass(frozen=True, slots=True)
class SampleResult:
    """Lint outcome for one sample. The spoken text is not repeated."""

    sample: SpeechSample
    lint: SpeechLint


@dataclass(frozen=True, slots=True)
class AuditReport:
    """Pass/fail rollup. ``network_calls`` is always 0: this tool has no client."""

    results: tuple[SampleResult, ...]
    network_calls: int = 0

    @property
    def passed(self) -> int:
        return sum(1 for item in self.results if item.lint.ok)

    @property
    def failed(self) -> int:
        return len(self.results) - self.passed

    @property
    def exit_code(self) -> int:
        return 0 if self.failed == 0 else 1


def repository_root() -> Path:
    """Return the repository root that contains this package."""

    return Path(__file__).resolve().parents[2]


def guess_lang(text: str) -> str:
    """Guess ``en`` or ``fr`` from function words. English wins ties."""

    french = len(_FR_WORDS.findall(text))
    english = len(_EN_WORDS.findall(text))
    if french > english:
        return "fr"
    return "en"


def _filename_lang(path: Path) -> str | None:
    match = _FILENAME_LANG.search(path.name)
    if match is None:
        return None
    return match.group(1).lower()


def extract_film_chapters(
    payload: object,
    *,
    language: str | None = None,
    is_narrative: bool = False,
) -> tuple[SpeechSample, ...]:
    """Return chapter ``text`` fields in document order.

    ``language`` is the default inherited from a ``film_chapters.{en,fr}.json``
    name. A ``lang`` field or an ``en`` / ``fr`` branch overrides it.
    ``is_narrative`` marks chapters from narrative/written fixtures (e.g.
    ``film_integral_written_*.json``) which are spoken sentence-by-sentence.
    """

    found: list[SpeechSample] = []

    def add(chapters: list[object], lang: str | None) -> None:
        for index, chapter in enumerate(chapters):
            if not isinstance(chapter, dict):
                continue
            text = chapter.get("text")
            if not isinstance(text, str):
                continue
            chapter_id = chapter.get("id")
            if isinstance(chapter_id, str) and chapter_id.strip():
                sample_id = chapter_id.strip()
            else:
                sample_id = f"chapter-{index}"
            resolved = lang or guess_lang(text)
            found.append(
                SpeechSample(
                    kind="film",
                    language=resolved,
                    source="",
                    sample_id=sample_id,
                    text=text,
                    is_narrative=is_narrative,
                )
            )

    def walk(node: object, lang: str | None) -> None:
        if isinstance(node, list):
            if node and all(
                isinstance(item, dict) and isinstance(item.get("text"), str) for item in node
            ):
                add(node, lang)
                return
            for child in node:
                walk(child, lang)
            return
        if not isinstance(node, dict):
            return
        local = lang
        declared = soft_lang(node.get("lang"))
        if declared is not None:
            local = declared
        for key, child in node.items():
            if key in {"en", "fr"} and isinstance(child, (dict, list)):
                walk(child, key)
        chapters = node.get("chapters")
        if isinstance(chapters, list):
            add(chapters, local)
        for key, child in node.items():
            if key in {"en", "fr", "chapters"}:
                continue
            walk(child, local)

    walk(payload, soft_lang(language) if language is not None else None)
    return tuple(found)


def _persona_samples() -> tuple[SpeechSample, ...]:
    return (
        SpeechSample(
            kind="persona",
            language="en",
            source="voice_ai/persona/guard.py",
            sample_id="money-refusal",
            text=MONEY_REFUSALS["en"],
        ),
        SpeechSample(
            kind="persona",
            language="fr",
            source="voice_ai/persona/guard.py",
            sample_id="money-refusal",
            text=MONEY_REFUSALS["fr"],
        ),
    )


def _film_paths(root: Path) -> list[Path]:
    paths: list[Path] = []
    for path in root.rglob("*.json"):
        if any(part.startswith(".") or part == "__pycache__" for part in path.parts):
            continue
        if not path.is_file():
            continue
        name = path.name.lower()
        if name.startswith("film_"):
            paths.append(path)
    return sorted(paths, key=lambda item: item.relative_to(root).as_posix())


def _is_narrative_fixture(path: Path) -> bool:
    """Return True if the fixture is a narrative/written film (spoken sentence-by-sentence)."""
    return "integral_written" in path.name.lower()


def load_samples(root: Path | None = None) -> tuple[SpeechSample, ...]:
    """Load persona refusals and every in-repo ``film_*.json`` chapter."""

    base = repository_root() if root is None else Path(root)
    if not base.is_dir():
        raise ValueError(f"audit root is not a directory: {base}")
    samples = list(_persona_samples())
    for path in _film_paths(base):
        relative = path.relative_to(base).as_posix()
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid film fixture: {relative}") from exc
        inherited = _filename_lang(path)
        is_narrative = _is_narrative_fixture(path)
        for chapter in extract_film_chapters(payload, language=inherited, is_narrative=is_narrative):
            samples.append(
                SpeechSample(
                    kind=chapter.kind,
                    language=chapter.language,
                    source=relative,
                    sample_id=chapter.sample_id,
                    text=chapter.text,
                    is_narrative=chapter.is_narrative,
                )
            )
    return tuple(samples)


def _lint_narrative_chapter(
    linter: SpeechQualityLinter,
    text: str,
    language: str,
    max_words: int,
    max_chars: int,
) -> SpeechLint:
    """Lint a narrative chapter: all checks on full text, length check per sentence."""
    # Run all checks on full text
    full_lint = linter.lint(text, language)

    # For narrative chapters, replace length check with per-sentence check
    if not full_lint.issues:
        return full_lint

    # Filter out length issues from full text
    non_length_issues = tuple(
        issue for issue in full_lint.issues if issue.code != "length"
    )

    # Check length per sentence
    sentences = _split_sentences(text)
    length_issues: list[SpeechIssue] = []
    for sentence in sentences:
        if not sentence.strip():
            continue
        sentence_lint = linter.lint(sentence, language)
        for issue in sentence_lint.issues:
            if issue.code == "length":
                length_issues.append(issue)

    # Combine non-length issues from full text with per-sentence length issues
    all_issues = tuple(sorted(non_length_issues + tuple(length_issues), key=lambda i: (i.start, i.code, i.end)))

    return SpeechLint(
        language=full_lint.language,
        word_count=full_lint.word_count,
        char_count=full_lint.char_count,
        max_words=full_lint.max_words,
        max_chars=full_lint.max_chars,
        issues=all_issues,
    )


def audit_repository(
    root: Path | None = None,
    *,
    max_words: int = DEFAULT_MAX_WORDS,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> AuditReport:
    """Lint the offline corpus. This function does not touch the network."""

    word_budget, char_budget = require_budget(max_words, max_chars)
    linter = SpeechQualityLinter(max_words=word_budget, max_chars=char_budget)
    results = []
    for sample in load_samples(root):
        if sample.is_narrative:
            lint = _lint_narrative_chapter(linter, sample.text, sample.language, word_budget, char_budget)
        else:
            lint = linter.lint(sample.text, sample.language)
        results.append(SampleResult(sample=sample, lint=lint))
    return AuditReport(results=tuple(results), network_calls=0)
