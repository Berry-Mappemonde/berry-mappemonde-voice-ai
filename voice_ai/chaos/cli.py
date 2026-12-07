"""CLI entry for ``python -m voice_ai.chaos``."""

from __future__ import annotations

import argparse
import sys

from voice_ai.chaos.report import render_json, render_text
from voice_ai.chaos.runner import run_chaos


def main(argv: list[str] | None = None) -> int:
    """Run the suite and print text or JSON. Exit 1 when a check fails."""

    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.chaos",
        description=(
            "Run the W5 chaos fault-injection and cross-caller isolation suite. "
            "The run is deterministic and does not place a call or open a socket."
        ),
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="Run the three fault modes and the three-caller isolation check.",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="text prints a short summary. json prints one object. The default is text.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)
    if not args.run:
        print("pass --run to run the suite", file=sys.stderr)
        return 2
    report = run_chaos()
    rendered = render_json(report) if args.format == "json" else render_text(report)
    sys.stdout.write(rendered)
    return report.exit_code
