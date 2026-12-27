"""P0-3 expedition fact consistency.

Departure is envisaged from 15 May 2027, once the boat is financed.
The route is 38747 nautical miles. The crew is 6. The 2026 virtual simulation
keeps its own year and a separate approach sum.
Film narration is not part of this check.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

from voice_ai.release_check.model import Finding, GateResult, build_gate
from voice_ai.release_check.scan import parse_python, read_text

GATE = "expedition-facts"
TITLE = "P0-3 expedition fact consistency"

OFFICIAL_DEPARTURE_ISO = "2027-05-15"
_REFERENCE_DATE_EN = "15 May 2027"
_DEPARTURE = {
    "en": "Departure is envisaged from 15 May 2027, once the boat is financed.",
    "fr": "Le départ est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé.",
}
_MARITIME = {
    "en": "Departure from La Rochelle is envisaged from 15 May 2027, once the boat is financed.",
    "fr": "Le départ de La Rochelle est envisagé à partir du 15 mai 2027, lorsque le bateau sera financé.",
}
_UNQUALIFIED_DATE = re.compile(
    r"\b(?:15\s+(?:may|mai)|may\s+15|2027-05-15|(?:15/05|05/15)/2027)\b", re.IGNORECASE
)
OFFICIAL_ROUTE_NM = 38747
OFFICIAL_CREW = 6
SIMULATION_YEAR = 2026
OFFICIAL_ROUTE_ROLE = "official_naviguide_route"
SIMULATION_ROLE = "2026_virtual_simulation_legs"

_CATALOG = Path("voice_ai/tools/catalog.py")
_EXPEDITION = Path("voice_ai/tools/data/expedition.json")
_PROMPTS = Path("voice_ai/persona/prompts.py")
_FACTS = Path("voice_ai/offline_pack/facts.py")
_FRAMING = Path("voice_ai/persona/framing.py")

_CATALOG_INTS = {
    "ROUTE_NM": OFFICIAL_ROUTE_NM,
    "CREW_COUNT": OFFICIAL_CREW,
    "SIMULATION_YEAR": SIMULATION_YEAR,
}
_CATALOG_STRINGS = {
    "DEPARTURE_DATE": OFFICIAL_DEPARTURE_ISO,
    "ROUTE_ROLE": OFFICIAL_ROUTE_ROLE,
    "APPROACH_ROLE": SIMULATION_ROLE,
}
_CONFLATION = (
    "15 May 2026",
    "15 mai 2026",
    "2026-05-15",
)
_CANONICAL = (_CATALOG, _EXPEDITION, _PROMPTS, _FRAMING, _FACTS)


def check_expedition(root: Path) -> GateResult:
    """Check the canonical fact files against the official expedition figures."""

    findings: list[Finding] = []
    catalog_text = _load(root, _CATALOG, findings)
    expedition_text = _load(root, _EXPEDITION, findings)
    prompts_text = _load(root, _PROMPTS, findings)
    framing_text = _load(root, _FRAMING, findings)
    if (
        catalog_text is None
        or expedition_text is None
        or prompts_text is None
        or framing_text is None
    ):
        _conflation(root, findings)
        return build_gate(GATE, TITLE, findings)

    catalog_values = _catalog_values(catalog_text, findings)
    document = _expedition_document(expedition_text, findings)
    _prose(root, catalog_text, prompts_text, framing_text, findings)
    _conflation(root, findings)
    if catalog_values is not None and document is not None:
        _separate(catalog_values, document, findings)
    return build_gate(GATE, TITLE, findings)


def _load(root: Path, relative_path: Path, findings: list[Finding]) -> str | None:
    path = root / relative_path
    if not path.is_file():
        findings.append(
            Finding(
                gate=GATE,
                code="missing_file",
                message=f"missing {relative_path.as_posix()}",
                path=relative_path.as_posix(),
            )
        )
        return None
    text = read_text(path)
    if text is None:
        findings.append(
            Finding(
                gate=GATE,
                code="unreadable",
                message=f"cannot read {relative_path.as_posix()}",
                path=relative_path.as_posix(),
            )
        )
        return None
    return text


def _catalog_values(text: str, findings: list[Finding]) -> dict[str, Any] | None:
    tree = parse_python(text)
    rel = _CATALOG.as_posix()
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
        return None
    assigned = _module_assignments(tree)
    values: dict[str, Any] = {}
    for name, expected in {**_CATALOG_INTS, **_CATALOG_STRINGS}.items():
        literals = assigned.get(name, [])
        if not literals:
            findings.append(
                Finding(
                    gate=GATE,
                    code="constant_mismatch",
                    message=f"{name} is not assigned",
                    path=rel,
                )
            )
            continue
        for literal, line in literals:
            if literal != expected or type(literal) is not type(expected):
                findings.append(
                    Finding(
                        gate=GATE,
                        code="constant_mismatch",
                        message=f"{name} is {literal!r}, expected {expected!r}",
                        path=rel,
                        line=line,
                    )
                )
        if literals and all(
            item == expected and type(item) is type(expected) for item, _line in literals
        ):
            values[name] = expected
    simulated = assigned.get("SIMULATED_APPROACH_NM", [])
    if not simulated:
        findings.append(
            Finding(
                gate=GATE,
                code="simulation_not_separated",
                message="SIMULATED_APPROACH_NM is not assigned",
                path=rel,
            )
        )
    else:
        for literal, line in simulated:
            if type(literal) is not int or literal <= 0 or literal == OFFICIAL_ROUTE_NM:
                findings.append(
                    Finding(
                        gate=GATE,
                        code="simulation_not_separated",
                        message=(
                            "SIMULATED_APPROACH_NM must be a positive distance "
                            f"other than the official route {OFFICIAL_ROUTE_NM}"
                        ),
                        path=rel,
                        line=line,
                    )
                )
            else:
                values["SIMULATED_APPROACH_NM"] = literal
    return values


def _expedition_document(text: str, findings: list[Finding]) -> dict[str, Any] | None:
    rel = _EXPEDITION.as_posix()
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        findings.append(
            Finding(
                gate=GATE,
                code="invalid_json",
                message=f"expedition.json is not JSON: {exc.msg}",
                path=rel,
                line=exc.lineno,
            )
        )
        return None
    if not isinstance(document, dict):
        findings.append(
            Finding(
                gate=GATE,
                code="invalid_json",
                message="expedition.json must be an object",
                path=rel,
            )
        )
        return None
    expect: dict[str, object] = {
        "route_nm": OFFICIAL_ROUTE_NM,
        "crew_count": OFFICIAL_CREW,
        "simulation_year": SIMULATION_YEAR,
        "departure_date": OFFICIAL_DEPARTURE_ISO,
        "route_role": OFFICIAL_ROUTE_ROLE,
        "approach_role": SIMULATION_ROLE,
    }
    for key, expected in expect.items():
        actual = document.get(key)
        if actual != expected or type(actual) is not type(expected):
            findings.append(
                Finding(
                    gate=GATE,
                    code="constant_mismatch",
                    message=f"{key} is {actual!r}, expected {expected!r}",
                    path=rel,
                )
            )
    departure_utc = document.get("departure_utc")
    if not isinstance(departure_utc, str) or not departure_utc.startswith(OFFICIAL_DEPARTURE_ISO):
        findings.append(
            Finding(
                gate=GATE,
                code="constant_mismatch",
                message=f"departure_utc must start with {OFFICIAL_DEPARTURE_ISO}",
                path=rel,
            )
        )
    simulated = document.get("simulated_approach_nm")
    if type(simulated) is not int or simulated <= 0 or simulated == OFFICIAL_ROUTE_NM:
        findings.append(
            Finding(
                gate=GATE,
                code="simulation_not_separated",
                message=(
                    "simulated_approach_nm must be a positive distance "
                    f"other than the official route {OFFICIAL_ROUTE_NM}"
                ),
                path=rel,
            )
        )
    return document


def _prose(
    root: Path,
    catalog_text: str,
    prompts_text: str,
    framing_text: str,
    findings: list[Finding],
) -> None:
    catalog_needles = (
        _REFERENCE_DATE_EN,
        str(OFFICIAL_ROUTE_NM),
        f"crew is {OFFICIAL_CREW}",
        str(SIMULATION_YEAR),
    )
    _require_needles(_CATALOG.as_posix(), catalog_text, catalog_needles, findings)
    prompts = _spoken_prompts(root, prompts_text, findings)
    required = {
        "en": (
            f"{OFFICIAL_ROUTE_NM} nautical miles",
            f"crew of {OFFICIAL_CREW}",
            f"{SIMULATION_YEAR} virtual simulation",
        ),
        "fr": (
            f"{OFFICIAL_ROUTE_NM} milles nautiques",
            f"équipage de {OFFICIAL_CREW}",
            f"simulation virtuelle de {SIMULATION_YEAR}",
        ),
    }
    for lang, needles in required.items():
        prompt = prompts.get(f"CAPTAIN_SYSTEM_{lang.upper()}", "")
        _require_needles(_PROMPTS.as_posix(), prompt, (_DEPARTURE[lang], *needles), findings)
        # An approved example must not hide a second, unconditional promise.
        rest = prompt.replace(_DEPARTURE[lang], "").replace(_MARITIME[lang], "")
        if _UNQUALIFIED_DATE.search(rest):
            findings.append(
                Finding(
                    gate=GATE,
                    code="prose_mismatch",
                    message=f"{lang} departure date outside the conditional wording",
                    path=_PROMPTS.as_posix(),
                )
            )
    framing_needles = (
        _REFERENCE_DATE_EN,
        "virtual simulation",
        str(SIMULATION_YEAR),
    )
    _require_needles(_FRAMING.as_posix(), framing_text, framing_needles, findings)


def _spoken_prompts(root: Path, text: str, findings: list[Finding]) -> dict[str, str]:
    """Resolve the checked tree's literal prompt fields without importing its code."""
    tree = parse_python(text)
    if not isinstance(tree, ast.Module):
        return {}
    imports = {
        alias.name
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and node.module == "voice_ai.offline_pack.facts"
        for alias in node.names
    }
    fields: dict[str, dict[str, str]] = {}
    if imports:
        facts = parse_python(_load(root, _FACTS, findings) or "")
        if not isinstance(facts, ast.Module):
            return {}
        for node in facts.body:
            if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Dict):
                continue
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in imports:
                try:
                    fields[target.id] = ast.literal_eval(node.value)
                except (TypeError, ValueError):
                    return {}
    return {
        node.targets[0].id: _prompt_value(node.value, fields)
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
    }


