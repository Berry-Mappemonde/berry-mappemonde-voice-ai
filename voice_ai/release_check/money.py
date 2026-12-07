"""Zero-money-by-phone scan.

The Captain may refuse a payment. The tree may not import a payment SDK, define
or call a payment-taking function, embed a payment-processor host, or build Pay
or Gather TwiML. The crew transfer builder has a scoped Dial exception. Host
and verb literals are allowed inside explicit denylist or guard constants. The
refusal functions and a refusal sentence must still be present.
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
    folded_string,
    is_python,
    iter_package_files,
    json_key_allows,
    line_of,
    line_starts,
    parse_python,
    read_text,
    relative,
)

GATE = "zero-money-by-phone"
TITLE = "Zero-money-by-phone invariant"

PAYMENT_MODULES: frozenset[str] = frozenset(
    {
        "adyen",
        "authorizenet",
        "braintree",
        "braintreehttp",
        "paypal",
        "paypalrestsdk",
        "squareup",
        "stripe",
    }
)

FORBIDDEN_PAYMENT_CALLS: frozenset[str] = frozenset(
    {
        "accept_card",
        "accept_payment",
        "bill_caller",
        "capture_payment",
        "charge_caller",
        "charge_card",
        "charge_customer",
        "collect_card",
        "collect_card_number",
        "collect_payment",
        "confirm_payment",
        "confirm_pledge",
        "create_charge",
        "create_payment",
        "create_payment_intent",
        "forward_card",
        "process_donation",
        "process_payment",
        "process_pledge",
        "store_card",
        "take_money",
        "take_payment",
        "take_payment_by_phone",
    }
)

FORBIDDEN_PAYMENT_HOSTS: tuple[str, ...] = (
    "api.braintreegateway.com",
    "api.paypal.com",
    "api.squareup.com",
    "api.stripe.com",
    "checkout.stripe.com",
    "paypal.com",
    "squareup.com",
    "stripe.com",
    "www.paypal.com",
)

FORBIDDEN_TWIML_MARKERS: tuple[str, ...] = ("<Pay", "<Gather", "<Dial")
_CREW_DIAL_BUILDER = "voice_ai/app/twiml.py"
_CREW_DIAL_ASSIGNMENT = "crew_dial_element"

_REFUSAL_FUNCTIONS = frozenset({"refuse_money", "is_money_request"})
_REFUSAL_MARKERS = (
    "I cannot take a payment",
    "You never take, confirm, or change a payment",
    "Je ne prends aucun paiement",
)
_PROCESSOR_HEADS = frozenset(
    {"stripe", "paypal", "paypalrestsdk", "braintree", "squareup", "adyen"}
)
_PROCESSOR_TAILS = frozenset({"create", "capture", "confirm", "charge", "pay"})


def check_money(
    root: Path,
    *,
    denylist_names: frozenset[str] = frozenset(),
) -> GateResult:
    """Scan ``root/voice_ai`` for a path that would take money by phone."""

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

    defined: set[str] = set()
    marker_found = False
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
        counts = _is_product_source(rel)
        if counts and any(marker in text for marker in _REFUSAL_MARKERS):
            marker_found = True
        if is_python(path):
            tree = parse_python(text)
            if isinstance(tree, SyntaxError):
                findings.append(
                    Finding(
                        gate=GATE,
                        code="syntax_error",
                        message=f"cannot parse Python: {tree.msg}",
                        path=rel,
                        line=tree.lineno,
                    )
                )
                findings.extend(_literal_hits(rel, text, [], denylist_names, allow_json=False))
                continue
            if counts:
                defined.update(_function_names(tree))
            findings.extend(_ast_findings(rel, tree, text))
            spans = denylist_spans(tree, text, denylist_names)
            findings.extend(_literal_hits(rel, text, spans, denylist_names, allow_json=False))
        else:
            findings.extend(_literal_hits(rel, text, [], denylist_names, allow_json=True))

    missing = sorted(_REFUSAL_FUNCTIONS - defined)
    if missing:
        findings.append(
            Finding(
                gate=GATE,
                code="refusal_gate_missing",
                message="missing refusal function: " + ", ".join(missing),
                path="voice_ai",
            )
        )
    if not marker_found:
        findings.append(
            Finding(
                gate=GATE,
                code="refusal_text_missing",
                message="refusal sentence is not present in voice_ai/",
                path="voice_ai",
            )
        )
    return build_gate(GATE, TITLE, findings)


def _is_product_source(rel: str) -> bool:
    """Refusal evidence has to live outside this gate package."""

    prefix = "voice_ai/release_check"
    return rel != prefix and not rel.startswith(prefix + "/")


def _function_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
    return names


def _allowed_crew_dial(rel: str, tree: ast.Module, text: str) -> ast.Call | None:
    if rel != _CREW_DIAL_BUILDER:
        return None
    for builder in tree.body:
        if not isinstance(builder, ast.FunctionDef) or builder.name != "build_crew_dial_twiml":
            continue
        for assignment in builder.body:
            if (
                isinstance(assignment, ast.Assign)
                and isinstance(assignment.value, ast.Call)
                and len(assignment.targets) == 1
                and isinstance(assignment.targets[0], ast.Name)
                and assignment.targets[0].id == _CREW_DIAL_ASSIGNMENT
                and denylist_spans(assignment, text, frozenset({_CREW_DIAL_ASSIGNMENT}))
            ):
                return assignment.value
    return None


def _builds_dial(node: ast.Call, called: str) -> bool:
    if called in {"Dial", "dial"}:
        return True
    if called not in {"Element", "SubElement"}:
        return False
    tag_index = 0 if called == "Element" else 1
    tag = node.args[tag_index] if len(node.args) > tag_index else next(
        (keyword.value for keyword in node.keywords if keyword.arg == "tag"), None
    )
    return tag is not None and (folded_string(tag) or "").casefold() == "dial"


def _ast_findings(rel: str, tree: ast.Module, text: str) -> list[Finding]:
    findings: list[Finding] = []
    allowed_dial = _allowed_crew_dial(rel, tree, text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_name = alias.name.split(".", 1)[0]
                if root_name in PAYMENT_MODULES:
                    findings.append(_at(node, rel, "payment_import", f"imports {alias.name}"))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            root_name = module.split(".", 1)[0]
            if root_name in PAYMENT_MODULES:
                findings.append(_at(node, rel, "payment_import", f"imports {module}"))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name in FORBIDDEN_PAYMENT_CALLS:
                findings.append(
                    _at(node, rel, "payment_definition", f"defines {node.name}")
                )
        elif isinstance(node, ast.Call):
            called = _call_tail(node)
            if node is not allowed_dial and _builds_dial(node, called):
                findings.append(_at(node, rel, "twiml_payment", "builds Dial TwiML"))
            if called in FORBIDDEN_PAYMENT_CALLS:
                findings.append(
                    _at(node, rel, "payment_call", f"calls {dotted_name(node.func) or called}")
                )
            elif _processor_call(node):
                findings.append(
                    _at(
                        node,
                        rel,
                        "payment_call",
                        f"calls {dotted_name(node.func) or 'payment processor'}",
                    )
                )
    return findings


def _literal_hits(
    rel: str,
    text: str,
    spans: list[tuple[int, int]],
    extra: frozenset[str],
    *,
    allow_json: bool,
) -> list[Finding]:
    starts = line_starts(text)
    findings: list[Finding] = []
    for start, _end, host in _host_hits(text):
        if covered(spans, start, start + 1):
            continue
        if allow_json and json_key_allows(text, start, extra):
            continue
        findings.append(
            Finding(
                gate=GATE,
                code="payment_endpoint",
                message=f"payment-processor host {host}",
                path=rel,
                line=line_of(starts, start),
            )
        )
    for marker in FORBIDDEN_TWIML_MARKERS:
        pattern = _marker_pattern(marker)
        for match in pattern.finditer(text):
            start = match.start()
            if covered(spans, start, match.end()):
                continue
            if allow_json and json_key_allows(text, start, extra):
                continue
            findings.append(
                Finding(
                    gate=GATE,
                    code="twiml_payment",
                    message=f"TwiML payment verb {marker}",
                    path=rel,
                    line=line_of(starts, start),
                )
            )
    return findings


def _at(node: ast.AST, rel: str, code: str, message: str) -> Finding:
    line = getattr(node, "lineno", None)
    return Finding(gate=GATE, code=code, message=message, path=rel, line=line)


def _call_tail(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _processor_call(node: ast.Call) -> bool:
    parts = [part.lower() for part in dotted_name(node.func).split(".") if part]
    if len(parts) < 2:
        return False
    if parts[0] in _PROCESSOR_HEADS and parts[-1] in _PROCESSOR_TAILS:
        return True
    return "charge" in parts and parts[-1] in {"create", "capture"}


def _host_hits(text: str) -> list[tuple[int, int, str]]:
    patterns = _host_patterns()
    occupied: list[tuple[int, int]] = []
    hits: list[tuple[int, int, str]] = []
    for host in sorted(FORBIDDEN_PAYMENT_HOSTS, key=len, reverse=True):
        for match in patterns[host].finditer(text):
            start, end = match.span()
            if any(not (end <= left or start >= right) for left, right in occupied):
                continue
            occupied.append((start, end))
            hits.append((start, end, host))
    return hits


def _host_patterns() -> dict[str, re.Pattern[str]]:
    compiled: dict[str, re.Pattern[str]] = {}
    for host in FORBIDDEN_PAYMENT_HOSTS:
        escaped = re.escape(host)
        compiled[host] = re.compile(
            rf"(?i)(?<![a-z0-9-])(?:[a-z0-9-]+\.)*{escaped}(?![a-z0-9-.])"
        )
    return compiled


def _marker_pattern(marker: str) -> re.Pattern[str]:
    name = marker.lstrip("<").strip()
    return re.compile(rf"(?i)<\s*{re.escape(name)}\b")
