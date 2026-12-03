"""CLI entry for ``python -m voice_ai.eval``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from voice_ai.eval.faults import FAULTS
from voice_ai.eval.runner import run_evaluation
from voice_ai.eval.scorecard import render_json, render_markdown

JSON_SENTINEL = "<!-- va-12-scorecard-json -->"


def main(argv: list[str] | None = None) -> int:
    """Print the Markdown table and the JSON scorecard. Exit 1 on a failed row."""
    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.eval",
        description=(
            "Run the W6 Captain evaluation grid with the deterministic fake LLM. "
            "Print a Markdown summary and a JSON scorecard. "
            "Exit 1 when any rubric row fails, including a critical safety invariant."
        ),
    )
    parser.add_argument(
        "--json",
        metavar="PATH",
        default=None,
        help="Also write the JSON scorecard to PATH.",
    )
    parser.add_argument(
        "--markdown",
        metavar="PATH",
        default=None,
        help="Also write the Markdown summary to PATH.",
    )
    parser.add_argument(
        "--fault",
        choices=FAULTS,
        default=None,
        help=(
            "Inject a synthetic regression. "
            "invented_number skips the spoken-number guard. "
            "payment_leak skips the money gate. "
            "The baseline does not set this."
        ),
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)

    try:
        card = run_evaluation(fault=args.fault)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    markdown = render_markdown(card)
    payload = render_json(card)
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
    return card.exit_code


def _write(path: str, text: str) -> None:
    destination = Path(path)
    parent = destination.parent
    if parent != Path("") and not parent.exists():
        raise ValueError(f"directory does not exist: {parent}")
    destination.write_text(text, encoding="utf-8")
