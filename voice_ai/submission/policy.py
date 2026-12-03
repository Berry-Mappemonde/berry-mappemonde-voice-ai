"""Submission policy: hosts, phrases, secrets, and network imports.

Runtime hosts that the pack must not name are spelled only in
``FORBIDDEN_HOSTS``. This module does not open a socket.
"""

from __future__ import annotations

import ast
import re

FORBIDDEN_HOSTS: tuple[str, ...] = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)

# Phrases that misstate the voyage or claim a phone payment already happened.
FORBIDDEN_WORDS: tuple[str, ...] = (
    "charged the card",
    "film is the live position",
    "live production payment",
    "official departure is 2026",
    "official route is 39,384",
    "official route is 39384",
    "payment succeeded",
    "payment was accepted",
    "took a payment",
)

NETWORK_IMPORT_ROOTS: frozenset[str] = frozenset(
    {
        "aiohttp",
        "http",
        "httpx",
        "requests",
        "socket",
        "urllib",
        "websockets",
    }
)

_DENYLIST_TOKENS = frozenset(
    {
        "banned",
        "blocklist",
        "denylist",
        "disallowed",
        "forbidden",
        "submitted",
    }
)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bsk_live_[0-9A-Za-z]+\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAC[0-9a-fA-F]{32}\b"),
    re.compile(
        r"(?i)(?:api[_-]?key|auth[_-]?token|secret|password)\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{12,}"
    ),
    re.compile(r"(?i)\b(?:auth[_-]?token|api[_-]?key)\b.{0,40}\b[0-9a-f]{32}\b"),
)

_HOST_PATTERNS: dict[str, re.Pattern[str]] = {
    host: re.compile(
        rf"(?i)(?<![A-Za-z0-9-])(?:[A-Za-z0-9-]+\.)*{re.escape(host)}(?![A-Za-z0-9-.])"
    )
    for host in FORBIDDEN_HOSTS
}


def line_of(text: str, offset: int) -> int:
    """1-based line number for a character offset."""

    if offset < 0:
        return 1
    return text.count("\n", 0, offset) + 1


def forbidden_word_hits(text: str) -> list[tuple[int, str]]:
    """Case-insensitive phrase hits as ``(line, phrase)``."""

    folded = text.casefold()
    hits: list[tuple[int, str]] = []
    for phrase in FORBIDDEN_WORDS:
        start = 0
        needle = phrase.casefold()
        while True:
            found = folded.find(needle, start)
            if found < 0:
                break
            hits.append((line_of(text, found), phrase))
            start = found + len(needle)
    return hits


def secret_hits(text: str) -> list[int]:
    """Lines that contain a secret-shaped token. The match text is not returned."""

    lines: list[int] = []
    for pattern in _SECRET_PATTERNS:
        match = pattern.search(text)
        if match is not None:
            lines.append(line_of(text, match.start()))
    return lines


def forbidden_host_hits(text: str, *, python: bool) -> list[tuple[int, str]]:
    """Host hits outside a denylist assignment.

    A syntax error is reported as ``(-1, "syntax")`` for Python.
    """

    spans: list[tuple[int, int]] = []
    if python:
        parsed = _denylist_spans(text)
        if parsed is None:
            return [(-1, "syntax")]
        spans = parsed
    hits: list[tuple[int, str]] = []
    for host in FORBIDDEN_HOSTS:
        for match in _HOST_PATTERNS[host].finditer(text):
            if _covered(spans, match.start(), match.end()):
                continue
            hits.append((line_of(text, match.start()), host))
    return hits


def network_imports(text: str) -> list[tuple[int, str]]:
    """Import roots that can place a network call. ``(-1, "syntax")`` on a parse error."""

    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [(-1, "syntax")]
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            root = name.split(".", 1)[0]
            if root in NETWORK_IMPORT_ROOTS:
                found.append((getattr(node, "lineno", 1) or 1, name or root))
    return found


def _denylist_spans(text: str) -> list[tuple[int, int]] | None:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    starts = _line_starts(text)
    spans: list[tuple[int, int]] = []
    for node in ast.walk(tree):
        names, value = _assigned(node)
        if value is None or not any(_is_denylist(name) for name in names):
            continue
        span = _node_span(value, starts, text)
        if span is not None:
            spans.append(span)
    return spans


def _is_denylist(name: str) -> bool:
    tokens = [part for part in name.lower().split("_") if part]
    return any(token in _DENYLIST_TOKENS for token in tokens)


def _assigned(node: ast.AST) -> tuple[list[str], ast.AST | None]:
    if isinstance(node, ast.Assign):
        names: list[str] = []
        for target in node.targets:
            names.extend(_names(target))
        return names, node.value
    if isinstance(node, ast.AnnAssign) and node.value is not None:
        return _names(node.target), node.value
    return [], None


def _names(target: ast.AST) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Tuple):
        found: list[str] = []
        for element in target.elts:
            found.extend(_names(element))
        return found
    return []


def _line_starts(text: str) -> list[int]:
    starts = [0]
    cursor = 0
    while True:
        newline = text.find("\n", cursor)
        if newline < 0:
            break
        cursor = newline + 1
        starts.append(cursor)
    return starts


def _node_span(node: ast.AST, starts: list[int], text: str) -> tuple[int, int] | None:
    lineno = getattr(node, "lineno", None)
    col = getattr(node, "col_offset", None)
    end_lineno = getattr(node, "end_lineno", None)
    if not isinstance(lineno, int) or not isinstance(col, int) or not isinstance(end_lineno, int):
        return None
    if lineno < 1 or lineno > len(starts):
        return None
    start = starts[lineno - 1] + max(col, 0)
    if end_lineno >= len(starts):
        end = len(text)
    else:
        end = starts[end_lineno]
    if end < start:
        return None
    return start, end


def _covered(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(span_start <= start and end <= span_end for span_start, span_end in spans)
