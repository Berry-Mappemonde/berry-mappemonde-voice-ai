"""Forbidden-domain scanner for ``voice_ai/``.

A reference to one of the three submitted hosts fails the gate unless it sits
in an explicit denylist or guard constant. A literal inside a call is reported
as a runtime call. A network client call that names a denylist constant is a
runtime call as well. The scan reads source only.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from voice_ai.release_check.model import Finding, GateResult, build_gate
from voice_ai.release_check.scan import (
    covered,
    denylist_spans,
    dotted_name,
    enclosing_call,
    folded_string,
    innermost,
    is_denylist_name,
    is_python,
    iter_package_files,
    json_key_allows,
    line_of,
    line_starts,
    node_span,
    parent_map,
    parse_python,
    read_text,
    relative,
)

GATE = "forbidden-domains"
TITLE = "Forbidden-domain scanner"

# Longer hosts are matched first so a subdomain is not also reported as the parent.
FORBIDDEN_DOMAINS: tuple[str, ...] = (
    "escales.naviguide.fr",
    "blueintelligence.online",
    "naviguide.fr",
)

_NETWORK_TAILS = frozenset(
    {
        "get",
        "post",
        "put",
        "patch",
        "delete",
        "head",
        "request",
        "send",
        "connect",
        "create_connection",
        "urlopen",
        "urlretrieve",
    }
)
_NETWORK_PREFIXES = ("httpx.", "requests.", "aiohttp.", "socket.", "urllib.")


def check_domains(
    root: Path,
    *,
    denylist_names: frozenset[str] = frozenset(),
) -> GateResult:
    """Scan ``root/voice_ai`` for submitted hosts outside denylist constants."""

    findings: list[Finding] = []
    package = root / "voice_ai"
    if not package.is_dir():
        findings.append(
            Finding(
                gate=GATE,
                code="missing_tree",
                message="voice_ai/ is not a directory",
                path="voice_ai",
            )
        )
        return build_gate(GATE, TITLE, findings)
    for path in iter_package_files(root):
        text = read_text(path)
        rel = relative(root, path)
        if text is None:
            findings.append(
                Finding(
                    gate=GATE,
                    code="unreadable",
                    message="file is not UTF-8 text",
                    path=rel,
                )
            )
            continue
        findings.extend(_scan_file(path, rel, text, denylist_names))
    return build_gate(GATE, TITLE, findings)


def _scan_file(
    path: Path,
    rel: str,
    text: str,
    extra: frozenset[str],
) -> list[Finding]:
    if not is_python(path):
        return _text_hits(rel, text, extra, allow_json=True)
    tree = parse_python(text)
    if isinstance(tree, SyntaxError):
        findings = [
            Finding(
                gate=GATE,
                code="syntax_error",
                message=f"cannot parse Python: {tree.msg}",
                path=rel,
                line=tree.lineno,
            )
        ]
        findings.extend(_text_hits(rel, text, extra, allow_json=False))
        return findings
    spans = denylist_spans(tree, text, extra)
    findings = _python_hits(rel, text, tree, spans)
    findings.extend(_network_denylist_calls(rel, text, tree, extra))
    return findings


def _python_hits(
    rel: str,
    text: str,
    tree: ast.AST,
    spans: list[tuple[int, int]],
) -> list[Finding]:
    starts = line_starts(text)
    parents = parent_map(tree)
    findings: list[Finding] = []
    seen: set[tuple[int, int]] = set()
    for start, end, domain in _domain_hits(text):
        if covered(spans, start, end):
            continue
        seen.add((start, end))
        findings.append(_hit_finding(rel, text, tree, parents, starts, start, end, domain))
    for node in ast.walk(tree):
        folded = folded_string(node)
        if folded is None or not _contains_domain(folded):
            continue
        span = node_span(node, starts, text)
        if span is None or covered(spans, span[0], span[1]):
            continue
        if any(not (span[1] <= left or span[0] >= right) for left, right in seen):
            continue
        domain = _first_domain(folded)
        if domain is None:
            continue
        call = enclosing_call(node, parents)
        findings.append(_finding_at(rel, starts, span[0], domain, call))
        seen.add(span)
    return findings


def _text_hits(rel: str, text: str, extra: frozenset[str], *, allow_json: bool) -> list[Finding]:
    starts = line_starts(text)
    findings: list[Finding] = []
    for start, end, domain in _domain_hits(text):
        if allow_json and json_key_allows(text, start, extra):
            continue
        findings.append(
            Finding(
                gate=GATE,
                code="reference",
                message=f"non-denylist reference to {domain}",
                path=rel,
                line=line_of(starts, start),
            )
        )
    return findings


def _hit_finding(
    rel: str,
    text: str,
    tree: ast.AST,
    parents: dict[ast.AST, ast.AST],
    starts: list[int],
    start: int,
    end: int,
    domain: str,
) -> Finding:
    node = innermost(tree, start, end, starts, text)
    call = enclosing_call(node, parents) if node is not None else None
    return _finding_at(rel, starts, start, domain, call)


def _finding_at(
    rel: str,
    starts: list[int],
    offset: int,
    domain: str,
    call: ast.Call | None,
) -> Finding:
    if call is None:
        return Finding(
            gate=GATE,
            code="reference",
            message=f"non-denylist reference to {domain}",
            path=rel,
            line=line_of(starts, offset),
        )
    called = dotted_name(call.func) or "call"
    return Finding(
        gate=GATE,
        code="runtime_call",
        message=f"runtime call {called} references {domain}",
        path=rel,
        line=line_of(starts, offset),
    )


def _network_denylist_calls(
    rel: str,
    text: str,
    tree: ast.AST,
    extra: frozenset[str],
) -> list[Finding]:
    starts = line_starts(text)
    findings: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _is_network_call(node):
            continue
        names = _denylist_names_in_args(node, extra)
        if not names:
            continue
        span = node_span(node, starts, text)
        offset = span[0] if span is not None else 0
        called = dotted_name(node.func) or "call"
        findings.append(
            Finding(
                gate=GATE,
                code="runtime_call",
                message=f"runtime call {called} references denylist constant {names[0]}",
                path=rel,
                line=line_of(starts, offset) if span is not None else getattr(node, "lineno", None),
            )
        )
    return findings


def _denylist_names_in_args(node: ast.Call, extra: frozenset[str]) -> list[str]:
    names: list[str] = []
    for arg in (*node.args, *(keyword.value for keyword in node.keywords)):
        for child in ast.walk(arg):
            if isinstance(child, ast.Name) and is_denylist_name(child.id, extra):
                names.append(child.id)
            elif isinstance(child, ast.Attribute) and is_denylist_name(child.attr, extra):
                names.append(child.attr)
    return names


def _is_network_call(node: ast.Call) -> bool:
    name = dotted_name(node.func)
    if name in {"urlopen", "urlretrieve", "create_connection"}:
        return True
    lowered = name.lower()
    tail = lowered.rsplit(".", 1)[-1]
    if any(lowered.startswith(prefix) for prefix in _NETWORK_PREFIXES):
        return tail in _NETWORK_TAILS
    return False


def _domain_hits(text: str) -> list[tuple[int, int, str]]:
    patterns = _patterns()
    occupied: list[tuple[int, int]] = []
    hits: list[tuple[int, int, str]] = []
    for domain in sorted(FORBIDDEN_DOMAINS, key=len, reverse=True):
        for match in patterns[domain].finditer(text):
            start, end = match.span()
            if any(not (end <= left or start >= right) for left, right in occupied):
                continue
            occupied.append((start, end))
            hits.append((start, end, domain))
    hits.sort()
    return hits


def _contains_domain(text: str) -> bool:
    return _first_domain(text) is not None


def _first_domain(text: str) -> str | None:
    hits = _domain_hits(text)
    if not hits:
        return None
    return hits[0][2]


def _patterns() -> dict[str, re.Pattern[str]]:
    compiled: dict[str, re.Pattern[str]] = {}
    for domain in FORBIDDEN_DOMAINS:
        escaped = re.escape(domain)
        compiled[domain] = re.compile(
            rf"(?i)(?<![a-z0-9-])(?:[a-z0-9-]+\.)*{escaped}(?![a-z0-9-.])"
        )
    return compiled
