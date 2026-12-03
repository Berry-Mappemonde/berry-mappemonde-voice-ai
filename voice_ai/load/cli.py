"""CLI entry for ``python -m voice_ai.load``."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from voice_ai.load.plan import MAX_CALLERS, SCENARIOS
from voice_ai.load.report import JSON_SENTINEL, render_json, render_markdown
from voice_ai.load.runner import run_load


def main(argv: list[str] | None = None) -> int:
    """Run the harness, print Markdown and JSON, and return the process status."""

    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.load",
        description=(
            "Drive concurrent simulated callers against the in-process Captain. "
            "Uses a fake LLM and local snapshots. Prints a Markdown summary and a JSON report."
        ),
    )
    parser.add_argument(
        "--callers",
        type=int,
        default=20,
        help=f"Concurrent simulated callers (default 20, maximum {MAX_CALLERS}).",
    )
    parser.add_argument(
        "--json",
        metavar="PATH",
        default=None,
        help="Also write the JSON report to PATH.",
    )
    parser.add_argument(
        "--markdown",
        metavar="PATH",
        default=None,
        help="Also write the Markdown summary to PATH.",
    )
    parser.add_argument(
        "--scenario",
        action="append",
        choices=SCENARIOS,
        dest="scenarios",
        default=None,
        help="Run one scenario. Repeat to run several. The default runs every scenario.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)

    try:
        report = asyncio.run(run_load(callers=args.callers, scenarios=args.scenarios))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    markdown = render_markdown(report)
    payload = render_json(report)
    try:
        if args.markdown is not None:
            _write(args.markdown, markdown)
        if args.json is not None:
            _write(args.json, payload)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    sys.stdout.write(markdown)
    if not markdown.endswith("\n"):
        sys.stdout.write("\n")
    sys.stdout.write(JSON_SENTINEL + "\n")
    sys.stdout.write(payload)
    return report.exit_code


def _write(path: str, text: str) -> None:
    destination = Path(path)
    parent = destination.parent
    if parent != Path("") and not parent.exists():
        raise ValueError(f"directory does not exist: {parent}")
    destination.write_text(text, encoding="utf-8")
