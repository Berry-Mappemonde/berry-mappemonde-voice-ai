"""LICENSE and NOTICE provenance.

``LICENSE`` must be the Apache-2.0 text. ``NOTICE`` must name Berry-Mappemonde
and NAVIGUIDE, and every ``(see <path>)`` target must be a local file inside
the tree. The vendored MIT license is the path the NOTICE already cites.
This check does not fetch a license.
"""

from __future__ import annotations

import re
from pathlib import Path

from voice_ai.release_check.model import Finding, GateResult, build_gate
from voice_ai.release_check.scan import read_text

GATE = "license-notice"
TITLE = "LICENSE and NOTICE provenance"

_SEE = re.compile(r"\(see\s+([^)\s]+)\)")
_NOTICE_MARKERS = (
    "Berry-Mappemonde",
    "NAVIGUIDE",
    "MIT License",
    "vendor/naviguide/LICENSE-NAVIGUIDE-MIT",
)


def check_provenance(root: Path) -> GateResult:
    """Check ``LICENSE``, ``NOTICE``, and the local files NOTICE cites."""

    findings: list[Finding] = []
    license_text = _required_file(
        root,
        "LICENSE",
        findings,
        missing_code="missing_license",
        empty_code="empty_license",
    )
    notice_text = _required_file(
        root,
        "NOTICE",
        findings,
        missing_code="missing_notice",
        empty_code="empty_notice",
    )
    if license_text is not None and (
        "Apache License" not in license_text or "Version 2.0" not in license_text
    ):
        findings.append(
            Finding(
                gate=GATE,
                code="license_not_apache",
                message="LICENSE must be Apache License Version 2.0",
                path="LICENSE",
            )
        )
    if notice_text is not None:
        for marker in _NOTICE_MARKERS:
            if marker not in notice_text:
                findings.append(
                    Finding(
                        gate=GATE,
                        code="notice_provenance",
                        message=f"NOTICE is missing {marker!r}",
                        path="NOTICE",
                    )
                )
        citations = _SEE.findall(notice_text)
        if not citations:
            findings.append(
                Finding(
                    gate=GATE,
                    code="notice_provenance",
                    message="NOTICE does not cite a local license with (see <path>)",
                    path="NOTICE",
                )
            )
        seen: set[str] = set()
        for raw in citations:
            if raw in seen:
                continue
            seen.add(raw)
            _cite(root, raw, findings)
    return build_gate(GATE, TITLE, findings)


def _required_file(
    root: Path,
    name: str,
    findings: list[Finding],
    *,
    missing_code: str,
    empty_code: str,
) -> str | None:
    path = root / name
    if not path.is_file():
        findings.append(
            Finding(gate=GATE, code=missing_code, message=f"{name} is missing", path=name)
        )
        return None
    text = read_text(path)
    if text is None or not text.strip():
        findings.append(
            Finding(gate=GATE, code=empty_code, message=f"{name} is empty", path=name)
        )
        return None
    return text


def _cite(root: Path, raw: str, findings: list[Finding]) -> None:
    candidate = Path(raw)
    if "://" in raw or candidate.is_absolute() or ".." in candidate.parts:
        findings.append(
            Finding(
                gate=GATE,
                code="path_escape",
                message=f"NOTICE cite {raw!r} is not a local relative path",
                path="NOTICE",
            )
        )
        return
    resolved = (root / candidate).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        findings.append(
            Finding(
                gate=GATE,
                code="path_escape",
                message=f"NOTICE cite {raw!r} leaves the tree",
                path="NOTICE",
            )
        )
        return
    if not resolved.is_file():
        findings.append(
            Finding(
                gate=GATE,
                code="missing_third_party_license",
                message=f"NOTICE cites {raw}, and that file is missing",
                path=raw,
            )
        )
        return
    text = read_text(resolved)
    if text is None or "MIT License" not in text:
        findings.append(
            Finding(
                gate=GATE,
                code="missing_third_party_license",
                message=f"{raw} must contain the MIT License text",
                path=raw,
            )
        )
