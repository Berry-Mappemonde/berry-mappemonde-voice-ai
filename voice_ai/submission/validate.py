"""Offline checks for the Devpost pack and the judge-freeze window.

The gates read the working tree and the packaged paste. They do not open a
socket, and they do not place a payment.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from voice_ai.submission.content import (
    CRITERIA_HEADERS,
    DEVPOST_ANSWER,
    FEATURE_FREEZE,
    JUDGE_LINES,
    JUDGING_START,
    LICENSE_ID,
    PHONE_PLACEHOLDER,
    REQUIRED_SECTIONS,
    STATUS_CREATED,
    STATUS_EXISTED,
    TAGLINE,
    TAGLINE_MAX,
    TRANSPARENCY_HEADERS,
    VERSION,
    WINDOW_END,
    WINDOW_START,
    criteria,
    transparency_rows,
)
from voice_ai.submission.facts import (
    CONFLATION_PHRASES,
    OFFICIAL_CREW,
    OFFICIAL_DEPARTURE_ISO,
    OFFICIAL_ROUTE_NM,
    OFFICIAL_SIMULATED_APPROACH_NM,
    OFFICIAL_SIMULATION_YEAR,
    required_fact_needles,
)
from voice_ai.submission.parse import first_table, sections
from voice_ai.submission.policy import (
    forbidden_host_hits,
    forbidden_word_hits,
    network_imports,
    secret_hits,
)
from voice_ai.submission.render import render_markdown

PACKAGE = Path(__file__).resolve().parent
PACK_FILE = PACKAGE / "pack" / "devpost.md"
PACK_RELATIVE = "voice_ai/submission/pack/devpost.md"
GUIDE_RELATIVE = "docs/VA-35-DEVPOST-SUBMISSION-PACK.md"
CATALOG_RELATIVE = "voice_ai/tools/catalog.py"
NETWORK_CALLS = 0

_GATES: tuple[tuple[str, str], ...] = (
    ("structure", "Submission document structure"),
    ("p0-3", "Official expedition facts"),
    ("forbidden-words", "Forbidden words"),
    ("transparency", "Existed vs Created for Hackathon"),
    ("judging-criteria", "Judging criteria evidence map"),
    ("video-beats", "Three-minute video checklist"),
    ("judge-calls", "Judge test calls during the freeze"),
    ("license", "Apache-2.0 license"),
    ("domains-and-secrets", "Forbidden runtime hosts and secrets"),
    ("network", "No network imports"),
    ("pack-integrity", "Pack file matches the generator"),
    ("guide", "VA-35 guide"),
)

_CATALOG_EXPECTATIONS: dict[str, object] = {
    "CREW_COUNT": OFFICIAL_CREW,
    "DEPARTURE_DATE": OFFICIAL_DEPARTURE_ISO,
    "ROUTE_NM": OFFICIAL_ROUTE_NM,
    "SIMULATED_APPROACH_NM": OFFICIAL_SIMULATED_APPROACH_NM,
    "SIMULATION_YEAR": OFFICIAL_SIMULATION_YEAR,
}

_PHONE_NUMBER = re.compile(r"\+\d{8,}")
_ALLOWED_STATUS = frozenset({STATUS_EXISTED, STATUS_CREATED})


@dataclass(frozen=True, slots=True)
class Finding:
    """One gate failure."""

    gate: str
    code: str
    message: str
    path: str | None = None
    line: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "gate": self.gate,
            "line": self.line,
            "message": self.message,
            "path": self.path,
        }


@dataclass(frozen=True, slots=True)
class GateResult:
    """One gate after its findings are collected."""

    gate: str
    title: str
    passed: bool
    findings: tuple[Finding, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "findings": [item.to_dict() for item in self.findings],
            "gate": self.gate,
            "passed": self.passed,
            "title": self.title,
        }


@dataclass(frozen=True, slots=True)
class Report:
    """Every gate for one validation run. ``network_calls`` stays 0."""

    gates: tuple[GateResult, ...]
    network_calls: int = NETWORK_CALLS
    version: str = VERSION

    @property
    def passed(self) -> bool:
        return all(gate.passed for gate in self.gates)

    @property
    def exit_code(self) -> int:
        return 0 if self.passed else 1

    def gate(self, gate_id: str) -> GateResult:
        for item in self.gates:
            if item.gate == gate_id:
                return item
        raise KeyError(gate_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "exit_code": self.exit_code,
            "gates": [gate.to_dict() for gate in self.gates],
            "network_calls": self.network_calls,
            "passed": self.passed,
            "version": self.version,
        }


def code_root() -> Path:
    """Checkout that contains this package and ``pyproject.toml``."""

    for parent in PACKAGE.parents:
        if (parent / "pyproject.toml").is_file() and (parent / "voice_ai").is_dir():
            return parent
    raise RuntimeError("repository root not found")


def validate(
    root: Path | None = None,
    *,
    document: str | None = None,
    extra_sources: tuple[Path, ...] = (),
) -> Report:
    """Run every gate.

    ``document`` replaces the packaged paste for the content gates. ``root``
    selects the tree whose LICENSE, MIT notice, and guide are read. The
    catalog comparison always uses the checkout that contains this package.
    """

    tree = code_root() if root is None else root
    rendered = render_markdown()
    findings: list[Finding] = []
    if document is None:
        corpus, corpus_error = _read(PACK_FILE, relative=PACK_RELATIVE)
        corpus_path = PACK_RELATIVE
        if corpus_error is not None:
            findings.append(corpus_error)
            corpus = ""
    else:
        corpus = document
        corpus_path = "<document>"

    if corpus:
        findings.extend(_check_structure(corpus, corpus_path))
        findings.extend(_check_fact_text(corpus, corpus_path))
        findings.extend(_check_words(corpus, corpus_path))
        findings.extend(_check_transparency(corpus, corpus_path))
        findings.extend(_check_criteria(corpus, corpus_path))
        findings.extend(_check_video(corpus, corpus_path))
        findings.extend(_check_judge(corpus, corpus_path))
        findings.extend(_check_hosts(corpus, corpus_path, python=False))
        findings.extend(_check_secrets(corpus, corpus_path))
    findings.extend(_check_constants_and_catalog(code_root()))
    findings.extend(_check_license(tree, corpus, corpus_path))
    findings.extend(_check_package_sources(extra_sources))
    findings.extend(_check_pack_integrity(rendered))
    if document is None:
        findings.extend(_check_guide(tree, rendered))
    return _report(findings)


def render_report_json(report: Report) -> str:
    """Stable JSON report with a trailing newline."""

    payload = json.dumps(report.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)
    return payload + "\n"


def render_report_text(report: Report) -> str:
    """Human report. One block per gate, then the finding count."""

    status = "PASS" if report.passed else "FAIL"
    lines = [
        f"VA-35 submission pack: {status}",
        f"network_calls: {report.network_calls}",
        f"version: {report.version}",
        "",
    ]
    count = 0
    for gate in report.gates:
        mark = "PASS" if gate.passed else "FAIL"
        lines.append(f"[{mark}] {gate.gate} - {gate.title}")
        for finding in gate.findings:
            count += 1
            location = finding.path or "."
            if finding.line is not None:
                location = f"{location}:{finding.line}"
            lines.append(f"  {location} {finding.code}: {finding.message}")
    lines.append("")
    lines.append(f"findings: {count}")
    return "\n".join(lines) + "\n"


def _report(findings: list[Finding]) -> Report:
    unique = _dedupe(findings)
    gates: list[GateResult] = []
    for gate_id, title in _GATES:
        owned = [item for item in unique if item.gate == gate_id]
        owned.sort(key=lambda item: (item.path or "", item.line or 0, item.code, item.message))
        gates.append(
            GateResult(
                gate=gate_id,
                title=title,
                passed=not owned,
                findings=tuple(owned),
            )
        )
    return Report(gates=tuple(gates))


def _dedupe(findings: list[Finding]) -> list[Finding]:
    unique: list[Finding] = []
    seen: set[tuple[str, str, str, str | None, int | None]] = set()
    for item in findings:
        key = (item.gate, item.code, item.message, item.path, item.line)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _finding(
    gate: str,
    code: str,
    message: str,
    path: str | None = None,
    line: int | None = None,
) -> Finding:
    return Finding(gate=gate, code=code, message=message, path=path, line=line)


def _read(path: Path, *, relative: str | None = None) -> tuple[str, Finding | None]:
    rel = relative or path.as_posix()
    if not path.is_file():
        return "", _finding("structure", "missing_file", f"missing {rel}", rel)
    try:
        return path.read_text(encoding="utf-8"), None
    except (OSError, UnicodeError):
        return "", _finding("structure", "unreadable", f"cannot read {rel}", rel)


def _check_structure(text: str, path: str) -> list[Finding]:
    found = sections(text)
    findings: list[Finding] = []
    for title in REQUIRED_SECTIONS:
        if title not in found:
            findings.append(_finding("structure", "missing_section", f"missing section {title}", path))
    if len(TAGLINE) > TAGLINE_MAX or not TAGLINE.strip():
        findings.append(
            _finding(
                "structure",
                "tagline_length",
                f"tagline length {len(TAGLINE)} is outside 1..{TAGLINE_MAX}",
                path,
            )
        )
    tagline = found.get("Tagline", "")
    if "Tagline" in found and tagline != TAGLINE:
        findings.append(_finding("structure", "tagline_mismatch", "tagline section drifted", path))
    story = found.get("Story", "")
    if "Story" in found and len(story) < 400:
        findings.append(_finding("structure", "story_short", "story is shorter than 400 characters", path))
    if "Story" in found and "### Inspiration" not in story:
        findings.append(_finding("structure", "story_shape", "story is missing Inspiration", path))
    if "Story" in found and "### What's next" not in story:
        findings.append(_finding("structure", "story_shape", "story is missing What's next", path))
    architecture = found.get("Architecture summary", "")
    if "Architecture summary" in found and len(architecture) < 200:
        findings.append(
            _finding("structure", "architecture_short", "architecture summary is too short", path)
        )
    if "Architecture summary" in found and "create_captain_app" not in architecture:
        findings.append(
            _finding("structure", "architecture_shape", "architecture summary misses the served app", path)
        )
    if "Architecture summary" in found and "Conversation Relay" not in architecture:
        findings.append(
            _finding(
                "structure",
                "architecture_shape",
                "architecture summary misses Conversation Relay",
                path,
            )
        )
    return findings


def _check_fact_text(text: str, path: str) -> list[Finding]:
    findings: list[Finding] = []
    for needle in required_fact_needles():
        if needle not in text:
            findings.append(
                _finding("p0-3", "missing_fact", f"missing official wording {needle!r}", path)
            )
    for phrase in CONFLATION_PHRASES:
        index = text.find(phrase)
        if index >= 0:
            findings.append(
                _finding(
                    "p0-3",
                    "conflation",
                    f"{phrase!r} conflates the 2026 simulation with the official departure",
                    path,
                    text.count("\n", 0, index) + 1,
                )
            )
    return findings


def _check_constants_and_catalog(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    departure_year = int(OFFICIAL_DEPARTURE_ISO[:4])
    if OFFICIAL_SIMULATED_APPROACH_NM == OFFICIAL_ROUTE_NM:
        findings.append(
            _finding(
                "p0-3",
                "simulation_not_separated",
                "simulation sum and official route are the same number",
                "voice_ai/submission/facts.py",
            )
        )
    if departure_year == OFFICIAL_SIMULATION_YEAR:
        findings.append(
            _finding(
                "p0-3",
                "simulation_not_separated",
                "simulation year and official departure year are the same",
                "voice_ai/submission/facts.py",
            )
        )
    path = root / CATALOG_RELATIVE
    if not path.is_file():
        findings.append(
            _finding("p0-3", "missing_file", f"missing {CATALOG_RELATIVE}", CATALOG_RELATIVE)
        )
        return findings
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, SyntaxError) as exc:
        findings.append(
            _finding("p0-3", "unreadable", f"cannot parse catalog: {exc}", CATALOG_RELATIVE)
        )
        return findings
    assigned = _module_constants(tree)
    for name, expected in _CATALOG_EXPECTATIONS.items():
        actual = assigned.get(name)
        if actual != expected or type(actual) is not type(expected):
            findings.append(
                _finding(
                    "p0-3",
                    "catalog_mismatch",
                    f"{name} is {actual!r}, expected {expected!r}",
                    CATALOG_RELATIVE,
                )
            )
    return findings


def _module_constants(tree: ast.AST) -> dict[str, object]:
    values: dict[str, object] = {}
    if not isinstance(tree, ast.Module):
        return values
    for statement in tree.body:
        target: ast.AST | None = None
        value: ast.AST | None = None
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            value = statement.value
        elif isinstance(statement, ast.AnnAssign):
            target = statement.target
            value = statement.value
        if not isinstance(target, ast.Name) or value is None:
            continue
        if isinstance(value, ast.Constant) and type(value.value) in {int, str}:
            values[target.id] = value.value
    return values


def _check_words(text: str, path: str) -> list[Finding]:
    return [
        _finding("forbidden-words", "forbidden_word", f"forbidden wording {phrase!r}", path, line)
        for line, phrase in forbidden_word_hits(text)
    ]


def _check_transparency(text: str, path: str) -> list[Finding]:
    body = sections(text).get("Existed vs Created for Hackathon")
    if body is None:
        return [_finding("transparency", "missing_section", "transparency section is missing", path)]
    findings: list[Finding] = []
    if DEVPOST_ANSWER not in body:
        findings.append(
            _finding(
                "transparency",
                "devpost_answer",
                f"missing Devpost answer {DEVPOST_ANSWER!r}",
                path,
            )
        )
    parsed = first_table(body)
    if parsed is None:
        return findings + [_finding("transparency", "missing_table", "transparency table is missing", path)]
    headers, rows = parsed
    if headers != list(TRANSPARENCY_HEADERS):
        findings.append(
            _finding("transparency", "table_headers", "transparency headers drifted", path)
        )
    expected = transparency_rows()
    if len(rows) != len(expected):
        findings.append(
            _finding(
                "transparency",
                "table_shape",
                f"transparency has {len(rows)} rows, expected {len(expected)}",
                path,
            )
        )
    statuses: set[str] = set()
    for index, row in enumerate(rows):
        if len(row) != len(TRANSPARENCY_HEADERS):
            findings.append(
                _finding("transparency", "table_shape", f"row {index + 1} has the wrong width", path)
            )
            continue
        if any(cell == "" for cell in row):
            findings.append(
                _finding("transparency", "empty_cell", f"row {index + 1} has an empty cell", path)
            )
        statuses.add(row[1])
        if index < len(expected):
            wanted = expected[index]
            got = (row[0], row[1], row[2], row[3])
            canonical = (wanted.component, wanted.status, wanted.existed, wanted.created)
            if got != canonical:
                findings.append(
                    _finding(
                        "transparency",
                        "row_mismatch",
                        f"row {wanted.component!r} drifted",
                        path,
                    )
                )
    if not {STATUS_EXISTED, STATUS_CREATED} <= statuses and rows:
        findings.append(
            _finding(
                "transparency",
                "status_coverage",
                "table needs both an Existed row and a Created for the hackathon row",
                path,
            )
        )
    unknown = statuses - _ALLOWED_STATUS
    if unknown:
        findings.append(
            _finding("transparency", "bad_status", "table has a status outside the two allowed values", path)
        )
    return findings


def _check_criteria(text: str, path: str) -> list[Finding]:
    body = sections(text).get("Judging criteria")
    if body is None:
        return [_finding("judging-criteria", "missing_section", "criteria section is missing", path)]
    parsed = first_table(body)
    if parsed is None:
        return [_finding("judging-criteria", "missing_table", "criteria table is missing", path)]
    headers, rows = parsed
    findings: list[Finding] = []
    if headers != list(CRITERIA_HEADERS):
        findings.append(_finding("judging-criteria", "table_headers", "criteria headers drifted", path))
    expected = criteria()
    if len(rows) != len(expected):
        findings.append(
            _finding(
                "judging-criteria",
                "table_shape",
                f"criteria table has {len(rows)} rows, expected {len(expected)}",
                path,
            )
        )
    weights: list[int] = []
    for index, item in enumerate(expected):
        if index >= len(rows):
            findings.append(
                _finding("judging-criteria", "missing_row", f"missing criterion {item.name}", path)
            )
            continue
        row = rows[index]
        if len(row) != 3:
            findings.append(
                _finding("judging-criteria", "table_shape", f"row {item.name} has the wrong width", path)
            )
            continue
        name, weight, evidence = row
        if name != item.name:
            findings.append(
                _finding("judging-criteria", "name_mismatch", f"expected criterion {item.name}", path)
            )
        if weight != f"{item.weight_percent}%":
            findings.append(
                _finding(
                    "judging-criteria",
                    "weight",
                    f"{item.name} weight is {weight!r}, expected {item.weight_percent}%",
                    path,
                )
            )
        if item.weight_percent != 20:
            findings.append(
                _finding("judging-criteria", "weight", f"{item.name} is not weighted at 20%", path)
            )
        weights.append(item.weight_percent if weight == f"{item.weight_percent}%" else 0)
        if evidence != item.evidence or not evidence.strip():
            findings.append(
                _finding("judging-criteria", "evidence", f"{item.name} evidence drifted or is empty", path)
            )
        for snippet in item.required:
            if snippet not in evidence:
                findings.append(
                    _finding(
                        "judging-criteria",
                        "evidence_snippet",
                        f"{item.name} evidence is missing {snippet!r}",
                        path,
                    )
                )
    if sum(item.weight_percent for item in expected) != 100:
        findings.append(
            _finding("judging-criteria", "weight_sum", "criterion weights do not sum to 100", path)
        )
    if weights and sum(weights) != 100:
        findings.append(
            _finding("judging-criteria", "weight_sum", "parsed weights do not sum to 100", path)
        )
    return findings


def _check_video(text: str, path: str) -> list[Finding]:
    body = sections(text).get("Video beats")
    if body is None:
        return [_finding("video-beats", "missing_section", "video section is missing", path)]
    findings: list[Finding] = []
    for needle in ("3:00", "first 15 seconds", "Captain speaking", "0:00–0:15", "2:55–3:00"):
        if needle not in body:
            findings.append(_finding("video-beats", "missing_beat", f"video checklist misses {needle!r}", path))
    for line in JUDGE_LINES:
        if line not in body:
            findings.append(_finding("video-beats", "missing_beat", f"video checklist misses {line!r}", path))
    return findings


def _check_judge(text: str, path: str) -> list[Finding]:
    body = sections(text).get("Judge test calls")
    if body is None:
        return [_finding("judge-calls", "missing_section", "judge section is missing", path)]
    findings: list[Finding] = []
    for needle in (
        WINDOW_START,
        WINDOW_END,
        FEATURE_FREEZE,
        JUDGING_START,
        PHONE_PLACEHOLDER,
        "without placing a call",
    ):
        if needle not in body:
            findings.append(
                _finding("judge-calls", "missing_instruction", f"judge instructions miss {needle!r}", path)
            )
    for line in JUDGE_LINES:
        if line not in body:
            findings.append(
                _finding("judge-calls", "missing_instruction", f"judge instructions miss {line!r}", path)
            )
    if _PHONE_NUMBER.search(text):
        findings.append(
            _finding(
                "judge-calls",
                "live_phone_number",
                "submission text contains a phone number; keep the placeholder",
                path,
            )
        )
    return findings


def _check_license(tree: Path, corpus: str, corpus_path: str) -> list[Finding]:
    findings: list[Finding] = []
    if LICENSE_ID not in corpus:
        findings.append(
            _finding("license", "missing_spdx", "submission text misses Apache-2.0", corpus_path)
        )
    license_path = tree / "LICENSE"
    if not license_path.is_file():
        findings.append(_finding("license", "missing_file", "LICENSE is missing", "LICENSE"))
    else:
        try:
            license_text = license_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            license_text = ""
            findings.append(_finding("license", "unreadable", "LICENSE cannot be read", "LICENSE"))
        if "Apache License" not in license_text or "Version 2.0" not in license_text:
            findings.append(
                _finding("license", "not_apache", "LICENSE is not Apache License, Version 2.0", "LICENSE")
            )
    mit_path = tree / "vendor" / "naviguide" / "LICENSE-NAVIGUIDE-MIT"
    mit_rel = "vendor/naviguide/LICENSE-NAVIGUIDE-MIT"
    if not mit_path.is_file():
        findings.append(_finding("license", "missing_file", f"missing {mit_rel}", mit_rel))
    else:
        try:
            mit_text = mit_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            mit_text = ""
            findings.append(_finding("license", "unreadable", f"cannot read {mit_rel}", mit_rel))
        if not mit_text.startswith("MIT License"):
            findings.append(
                _finding("license", "mit_notice", "vendored notice does not start with MIT License", mit_rel)
            )
    return findings


def _check_hosts(text: str, path: str, *, python: bool) -> list[Finding]:
    findings: list[Finding] = []
    for line, host in forbidden_host_hits(text, python=python):
        if host == "syntax":
            findings.append(_finding("domains-and-secrets", "syntax_error", "cannot parse Python", path, None))
            continue
        findings.append(
            _finding(
                "domains-and-secrets",
                "forbidden_host",
                f"forbidden runtime host {host}",
                path,
                line,
            )
        )
    return findings


def _check_secrets(text: str, path: str) -> list[Finding]:
    return [
        _finding("domains-and-secrets", "secret", "secret-like token", path, line)
        for line in secret_hits(text)
    ]


def _check_package_sources(extra_sources: tuple[Path, ...]) -> list[Finding]:
    findings: list[Finding] = []
    paths = sorted(path for path in PACKAGE.glob("*.py") if path.is_file())
    paths.extend(extra_sources)
    for path in paths:
        relative = _relative(path)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            findings.append(
                _finding("domains-and-secrets", "unreadable", f"cannot read {relative}", relative)
            )
            continue
        python = path.suffix == ".py"
        findings.extend(_check_hosts(text, relative, python=python))
        findings.extend(_check_secrets(text, relative))
        if not python:
            continue
        for line, name in network_imports(text):
            if name == "syntax":
                findings.append(
                    _finding("network", "syntax_error", "cannot parse Python", relative, None)
                )
                continue
            findings.append(
                _finding("network", "network_import", f"imports {name}", relative, line)
            )
    return findings


def _check_pack_integrity(rendered: str) -> list[Finding]:
    if not PACK_FILE.is_file():
        return [_finding("pack-integrity", "missing_file", f"missing {PACK_RELATIVE}", PACK_RELATIVE)]
    try:
        on_disk = PACK_FILE.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return [_finding("pack-integrity", "unreadable", f"cannot read {PACK_RELATIVE}", PACK_RELATIVE)]
    if on_disk != rendered:
        return [
            _finding(
                "pack-integrity",
                "pack_drift",
                "devpost.md does not match the generator",
                PACK_RELATIVE,
            )
        ]
    return []


def _check_guide(tree: Path, rendered: str) -> list[Finding]:
    path = tree / GUIDE_RELATIVE
    if not path.is_file():
        return [_finding("guide", "missing_file", f"missing {GUIDE_RELATIVE}", GUIDE_RELATIVE)]
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return [_finding("guide", "unreadable", f"cannot read {GUIDE_RELATIVE}", GUIDE_RELATIVE)]
    findings: list[Finding] = []
    if rendered not in text:
        findings.append(
            _finding(
                "guide",
                "pack_not_embedded",
                "guide does not embed the generated paste",
                GUIDE_RELATIVE,
            )
        )
    findings.extend(_check_words(text, GUIDE_RELATIVE))
    findings.extend(_check_fact_text_conflation_only(text, GUIDE_RELATIVE))
    findings.extend(_check_hosts(text, GUIDE_RELATIVE, python=False))
    findings.extend(_check_secrets(text, GUIDE_RELATIVE))
    for needle in (
        "python -m voice_ai.submission --validate",
        "python -m voice_ai.submission --manifest",
        "--format json",
    ):
        if needle not in text:
            findings.append(
                _finding("guide", "missing_command", f"guide misses {needle!r}", GUIDE_RELATIVE)
            )
    return findings


def _check_fact_text_conflation_only(text: str, path: str) -> list[Finding]:
    findings: list[Finding] = []
    for phrase in CONFLATION_PHRASES:
        index = text.find(phrase)
        if index >= 0:
            findings.append(
                _finding(
                    "p0-3",
                    "conflation",
                    f"{phrase!r} conflates the 2026 simulation with the official departure",
                    path,
                    text.count("\n", 0, index) + 1,
                )
            )
    return findings


def _relative(path: Path) -> str:
    try:
        return path.resolve().relative_to(code_root().resolve()).as_posix()
    except ValueError:
        return path.as_posix()
