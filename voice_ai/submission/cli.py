"""CLI entry for ``python -m voice_ai.submission``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from voice_ai.submission.render import render_json, render_markdown
from voice_ai.submission.validate import render_report_json, render_report_text, validate


def main(argv: list[str] | None = None) -> int:
    """Validate the pack or print the manifest. No socket is opened."""

    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.submission",
        description=(
            "Offline Devpost submission pack and freeze validator. "
            "Exit 0 when --validate passes, 1 when a gate fails, "
            "and 2 when the command is rejected. "
            "--manifest prints the deterministic paste. "
            "The command does not open a socket."
        ),
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--validate",
        action="store_true",
        help="Run the offline gates and exit 1 when any gate fails.",
    )
    group.add_argument(
        "--manifest",
        action="store_true",
        help="Print the deterministic Devpost manifest.",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json", "markdown"),
        default=None,
        help=(
            "validate: text (default) or json. "
            "manifest: markdown (default) or json. text is accepted as markdown."
        ),
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Tree whose LICENSE, MIT notice, and guide are read.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return _code(exc.code)

    if args.root is not None and not args.root.is_dir():
        print(f"not a directory: {args.root}", file=sys.stderr)
        return 2

    if args.validate:
        fmt = args.format or "text"
        if fmt not in {"text", "json"}:
            print("validate accepts --format text or json", file=sys.stderr)
            return 2
        report = validate(args.root)
        rendered = render_report_json(report) if fmt == "json" else render_report_text(report)
        sys.stdout.write(rendered)
        return report.exit_code

    fmt = args.format or "markdown"
    if fmt == "text":
        fmt = "markdown"
    if fmt not in {"markdown", "json"}:
        print("manifest accepts --format markdown or json", file=sys.stderr)
        return 2
    sys.stdout.write(render_json() if fmt == "json" else render_markdown())
    return 0


def _code(code: object) -> int:
    if code is None or not isinstance(code, int):
        return 2
    return code
