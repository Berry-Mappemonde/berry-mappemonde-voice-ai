"""CLI entry for ``python -m voice_ai.release_check``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from voice_ai.release_check.model import render_json, render_text
from voice_ai.release_check.runner import run_release_check


def main(argv: list[str] | None = None) -> int:
    """Print the release report. Exit 0 when every gate passes, 1 when one fails."""

    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.release_check",
        description=(
            "Run the offline VA-25 release gates: forbidden domains, "
            "zero money by phone, P0-3 expedition facts, setuptools package "
            "parity, and LICENSE/NOTICE provenance. "
            "Exit 0 when every gate passes and 1 when a gate fails. "
            "The command does not open a socket."
        ),
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Report format. text is the default. json is a stable document.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Repository root. Defaults to the checkout that contains this package.",
    )
    parser.add_argument(
        "--no-self-exclude",
        action="store_true",
        help=(
            "Require voice_ai.release_check in pyproject.toml. "
            "When that package is not listed, the default excludes only it "
            "and records the exclusion."
        ),
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 0 if code is None else int(code)

    report = run_release_check(args.root, exclude_self=not args.no_self_exclude)
    rendered = render_json(report) if args.format == "json" else render_text(report)
    sys.stdout.write(rendered)
    if not rendered.endswith("\n"):
        sys.stdout.write("\n")
    return report.exit_code
