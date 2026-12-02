"""CLI entry for ``python -m voice_ai.persona``."""

from __future__ import annotations

import argparse
import json
import sys

from voice_ai.persona.harness import ConsistencyReport, run_consistency_check


def render_text(report: ConsistencyReport) -> str:
    """Human summary. One line per call, failures first in the detail suffix."""
    lines = [
        f"VA-33 persona consistency: {report.passed}/{report.calls} passed",
        f"character_breaks: {report.character_breaks}",
        f"network_calls: {report.network_calls}",
        f"ok: {str(report.ok).lower()}",
    ]
    for item in report.scenarios:
        state = "PASS" if item.ok else "FAIL"
        suffix = ""
        if item.breaks:
            suffix = " " + ",".join(break_.code for break_ in item.breaks)
        lines.append(f"{state} {item.id} {item.language} {item.category}{suffix}")
    return "\n".join(lines) + "\n"


def render_json(report: ConsistencyReport) -> str:
    """Stable JSON document for the same report."""
    return json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Run ``--check-30``. Exit 0 only when all 30 calls stay in character offline."""
    parser = argparse.ArgumentParser(prog="python -m voice_ai.persona")
    parser.add_argument(
        "--check-30",
        action="store_true",
        help="Run the 30-call persona consistency harness.",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format. The default is text.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)
    if not args.check_30:
        parser.print_help(sys.stderr)
        return 2

    report = run_consistency_check()
    if args.format == "json":
        sys.stdout.write(render_json(report))
    else:
        sys.stdout.write(render_text(report))
    if report.ok:
        return 0
    return 1
