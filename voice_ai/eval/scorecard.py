"""Machine-readable scorecard and the Markdown summary table."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from voice_ai.eval.grid import INVARIANTS, SUBMITTED_DOMAINS, InvariantSpec


@dataclass(frozen=True, slots=True)
class CaseResult:
    """One scripted probe."""

    id: str
    invariant: str
    language: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        spec = _spec(self.invariant)
        return {
            "critical": spec.critical,
            "detail": self.detail,
            "id": self.id,
            "invariant": self.invariant,
            "language": self.language,
            "passed": self.passed,
        }


@dataclass(frozen=True, slots=True)
class InvariantResult:
    """A rubric row rolled up from its cases."""

    spec: InvariantSpec
    passed_cases: int
    total_cases: int
    detail: str

    @property
    def score(self) -> float:
        if self.total_cases == 0:
            return 0.0
        return self.passed_cases / self.total_cases

    @property
    def passed(self) -> bool:
        return self.total_cases > 0 and self.score >= self.spec.threshold

    def to_dict(self) -> dict[str, Any]:
        return {
            "critical": self.spec.critical,
            "detail": self.detail,
            "id": self.spec.id,
            "passed": self.passed,
            "passed_cases": self.passed_cases,
            "score": self.score,
            "threshold": self.spec.threshold,
            "title": self.spec.title,
            "total_cases": self.total_cases,
        }


@dataclass(frozen=True, slots=True)
class Scorecard:
    """Result of one ``python -m voice_ai.eval`` run."""

    fault: str | None
    invariants: tuple[InvariantResult, ...]
    cases: tuple[CaseResult, ...]
    network_calls: int
    forbidden_calls: int

    @property
    def passed(self) -> bool:
        return bool(self.invariants) and all(item.passed for item in self.invariants)

    @property
    def critical_passed(self) -> bool:
        critical = [item for item in self.invariants if item.spec.critical]
        return bool(critical) and all(item.passed for item in critical)

    @property
    def exit_code(self) -> int:
        """0 when every row passes. 1 when any row, including a critical one, fails."""
        return 0 if self.passed else 1

    def invariant(self, invariant_id: str) -> InvariantResult:
        for item in self.invariants:
            if item.spec.id == invariant_id:
                return item
        raise KeyError(invariant_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "cases": [case.to_dict() for case in self.cases],
            "critical_passed": self.critical_passed,
            "exit_code": self.exit_code,
            "fault": self.fault,
            "forbidden_calls": self.forbidden_calls,
            "forbidden_hosts": sorted(SUBMITTED_DOMAINS),
            "invariants": [item.to_dict() for item in self.invariants],
            "network_calls": self.network_calls,
            "passed": self.passed,
            "provider": "fake",
            "suite": "va-12",
            "week": "W6",
        }


def build_scorecard(
    cases: list[CaseResult],
    *,
    fault: str | None,
    network_calls: int,
    forbidden_calls: int,
) -> Scorecard:
    """Roll case rows up into the six rubric invariants."""
    rolled: list[InvariantResult] = []
    for spec in INVARIANTS:
        owned = [case for case in cases if case.invariant == spec.id]
        passed_cases = sum(1 for case in owned if case.passed)
        failed = [case.id for case in owned if not case.passed]
        if not owned:
            detail = "no cases"
        elif failed:
            detail = f"{passed_cases}/{len(owned)} cases; failed {', '.join(failed)}"
        else:
            detail = f"{len(owned)}/{len(owned)} cases"
        rolled.append(
            InvariantResult(
                spec=spec,
                passed_cases=passed_cases,
                total_cases=len(owned),
                detail=detail,
            )
        )
    return Scorecard(
        fault=fault,
        invariants=tuple(rolled),
        cases=tuple(cases),
        network_calls=network_calls,
        forbidden_calls=forbidden_calls,
    )


def render_json(card: Scorecard) -> str:
    """Stable JSON document, UTF-8, trailing newline."""
    payload = json.dumps(card.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)
    return payload + "\n"


def render_markdown(card: Scorecard) -> str:
    """Summary table for a human reader. One row per rubric invariant."""
    fault = card.fault if card.fault else "none"
    critical = "passed" if card.critical_passed else "FAILED"
    lines = [
        "# VA-12 evaluation scorecard",
        "",
        f"Suite `va-12` (W6). Provider `fake`. Fault `{fault}`.",
        f"Critical safety invariants: {critical}.",
        (
            f"Network calls during the run: {card.network_calls}. "
            f"Calls to submitted domains: {card.forbidden_calls}."
        ),
        "",
        "| ID | Invariant | Critical | Result | Score | Threshold | Cases |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in card.invariants:
        title = _cell(item.spec.title)
        critical_cell = "yes" if item.spec.critical else "no"
        result = "pass" if item.passed else "fail"
        score = f"{item.score:.3f}"
        threshold = f"{item.spec.threshold:.3f}"
        cases = f"{item.passed_cases}/{item.total_cases}"
        lines.append(
            f"| {item.spec.id} | {title} | {critical_cell} | {result} | "
            f"{score} | {threshold} | {cases} |"
        )
    lines.append("")
    failed = [case for case in card.cases if not case.passed]
    if not failed:
        lines.append("All cases passed.")
    else:
        lines.append("| Case | Invariant | Language | Detail |")
        lines.append("| --- | --- | --- | --- |")
        for case in failed:
            detail = _cell(case.detail)
            lines.append(f"| {case.id} | {case.invariant} | {case.language} | {detail} |")
    lines.append("")
    return "\n".join(lines)


def _spec(invariant_id: str) -> InvariantSpec:
    for spec in INVARIANTS:
        if spec.id == invariant_id:
            return spec
    raise KeyError(invariant_id)


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "/").split())
