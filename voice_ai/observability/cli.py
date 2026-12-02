"""CLI entry for ``python -m voice_ai.observability``."""

from __future__ import annotations

import argparse
import sys

from voice_ai.observability.diagnostics import build_sample_report


def main(argv: list[str] | None = None) -> int:
    """Print the offline sample report. Exit 0 when the SLO passes.

    The command does not open a socket. ``--sample-report`` is required.
    ``--format`` is ``text`` (default), ``json``, or ``markdown``.
    """
    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.observability",
        description=(
            "Offline OpenMetrics self-check for the Captain. "
            "Print a compact SLO summary. No network calls are made."
        ),
    )
    parser.add_argument(
        "--sample-report",
        action="store_true",
        help="Print the in-process SLO summary and exit.",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "markdown"),
        default="text",
        help="Output format. Default: text.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)
    if not args.sample_report:
        print("pass --sample-report to run the offline self-check", file=sys.stderr)
        return 2
    report = build_sample_report()
    sys.stdout.write(report.render(args.output_format))
    return 0 if report.slo_passed else 1
