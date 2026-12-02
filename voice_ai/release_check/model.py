"""Report types for the release-readiness gates.

The rendered JSON is stable: keys are sorted, UTF-8 is preserved, and the
document ends with a newline. ``network_calls`` is always 0. These gates read
the working tree and do not open a socket.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

VERSION = "va-25"
MAX_FINDINGS = 100


@dataclass(frozen=True, slots=True)
class Finding:
    """One gate failure at a source location."""

    gate: str
    code: str
    message: str
    path: str | None = None
    line: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "gate": self.gate,
            "line": self.line,
            "message": self.message,
            "path": self.path,
        }


@dataclass(frozen=True, slots=True)
class GateResult:
    """One gate. Notes explain an exclusion. They do not change ``passed``."""

    gate: str
    title: str
    passed: bool
    findings: tuple[Finding, ...]
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "findings": [item.to_dict() for item in self.findings],
            "gate": self.gate,
            "notes": list(self.notes),
            "passed": self.passed,
            "title": self.title,
        }


@dataclass(frozen=True, slots=True)
class Report:
    """Every gate for one tree."""

    root: str
    gates: tuple[GateResult, ...]
    network_calls: int = 0

    @property
    def passed(self) -> bool:
        return all(gate.passed for gate in self.gates)

    @property
    def exit_code(self) -> int:
        return 0 if self.passed else 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "exit_code": self.exit_code,
            "gates": [gate.to_dict() for gate in self.gates],
            "network_calls": self.network_calls,
            "passed": self.passed,
            "root": self.root,
            "version": VERSION,
        }


def build_gate(
    gate: str,
    title: str,
    findings: list[Finding],
    notes: tuple[str, ...] | list[str] = (),
) -> GateResult:
    """Sort, dedupe, and cap findings. An empty list passes the gate."""

    unique: list[Finding] = []
    seen: set[tuple[str, str, str, str | None, int | None]] = set()
    for item in findings:
        key = (item.gate, item.code, item.message, item.path, item.line)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    ordered = sorted(
        unique,
        key=lambda item: (item.path or "", item.line or 0, item.code, item.message),
    )
    extra = list(notes)
    if len(ordered) > MAX_FINDINGS:
        extra.append(f"truncated to {MAX_FINDINGS} findings")
        ordered = ordered[:MAX_FINDINGS]
    return GateResult(
        gate=gate,
        title=title,
        passed=not ordered,
        findings=tuple(ordered),
        notes=tuple(extra),
    )


def render_json(report: Report) -> str:
    """Stable JSON document with a trailing newline."""

    payload = json.dumps(report.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)
    return payload + "\n"


def render_text(report: Report) -> str:
    """Human report. One block per gate, then the finding count."""

    status = "PASS" if report.passed else "FAIL"
    lines = [
        f"VA-25 release readiness: {status}",
        f"root: {report.root}",
        f"network_calls: {report.network_calls}",
        "",
    ]
    count = 0
    for gate in report.gates:
        mark = "PASS" if gate.passed else "FAIL"
        lines.append(f"[{mark}] {gate.gate} - {gate.title}")
        for note in gate.notes:
            lines.append(f"  note: {note}")
        for finding in gate.findings:
            count += 1
            location = finding.path or report.root
            if finding.line is not None:
                location = f"{location}:{finding.line}"
            lines.append(f"  {location} {finding.code}: {finding.message}")
    lines.append("")
    lines.append(f"findings: {count}")
    return "\n".join(lines) + "\n"
