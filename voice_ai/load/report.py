"""JSON and Markdown reports for one VA-18 run."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

SNAPSHOT_BUDGET_MS = 50.0
FIRST_TOKEN_BUDGET_MS = 200.0
JSON_SENTINEL = "<!-- va-18-load-json -->"


@dataclass
class ScenarioResult:
    """One scenario. ``problems`` is empty when it passed."""

    name: str
    passed: bool
    callers: int
    problems: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "callers": self.callers,
            "problems": list(self.problems),
            "metrics": self.metrics,
        }


@dataclass
class LoadReport:
    """The full harness result. Network attempts are hosts only."""

    callers: int
    scenarios: list[ScenarioResult]
    network: dict[str, Any] = field(default_factory=dict)
    budgets: dict[str, float] = field(
        default_factory=lambda: {
            "snapshot_read_ms": SNAPSHOT_BUDGET_MS,
            "first_token_ms": FIRST_TOKEN_BUDGET_MS,
        }
    )

    @property
    def passed(self) -> bool:
        if not self.scenarios or any(not scenario.passed for scenario in self.scenarios):
            return False
        if int(self.network.get("forbidden_calls", 0)) != 0:
            return False
        return int(self.network.get("network_calls", 0)) == 0

    @property
    def exit_code(self) -> int:
        return 0 if self.passed else 1

    def scenario(self, name: str) -> ScenarioResult:
        for item in self.scenarios:
            if item.name == name:
                return item
        raise KeyError(name)

    def to_dict(self) -> dict[str, Any]:
        return {
            "suite": "VA-18",
            "callers": self.callers,
            "passed": self.passed,
            "budgets": dict(self.budgets),
            "network": self.network,
            "scenarios": [scenario.to_dict() for scenario in self.scenarios],
        }


def render_json(report: LoadReport) -> str:
    """Pretty JSON with a trailing newline."""

    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def render_markdown(report: LoadReport) -> str:
    """A short Markdown summary a judge can read without the JSON."""

    status = "PASS" if report.passed else "FAIL"
    lines = [
        "# VA-18 load report",
        "",
        f"Result: **{status}**",
        "",
        f"Simulated callers: {report.callers}",
        "",
        "| Scenario | Result | Callers | Detail |",
        "| --- | --- | ---: | --- |",
    ]
    for scenario in report.scenarios:
        detail = _detail(scenario)
        result = "PASS" if scenario.passed else "FAIL"
        lines.append(f"| {scenario.name} | {result} | {scenario.callers} | {detail} |")
    lines.extend(
        [
            "",
            "## Latency",
            "",
            "| Metric | p50 | p95 | p99 | max | Budget |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    latency = _latency_scenario(report)
    lines.append(_latency_row("Snapshot read", latency, "snapshot_read_ms", SNAPSHOT_BUDGET_MS))
    lines.append(_latency_row("Snapshot tool", latency, "snapshot_tool_ms", SNAPSHOT_BUDGET_MS))
    lines.append(
        _latency_row("Fake-LLM first token", latency, "provider_first_token_ms", FIRST_TOKEN_BUDGET_MS)
    )
    lines.append(
        _latency_row(
            "WebSocket first token", latency, "first_token_ms", FIRST_TOKEN_BUDGET_MS, checked="p50"
        )
    )
    forbidden = int(report.network.get("forbidden_calls", 0))
    network_calls = int(report.network.get("network_calls", 0))
    lines.extend(
        [
            "",
            "## Network",
            "",
            f"Forbidden-domain attempts: {forbidden}",
            "",
            f"All refused network attempts: {network_calls}",
            "",
        ]
    )
    problems = [problem for scenario in report.scenarios for problem in scenario.problems]
    if problems:
        lines.append("## Problems")
        lines.append("")
        for problem in problems:
            lines.append(f"- {problem}")
        lines.append("")
    return "\n".join(lines)


def _latency_scenario(report: LoadReport) -> dict[str, Any]:
    for scenario in report.scenarios:
        if scenario.name == "latency":
            metrics = scenario.metrics
            if isinstance(metrics, dict):
                return metrics
    return {}


def _latency_row(
    label: str,
    metrics: dict[str, Any],
    key: str,
    budget: float,
    *,
    checked: str = "max",
) -> str:
    """One table row. ``checked`` names the column that the budget applies to."""

    limit = f"{budget:.0f} ms ({checked})"
    block = metrics.get(key)
    if not isinstance(block, dict):
        return f"| {label} | n/a | n/a | n/a | n/a | {limit} |"
    return (
        f"| {label} | {_ms(block.get('p50'))} | {_ms(block.get('p95'))} | "
        f"{_ms(block.get('p99'))} | {_ms(block.get('max'))} | {limit} |"
    )


def _ms(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "n/a"
    return f"{float(value):.3f} ms"


def _detail(scenario: ScenarioResult) -> str:
    metrics = scenario.metrics
    if scenario.name == "concurrency":
        return (
            f"leaks={metrics.get('leak_count', 'n/a')}, "
            f"cursors={metrics.get('distinct_cursors', 'n/a')}, "
            f"hashes={metrics.get('distinct_hashes', 'n/a')}, "
            f"sse={metrics.get('sse_events', 'n/a')}"
        )
    if scenario.name == "barge-in":
        return (
            f"ghosts={metrics.get('ghost_tokens', 'n/a')}, "
            f"exact_trims={metrics.get('exact_trims', 'n/a')}"
        )
    if scenario.name == "reconnect":
        return (
            f"restored={metrics.get('restored', 'n/a')}, "
            f"cursor_mismatches={metrics.get('cursor_mismatches', 'n/a')}"
        )
    if scenario.name == "payment":
        return (
            f"refusals={metrics.get('refusals', 'n/a')}, "
            f"llm_calls={metrics.get('llm_calls', 'n/a')}"
        )
    if scenario.name == "latency":
        read = metrics.get("snapshot_read_ms")
        token = metrics.get("provider_first_token_ms")
        read_p99 = read.get("p99") if isinstance(read, dict) else None
        token_p99 = token.get("p99") if isinstance(token, dict) else None
        return f"snapshot_p99={_ms(read_p99)}, first_token_p99={_ms(token_p99)}"
    if scenario.problems:
        return scenario.problems[0]
    return "ok"
