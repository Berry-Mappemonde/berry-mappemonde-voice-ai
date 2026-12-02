"""CLI for ``python -m voice_ai.integrator --audit``."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from voice_ai.integrator.audit import AuditError, SubpackageAudit


def main(argv: list[str] | None = None) -> int:
    """Print the package audit. Exit 0 when it is clean, 1 on drift, 2 on misuse."""
    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.integrator",
        description=(
            "Compare on-disk voice_ai packages and data files with "
            "[tool.setuptools] in pyproject.toml. "
            "Print a copy-pasteable snippet with --snippet. "
            "Reads the local checkout only."
        ),
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Compare packages and data globs with [tool.setuptools].",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Report format. Default: text.",
    )
    parser.add_argument(
        "--snippet",
        action="store_true",
        help="Include the [tool.setuptools] tables that match the tree.",
    )
    parser.add_argument(
        "--root",
        default=None,
        help="Repository root. Default: the checkout that contains this package.",
    )
    parser.add_argument(
        "--pyproject",
        default=None,
        help="pyproject.toml path. Default: ROOT/pyproject.toml.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return _status_code(exc.code)

    if not args.audit:
        parser.print_usage(sys.stderr)
        print("error: --audit is required", file=sys.stderr)
        return 2

    try:
        audit = SubpackageAudit(root=args.root, pyproject=args.pyproject)
    except AuditError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.format == "json":
        payload = audit.to_dict()
        if args.snippet:
            payload["snippet"] = audit.snippet()
        sys.stdout.write(json.dumps(payload, indent=2, sort_keys=True))
        sys.stdout.write("\n")
    else:
        sys.stdout.write(render_text(audit))
        if args.snippet:
            sys.stdout.write("\n--- snippet ---\n")
            sys.stdout.write(audit.snippet())
    return audit.exit_code


def render_text(audit: SubpackageAudit) -> str:
    """Render the human-readable audit."""
    lines = [
        f"root: {audit.root}",
        f"pyproject: {audit.pyproject_path}",
        f"status: {'clean' if audit.clean else 'drift'}",
        f"discovered: {len(audit.discovered_packages)}",
        f"declared: {len(audit.declared_packages)}",
        "",
        "Undeclared packages:",
        *_bullets(audit.undeclared_packages),
        "",
        "Missing packages:",
        *_bullets(audit.missing_packages),
        "",
        "Undeclared data:",
    ]
    if audit.undeclared_data:
        for item in audit.undeclared_data:
            files = ", ".join(item.files)
            lines.append(f"  - {item.package}: {item.glob} ({files})")
    else:
        lines.append("  (none)")
    lines.extend(["", "Stale data globs:"])
    if audit.stale_data_globs:
        for item in audit.stale_data_globs:
            lines.append(f"  - {item.package}: {item.glob}")
    else:
        lines.append("  (none)")
    lines.append("")
    return "\n".join(lines)


def _bullets(items: Sequence[str]) -> list[str]:
    if not items:
        return ["  (none)"]
    return [f"  - {item}" for item in items]


def _status_code(code: object) -> int:
    if isinstance(code, int):
        return code
    return 2
