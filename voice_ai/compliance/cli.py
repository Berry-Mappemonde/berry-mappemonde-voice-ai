"""CLI entry for ``python -m voice_ai.compliance``."""

from __future__ import annotations

import argparse
import sys

from voice_ai.compliance.report import ComplianceReportGenerator


def main(argv: list[str] | None = None) -> int:
    """Run the offline compliance gate.

    ``--check`` prints a text or JSON summary. Exit 0 when every invariant
    passes, 1 when one fails, and 2 when the command line is rejected.
    The command does not open a socket.
    """
    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.compliance",
        description=(
            "Offline VA-27 compliance gate. "
            "Checks AI transparency, consent and opt-out, retention TTL, "
            "hashed-caller redaction, and the zero-payment-by-voice policy. "
            "Makes no network calls."
        ),
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run the offline compliance gate. Exit 0 on pass, 1 on fail.",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Summary format. Default: text.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)
    if not args.check:
        print("compliance check requires --check", file=sys.stderr)
        return 2

    generator = ComplianceReportGenerator()
    report = generator.generate()
    sys.stdout.write(generator.render(report, args.format))
    return 0 if report["passed"] else 1
