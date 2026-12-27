"""Fixed public questions with expected evidence in the first result."""

from __future__ import annotations

from dataclasses import dataclass

from .index import Search


@dataclass(frozen=True, slots=True)
class Case:
    question: str
    path: str
    heading: str
    evidence: str


CASES = (
    Case(
        "What is the rubric row score?",
        "docs/VA-12-EVAL-GRID.md",
        "Pass thresholds",
        "Every rubric row must score **1.000**.",
    ),
    Case(
        "What is the ghost token after cancellation?",
        "docs/VA-12-EVAL-GRID.md",
        "(c) Barge-in and history trim",
        "The ghost token is not written to the socket",
    ),
    Case(
        "What is the allowed concurrent callers range?",
        "docs/VA-18-LOAD-REPORT.md",
        "Reproduce",
        "Allowed range 1 to 48",
    ),
    Case(
        "What do reports store for caller phones?",
        "docs/VA-18-LOAD-REPORT.md",
        "Isolation method",
        "Reports store the salted SHA-256 caller",
    ),
    Case(
        "What is the default budget in characters?",
        "docs/VA-24-SPEECH-QUALITY.md",
        "Lint rules",
        "**420 characters**",
    ),
    Case(
        "How is a grouped number split?",
        "docs/VA-24-SPEECH-QUALITY.md",
        "Numbers",
        "A grouped number that would have to be split is dropped whole",
    ),
    Case(
        "Quel alias pour les Açores ?",
        "docs/VA-24-SPEECH-QUALITY.md",
        "Pronunciation table",
        "| en | Açores | Azores |",
    ),
    Case(
        "What is the histogram retained window?",
        "docs/VA-28-OBSERVABILITY.md",
        "Histogram",
        "The window keeps the latest 4096 observations.",
    ),
    Case(
        "What is captain_number_guard_redactions_total?",
        "docs/VA-28-OBSERVABILITY.md",
        "Metrics",
        "Digit runs removed by the spoken-number guard",
    ),
    Case(
        "What is the filler threshold?",
        "docs/VA-34-CHAOS-ISOLATION.md",
        "Slow model",
        "The filler threshold for this mode is 2 seconds.",
    ),
    Case(
        "Which callers share JsonMemoryStore?",
        "docs/VA-34-CHAOS-ISOLATION.md",
        "Cross-caller isolation",
        "Three synthetic callers, A, B, and C",
    ),
    Case(
        "Which tool raises TimeoutError?",
        "docs/VA-34-CHAOS-ISOLATION.md",
        "Track 1 tool timeout and status 500",
        "The injected tool raises `TimeoutError`",
    ),
)


def failures(index: Search) -> list[str]:
    missed = []
    for case in CASES:
        hits = index.find(case.question, limit=1)
        if not hits or not (
            hits[0].path == case.path
            and hits[0].source == case.path
            and hits[0].section.split(" / ")[-1] == case.heading
            and case.evidence in hits[0].text
        ):
            missed.append(case.question)
    return missed
