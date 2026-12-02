"""``pyproject.toml`` subpackage discovery parity.

Every ``voice_ai.*`` package on disk must be listed in
``[tool.setuptools] packages``. A ``package-dir`` target must exist.
``voice_ai.release_check`` is the gate itself. This change does not edit
``pyproject.toml``, so the default run excludes only that package and says so.
Pass ``exclude_self=False`` (CLI ``--no-self-exclude``) to require the listing.
The pass and fail cases for that exclusion are tested on ``tmp_path``.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from voice_ai.release_check.model import Finding, GateResult, build_gate

GATE = "packaging-parity"
TITLE = "pyproject.toml subpackage discovery"
SELF_PACKAGE = "voice_ai.release_check"
SELF_NOTE = (
    "voice_ai.release_check is on disk and is not listed in pyproject.toml. "
    "This run excludes only that package. The gate's pass and fail cases are "
    "tested on tmp_path. Pass --no-self-exclude to require the listing."
)


def check_packaging(root: Path, *, exclude_self: bool = True) -> GateResult:
    """Compare on-disk ``voice_ai`` packages with the setuptools package list."""

    findings: list[Finding] = []
    notes: list[str] = []
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file():
        findings.append(
            Finding(
                gate=GATE,
                code="missing_pyproject",
                message="pyproject.toml is missing",
                path="pyproject.toml",
            )
        )
        return build_gate(GATE, TITLE, findings, notes)

    try:
        with pyproject.open("rb") as handle:
            document = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        findings.append(
            Finding(
                gate=GATE,
                code="invalid_pyproject",
                message=f"pyproject.toml cannot be parsed: {exc}",
                path="pyproject.toml",
            )
        )
        return build_gate(GATE, TITLE, findings, notes)

    packages, package_dir, listed = _declared(document, findings)
    if not listed:
        return build_gate(GATE, TITLE, findings, notes)

    disk = _disk_packages(root)
    excluded = {name for name in disk if exclude_self and _is_self(name)}
    for name in sorted(disk - packages - excluded):
        findings.append(
            Finding(
                gate=GATE,
                code="package_not_listed",
                message=f"{name} is on disk and missing from pyproject.toml",
                path=_package_path(name),
            )
        )
    if exclude_self and SELF_PACKAGE in disk and SELF_PACKAGE not in packages:
        notes.append(SELF_NOTE)

    for name in sorted(packages):
        if name in package_dir:
            target = _safe_relative(root, package_dir[name])
            if target is None or not (target / "__init__.py").is_file():
                findings.append(
                    Finding(
                        gate=GATE,
                        code="package_dir_missing",
                        message=f"{name} package-dir {package_dir[name]!r} has no __init__.py",
                        path="pyproject.toml",
                    )
                )
            continue
        location = root.joinpath(*name.split("."))
        if not (location / "__init__.py").is_file():
            findings.append(
                Finding(
                    gate=GATE,
                    code="declared_package_missing",
                    message=f"{name} is listed in pyproject.toml and is not a package on disk",
                    path="pyproject.toml",
                )
            )
    return build_gate(GATE, TITLE, findings, notes)


def _declared(
    document: object,
    findings: list[Finding],
) -> tuple[set[str], dict[str, str], bool]:
    if not isinstance(document, dict):
        findings.append(
            Finding(
                gate=GATE,
                code="invalid_pyproject",
                message="pyproject.toml must be a table",
                path="pyproject.toml",
            )
        )
        return set(), {}, False
    tool = document.get("tool", {})
    setuptools = tool.get("setuptools", {}) if isinstance(tool, dict) else {}
    if not isinstance(setuptools, dict):
        findings.append(
            Finding(
                gate=GATE,
                code="invalid_pyproject",
                message="[tool.setuptools] must be a table",
                path="pyproject.toml",
            )
        )
        return set(), {}, False
    raw_packages = setuptools.get("packages")
    if not isinstance(raw_packages, list) or not all(
        isinstance(item, str) for item in raw_packages
    ):
        findings.append(
            Finding(
                gate=GATE,
                code="invalid_pyproject",
                message="[tool.setuptools] packages must be a list of strings",
                path="pyproject.toml",
            )
        )
        return set(), {}, False
    raw_dir = setuptools.get("package-dir", {})
    package_dir: dict[str, str] = {}
    if raw_dir is None:
        raw_dir = {}
    if not isinstance(raw_dir, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in raw_dir.items()
    ):
        findings.append(
            Finding(
                gate=GATE,
                code="invalid_pyproject",
                message="[tool.setuptools] package-dir must map strings to strings",
                path="pyproject.toml",
            )
        )
        return set(), {}, False
    package_dir = {str(key): str(value) for key, value in raw_dir.items()}
    return set(raw_packages), package_dir, True


def _disk_packages(root: Path) -> set[str]:
    voice = root / "voice_ai"
    if not voice.is_dir():
        return set()
    found: set[str] = set()
    for init in voice.rglob("__init__.py"):
        if any(part in {"__pycache__", ".git"} or part.startswith(".") for part in init.parts):
            continue
        if init.is_symlink():
            continue
        try:
            relative_path = init.parent.resolve().relative_to(root.resolve())
        except ValueError:
            continue
        found.add(".".join(relative_path.parts))
    return found


def _is_self(name: str) -> bool:
    return name == SELF_PACKAGE or name.startswith(SELF_PACKAGE + ".")


def _package_path(name: str) -> str:
    return Path(*name.split(".")).as_posix()


def _safe_relative(root: Path, raw: str) -> Path | None:
    candidate = Path(raw)
    if candidate.is_absolute() or ".." in candidate.parts:
        return None
    resolved = (root / candidate).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        return None
    return resolved
