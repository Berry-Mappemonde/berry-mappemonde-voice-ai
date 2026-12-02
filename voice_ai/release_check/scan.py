"""Shared source walking for the offline gates.

Denylist constants are assignments whose name carries an explicit guard token
(``forbidden``, ``denied``, ``submitted``, ``denylist``, ``blocklist``,
``blocked_host``, ``guard_host``, and the same shape for domains and URLs).
Callers can add names that do not match that shape.
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

_DENYLIST_TOKENS = frozenset(
    {
        "denied",
        "forbidden",
        "submitted",
        "denylist",
        "blocklist",
        "disallowed",
        "banned",
    }
)
_DENYLIST_PHRASES = (
    ("deny", "list"),
    ("block", "list"),
    ("blocked", "host"),
    ("blocked", "hosts"),
    ("blocked", "domain"),
    ("blocked", "domains"),
    ("blocked", "url"),
    ("blocked", "urls"),
    ("guard", "host"),
    ("guard", "hosts"),
    ("guard", "domain"),
    ("guard", "domains"),
    ("guard", "url"),
    ("guard", "urls"),
)
_SKIP_DIRS = frozenset({"__pycache__", ".git", ".venv", "venv"})
_TEXT_SUFFIXES = frozenset({".py", ".pyi", ".json", ".toml", ".txt", ".md", ".yml", ".yaml"})
_PY_SUFFIXES = frozenset({".py", ".pyi"})


def is_denylist_name(name: str, extra: frozenset[str] = frozenset()) -> bool:
    """True when ``name`` is an explicit denylist or guard constant."""

    if name in extra:
        return True
    tokens = tuple(part for part in name.lower().split("_") if part)
    if any(token in _DENYLIST_TOKENS for token in tokens):
        return True
    for phrase in _DENYLIST_PHRASES:
        if _contains_phrase(tokens, phrase):
            return True
    return False


def iter_package_files(root: Path) -> list[Path]:
    """Text files under ``root/voice_ai``, sorted, symlinks skipped."""

    base = root / "voice_ai"
    if not base.is_dir():
        return []
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(
            name for name in dirnames if name not in _SKIP_DIRS and not name.startswith(".")
        )
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.suffix.lower() not in _TEXT_SUFFIXES:
                continue
            if path.is_symlink():
                continue
            found.append(path)
    found.sort()
    return found


def read_text(path: Path) -> str | None:
    """UTF-8 text, or None when the file cannot be read as text."""

    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def relative(root: Path, path: Path) -> str:
    """Path relative to ``root``, with forward slashes."""

    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def line_starts(text: str) -> list[int]:
    """Byte-free offsets of the first character of each 1-based line."""

    starts = [0]
    cursor = 0
    while True:
        newline = text.find("\n", cursor)
        if newline < 0:
            break
        cursor = newline + 1
        starts.append(cursor)
    return starts


def position(starts: list[int], line: int, column: int) -> int:
    """Offset of a 1-based line and 0-based column."""

    if line < 1 or line > len(starts):
        return 0
    return starts[line - 1] + max(column, 0)


def line_of(starts: list[int], offset: int) -> int:
    """1-based line containing ``offset``."""

    line = 1
    for index, start in enumerate(starts):
        if start <= offset:
            line = index + 1
        else:
            break
    return line


def parse_python(text: str) -> ast.AST | SyntaxError:
    """Parse ``text``. A ``SyntaxError`` is returned, not raised."""

    try:
        return ast.parse(text)
    except SyntaxError as exc:
        return exc


def node_span(
    node: ast.AST,
    starts: list[int],
    text: str,
    *,
    extend_line: bool = False,
) -> tuple[int, int] | None:
    """Half-open source span of ``node``. Optionally include the rest of the end line."""

    lineno = getattr(node, "lineno", None)
    col = getattr(node, "col_offset", None)
    end_lineno = getattr(node, "end_lineno", None)
    end_col = getattr(node, "end_col_offset", None)
    if not isinstance(lineno, int) or not isinstance(col, int):
        return None
    if not isinstance(end_lineno, int) or not isinstance(end_col, int):
        return None
    start = position(starts, lineno, col)
    if extend_line:
        if end_lineno >= len(starts):
            end = len(text)
        else:
            end = starts[end_lineno]
    else:
        end = position(starts, end_lineno, end_col)
    if end < start:
        return None
    return start, end


def denylist_spans(tree: ast.AST, text: str, extra: frozenset[str]) -> list[tuple[int, int]]:
    """Spans of values assigned to denylist or guard constants, including the end line."""

    starts = line_starts(text)
    spans: list[tuple[int, int]] = []
    for node in ast.walk(tree):
        names, value = _assigned(node)
        if value is None or not any(is_denylist_name(name, extra) for name in names):
            continue
        span = node_span(value, starts, text, extend_line=True)
        if span is not None:
            spans.append(span)
    return spans


def covered(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    """True when ``[start, end)`` sits inside an allowed span."""

    return any(span_start <= start and end <= span_end for span_start, span_end in spans)


def nearest_json_key(text: str, offset: int) -> str | None:
    """Last JSON object key in the 500 characters before ``offset``."""

    window = text[max(0, offset - 500) : offset]
    key: str | None = None
    cursor = 0
    while True:
        quote = window.find('"', cursor)
        if quote < 0:
            break
        end = quote + 1
        while end < len(window):
            if window[end] == "\\":
                end += 2
                continue
            if window[end] == '"':
                break
            end += 1
        else:
            break
        name = window[quote + 1 : end]
        after = end + 1
        while after < len(window) and window[after] in " \t\r\n":
            after += 1
        if after < len(window) and window[after] == ":":
            key = name
        cursor = end + 1
    return key


def json_key_allows(text: str, offset: int, extra: frozenset[str]) -> bool:
    """True when the nearest JSON key is a denylist or guard name."""

    key = nearest_json_key(text, offset)
    return key is not None and is_denylist_name(key, extra)


def dotted_name(node: ast.AST) -> str:
    """Dotted name of a ``Name`` or ``Attribute`` chain, else an empty string."""

    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted_name(node.value)
        if base:
            return f"{base}.{node.attr}"
        return node.attr
    return ""


def parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    """Map each child node to its parent."""

    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def enclosing_call(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> ast.Call | None:
    """Nearest ``Call`` that contains ``node``."""

    current: ast.AST | None = node
    while current is not None:
        current = parents.get(current)
        if isinstance(current, ast.Call):
            return current
    return None


def innermost(tree: ast.AST, start: int, end: int, starts: list[int], text: str) -> ast.AST | None:
    """Smallest node whose span covers ``[start, end)``."""

    best: ast.AST | None = None
    best_size: int | None = None
    for node in ast.walk(tree):
        span = node_span(node, starts, text)
        if span is None or span[0] > start or end > span[1]:
            continue
        size = span[1] - span[0]
        if best_size is None or size < best_size:
            best = node
            best_size = size
    return best


def folded_string(node: ast.AST) -> str | None:
    """Constant string value of a literal, an f-string of literals, or ``+`` of those."""

    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
                continue
            if isinstance(value, ast.FormattedValue):
                folded = folded_string(value.value)
                if folded is None:
                    return None
                parts.append(folded)
                continue
            return None
        return "".join(parts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = folded_string(node.left)
        right = folded_string(node.right)
        if left is None or right is None:
            return None
        return left + right
    return None


def is_python(path: Path) -> bool:
    return path.suffix.lower() in _PY_SUFFIXES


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
    if isinstance(target, ast.Attribute):
        return [target.attr]
    if isinstance(target, (ast.Tuple, ast.List)):
        names: list[str] = []
        for element in target.elts:
            names.extend(_names(element))
        return names
    return []


def _contains_phrase(tokens: tuple[str, ...], phrase: tuple[str, ...]) -> bool:
    width = len(phrase)
    if width == 0 or len(tokens) < width:
        return False
    return any(tokens[index : index + width] == phrase for index in range(len(tokens) - width + 1))
