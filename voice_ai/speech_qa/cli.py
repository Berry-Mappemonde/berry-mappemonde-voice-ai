"""CLI entry for ``python -m voice_ai.speech_qa``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from voice_ai.speech_qa.corpus import AuditReport, audit_repository
from voice_ai.speech_qa.lexicon import LEXICON
from voice_ai.speech_qa.lint import DEFAULT_MAX_CHARS, DEFAULT_MAX_WORDS


def render_report(report: AuditReport) -> str:
    """Markdown pass/fail table. Sample text is omitted so a URL cannot leak."""

    lines = [
        "# VA-24 speech-quality audit",
        "",
        f"samples: {len(report.results)}",
        f"passed: {report.passed}",
        f"failed: {report.failed}",
        "network_calls: 0",
        f"lexicon_entries: {len(LEXICON)}",
        "",
        "| Result | Kind | Lang | Source | Id | Issues |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in report.results:
        codes = []
        for issue in item.lint.issues:
            if issue.code not in codes:
                codes.append(issue.code)
        rendered_codes = ", ".join(codes) if codes else "-"
        status = "pass" if item.lint.ok else "fail"
        sample = item.sample
        lines.append(
            f"| {status} | {sample.kind} | {sample.language} | {sample.source} "
            f"| {sample.sample_id} | {rendered_codes} |"
        )
    lines.append("")
    if report.failed == 0:
        lines.append("All samples passed.")
    else:
        lines.append("One or more samples failed.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Print the audit summary. Exit 1 when any sample fails. Exit 2 on bad arguments."""

    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.speech_qa",
        description=(
            "Lint in-repo Captain persona lines and film narration fixtures. "
            "The run is offline: it does not call ElevenLabs, Twilio, or any URL."
        ),
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Repository root to scan for film_*.json fixtures. Defaults to this repo.",
    )
    parser.add_argument(
        "--max-words",
        type=int,
        default=DEFAULT_MAX_WORDS,
        help=f"Word budget for one spoken turn (default {DEFAULT_MAX_WORDS}).",
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=DEFAULT_MAX_CHARS,
        help=f"Character budget for one spoken turn (default {DEFAULT_MAX_CHARS}).",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return 2 if code is None else int(code)

    try:
        report = audit_repository(
            args.root,
            max_words=args.max_words,
            max_chars=args.max_chars,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    sys.stdout.write(render_report(report))
    return report.exit_code
