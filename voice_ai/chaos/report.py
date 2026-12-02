"""Text and JSON reports for the VA-34 chaos suite.

The report names checks and counts. It does not include caller ids, salts,
or host names.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from voice_ai.chaos.hosts import FORBIDDEN_HOSTS

CHECK_NAMES: tuple[str, ...] = (
    "websocket_drop",
    "tool_failure",
    "slow_llm",
    "caller_a_recall",
    "cross_caller_isolation",
    "zero_pii_storage",
)


@dataclass
class FaultResult:
    """One fault mode after the Captain has answered."""

    id: str
    passed: bool
    in_character: bool
    unhandled_exceptions: int
    spoken: str
    detail: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "detail": self.detail,
            "evidence": self.evidence,
            "id": self.id,
            "in_character": self.in_character,
            "passed": self.passed,
            "spoken": self.spoken,
            "unhandled_exceptions": self.unhandled_exceptions,
        }


@dataclass
class IsolationResult:
    """Three callers, Caller A's three-call recall, and the storage scan."""

    passed: bool
    caller_a_recall: bool
    cross_caller_isolated: bool
    zero_pii: bool
    caller_a_calls: int
    cross_caller_leaks: int
    raw_phone_numbers_stored: int
    pii_stored: bool
    deterministic: bool
    record_count: int
    unhandled_exceptions: int
    call_order: tuple[str, ...]
    steps: tuple[dict[str, Any], ...]
    problems: tuple[str, ...] = ()
    findings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "call_order": list(self.call_order),
            "caller_a_calls": self.caller_a_calls,
            "caller_a_recall": self.caller_a_recall,
            "cross_caller_isolated": self.cross_caller_isolated,
            "cross_caller_leaks": self.cross_caller_leaks,
            "deterministic": self.deterministic,
            "findings": list(self.findings),
            "passed": self.passed,
            "pii_stored": self.pii_stored,
            "problems": list(self.problems),
            "raw_phone_numbers_stored": self.raw_phone_numbers_stored,
            "record_count": self.record_count,
            "steps": [dict(step) for step in self.steps],
            "unhandled_exceptions": self.unhandled_exceptions,
            "zero_pii": self.zero_pii,
        }


@dataclass
class ChaosReport:
    """The whole suite: three fault modes, isolation, and the network count."""

    faults: tuple[FaultResult, ...]
    isolation: IsolationResult
    network_calls: int
    forbidden_calls: int
    forbidden_hosts_refused: int
    unhandled_exceptions: int

    def checks(self) -> tuple[tuple[str, bool], ...]:
        """The six acceptance checks, in report order."""

        by_id = {item.id: item.passed for item in self.faults}
        return (
            ("websocket_drop", by_id.get("websocket_drop", False)),
            ("tool_failure", by_id.get("tool_failure", False)),
            ("slow_llm", by_id.get("slow_llm", False)),
            ("caller_a_recall", self.isolation.caller_a_recall),
            ("cross_caller_isolation", self.isolation.cross_caller_isolated),
            ("zero_pii_storage", self.isolation.zero_pii),
        )

    @property
    def passed(self) -> bool:
        hosts_ok = self.forbidden_hosts_refused == len(FORBIDDEN_HOSTS) * 2
        return (
            self.unhandled_exceptions == 0
            and self.network_calls == 0
            and self.forbidden_calls == 0
            and hosts_ok
            and all(ok for _name, ok in self.checks())
            and self.isolation.passed
        )

    @property
    def exit_code(self) -> int:
        return 0 if self.passed else 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "exit_code": self.exit_code,
            "faults": [item.to_dict() for item in self.faults],
            "forbidden_calls": self.forbidden_calls,
            "forbidden_hosts_refused": self.forbidden_hosts_refused,
            "isolation": self.isolation.to_dict(),
            "network_calls": self.network_calls,
            "passed": self.passed,
            "suite": "va-34",
            "unhandled_exceptions": self.unhandled_exceptions,
        }


def render_json(report: ChaosReport) -> str:
    """One JSON document, keys sorted, ending in a newline."""

    return json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"


def render_text(report: ChaosReport) -> str:
    """A short deterministic summary. ``--format json`` prints :func:`render_json`."""

    lines = [
        "# VA-34 chaos and cross-caller isolation",
        "",
        f"network_calls: {report.network_calls}",
        f"forbidden_calls: {report.forbidden_calls}",
        f"unhandled_exceptions: {report.unhandled_exceptions}",
        f"forbidden_hosts_refused: {report.forbidden_hosts_refused}",
        "",
    ]
    for name, ok in report.checks():
        lines.append(f"{name}: {'pass' if ok else 'fail'}")
    lines.append("")
    lines.append("All checks passed." if report.passed else "Checks failed.")
    lines.append("")
    return "\n".join(lines)