def _prompt_value(node: ast.expr, fields: dict[str, dict[str, str]]) -> str:
    """Accept plain strings or f-strings with literal language lookups only."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "strip"
        and not node.args
        and not node.keywords
    ):
        node = node.func.value
    parts: list[str] = []
    for part in node.values if isinstance(node, ast.JoinedStr) else [node]:
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            parts.append(part.value)
        elif isinstance(part, ast.FormattedValue) and isinstance(part.value, ast.Subscript):
            lookup = part.value
            if not isinstance(lookup.value, ast.Name) or part.format_spec or part.conversion != -1:
                return ""
            value = fields.get(lookup.value.id, {}).get(_literal(lookup.slice))
            if not isinstance(value, str):
                return ""
            parts.append(value)
        else:
            return ""
    return "".join(parts)


def _require_needles(
    rel: str,
    text: str,
    needles: tuple[str, ...],
    findings: list[Finding],
) -> None:
    for needle in needles:
        if needle not in text:
            findings.append(
                Finding(
                    gate=GATE,
                    code="prose_mismatch",
                    message=f"missing official wording {needle!r}",
                    path=rel,
                )
            )


def _conflation(root: Path, findings: list[Finding]) -> None:
    for relative_path in _CANONICAL:
        path = root / relative_path
        text = read_text(path) if path.is_file() else None
        if text is None:
            continue
        for phrase in _CONFLATION:
            if phrase in text:
                findings.append(
                    Finding(
                        gate=GATE,
                        code="simulation_not_separated",
                        message=(
                            f"{phrase!r} conflates the 2026 simulation "
                            "with the official departure"
                        ),
                        path=relative_path.as_posix(),
                    )
                )


def _separate(
    catalog_values: dict[str, Any],
    document: dict[str, Any],
    findings: list[Finding],
) -> None:
    catalog_sum = catalog_values.get("SIMULATED_APPROACH_NM")
    json_sum = document.get("simulated_approach_nm")
    if type(catalog_sum) is int and type(json_sum) is int and catalog_sum != json_sum:
        findings.append(
            Finding(
                gate=GATE,
                code="simulation_not_separated",
                message=(
                    "SIMULATED_APPROACH_NM and simulated_approach_nm disagree "
                    f"({catalog_sum} vs {json_sum})"
                ),
                path=_CATALOG.as_posix(),
            )
        )
    simulation_year = catalog_values.get("SIMULATION_YEAR")
    departure_year = _year(catalog_values.get("DEPARTURE_DATE"))
    if (
        type(simulation_year) is int
        and departure_year is not None
        and simulation_year == departure_year
    ):
        findings.append(
            Finding(
                gate=GATE,
                code="simulation_not_separated",
                message="simulation year and official departure year are the same",
                path=_CATALOG.as_posix(),
            )
        )


def _year(value: object) -> int | None:
    if not isinstance(value, str) or len(value) < 4 or not value[:4].isdigit():
        return None
    return int(value[:4])


def _module_assignments(tree: ast.AST) -> dict[str, list[tuple[Any, int | None]]]:
    assigned: dict[str, list[tuple[Any, int | None]]] = {}
    for statement in tree.body if isinstance(tree, ast.Module) else []:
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
        literal = _literal(value)
        if literal is None:
            continue
        assigned.setdefault(target.id, []).append((literal, statement.lineno))
    return assigned


def _literal(node: ast.AST) -> Any | None:
    if isinstance(node, ast.Constant) and type(node.value) in {int, str}:
        return node.value
    return None
