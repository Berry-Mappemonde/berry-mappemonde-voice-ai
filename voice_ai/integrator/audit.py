"""Compare on-disk ``voice_ai`` packages with ``[tool.setuptools]``.

A package is a directory that contains ``__init__.py``. Data assets are JSON
files, Markdown, static web files (pages, images, fonts), and license-style
names with no suffix.
The scan reads the checkout only.
"""

from __future__ import annotations

import fnmatch
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATA_SUFFIXES = frozenset(
    {
        ".avif",
        ".css",
        ".gif",
        ".html",
        ".ico",
        ".jpeg",
        ".jpg",
        ".js",
        ".json",
        ".md",
        ".png",
        ".svg",
        ".txt",
        ".webmanifest",
        ".webp",
        ".woff2",
        ".xml",
    }
)
_LICENSE_PREFIXES = ("COPYING", "LICENSE", "NOTICE")
_PACKAGE_ROOT = "voice_ai"


class AuditError(ValueError):
    """The checkout or ``pyproject.toml`` could not be audited."""


@dataclass(frozen=True)
class UndeclaredData:
    """Data files on disk that no declared package-data glob covers."""

    package: str
    glob: str
    files: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"files": list(self.files), "glob": self.glob, "package": self.package}


@dataclass(frozen=True)
class StaleDataGlob:
    """A declared package-data glob that matches no file in the package."""

    package: str
    glob: str

    def to_dict(self) -> dict[str, str]:
        return {"glob": self.glob, "package": self.package}


@dataclass(frozen=True)
class _SetuptoolsConfig:
    packages: tuple[str, ...]
    package_dir: dict[str, str]
    package_data: dict[str, tuple[str, ...]]


class SubpackageAudit:
    """Difference between the ``voice_ai`` tree and ``[tool.setuptools]``."""

    def __init__(
        self,
        root: str | Path | None = None,
        pyproject: str | Path | None = None,
    ) -> None:
        self.root = Path(root).resolve() if root is not None else _default_root()
        self.pyproject_path = _pyproject_path(self.root, pyproject)
        loaded = _load_setuptools(self.pyproject_path)
        self.declared_packages = loaded.packages
        self.declared_package_dir = dict(loaded.package_dir)
        self.declared_package_data = {
            name: tuple(globs) for name, globs in loaded.package_data.items()
        }
        self.discovered = _discover_packages(self.root, loaded.package_dir)
        found = set(self.discovered)
        declared = set(self.declared_packages)
        self.undeclared_packages = tuple(sorted(found - declared))
        self.missing_packages = tuple(sorted(declared - found))
        data_files = {name: _data_files(path) for name, path in self.discovered.items()}
        undeclared, stale, recommended = _classify_data(data_files, loaded.package_data)
        self.undeclared_data = undeclared
        self.stale_data_globs = stale
        self.package_data = recommended
        self.package_dir = _recommended_package_dir(
            self.root,
            self.discovered,
            loaded.package_dir,
        )

    @property
    def discovered_packages(self) -> tuple[str, ...]:
        return tuple(sorted(self.discovered))

    @property
    def clean(self) -> bool:
        return not (
            self.undeclared_packages
            or self.missing_packages
            or self.undeclared_data
            or self.stale_data_globs
        )

    @property
    def exit_code(self) -> int:
        """``0`` when the tables match the tree, ``1`` when they do not."""
        return 0 if self.clean else 1

    def snippet(self) -> str:
        """Return the ``[tool.setuptools]`` tables that match the tree."""
        return render_snippet(
            packages=self.discovered_packages,
            package_dir=self.package_dir,
            package_data=self.package_data,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "clean": self.clean,
            "declared_packages": list(self.declared_packages),
            "discovered_packages": list(self.discovered_packages),
            "exit_code": self.exit_code,
            "missing_packages": list(self.missing_packages),
            "package_data": {key: list(value) for key, value in self.package_data.items()},
            "package_dir": dict(self.package_dir),
            "pyproject": str(self.pyproject_path),
            "root": str(self.root),
            "stale_data_globs": [item.to_dict() for item in self.stale_data_globs],
            "undeclared_data": [item.to_dict() for item in self.undeclared_data],
            "undeclared_packages": list(self.undeclared_packages),
        }


def render_snippet(
    *,
    packages: tuple[str, ...],
    package_dir: Mapping[str, str],
    package_data: Mapping[str, tuple[str, ...]],
) -> str:
    """Render the setuptools tables as TOML."""
    lines = ["[tool.setuptools]", "packages = ["]
    for name in packages:
        lines.append(f"    {_toml_string(name)},")
    lines.append("]")
    if package_dir:
        lines.append("")
        lines.append("[tool.setuptools.package-dir]")
        for name, relative in package_dir.items():
            lines.append(f"{_toml_string(name)} = {_toml_string(relative)}")
    if package_data:
        lines.append("")
        lines.append("[tool.setuptools.package-data]")
        for name, globs in package_data.items():
            rendered = ", ".join(_toml_string(pattern) for pattern in globs)
            lines.append(f"{_toml_string(name)} = [{rendered}]")
    lines.append("")
    return "\n".join(lines)


def glob_matches(pattern: str, relative: str) -> bool:
    """Return whether a setuptools package-data glob covers ``relative``.

    ``*`` does not cross a directory boundary. ``**`` covers any number of
    directories, including zero.
    """
    if not pattern or not relative:
        return False
    return _parts_match(
        tuple(Path(pattern).parts),
        tuple(Path(relative).parts),
    )


def _parts_match(pattern: tuple[str, ...], relative: tuple[str, ...]) -> bool:
    if not pattern:
        return not relative
    head, rest = pattern[0], pattern[1:]
    if head == "**":
        if _parts_match(rest, relative):
            return True
        if not relative:
            return False
        return _parts_match(pattern, relative[1:])
    if not relative:
        return False
    if not fnmatch.fnmatchcase(relative[0], head):
        return False
    return _parts_match(rest, relative[1:])


def _default_root() -> Path:
    here = Path(__file__).resolve()
    candidate = here.parents[2]
    if (candidate / "pyproject.toml").is_file() and (candidate / _PACKAGE_ROOT).is_dir():
        return candidate
    cwd = Path.cwd().resolve()
    if (cwd / "pyproject.toml").is_file():
        return cwd
    raise AuditError("pyproject.toml not found from the integrator or the working directory")


def _pyproject_path(root: Path, pyproject: str | Path | None) -> Path:
    if pyproject is None:
        return root / "pyproject.toml"
    candidate = Path(pyproject)
    if not candidate.is_absolute():
        candidate = root / candidate
    return candidate.resolve()


def _load_setuptools(path: Path) -> _SetuptoolsConfig:
    if not path.is_file():
        raise AuditError(f"pyproject.toml not found: {path}")
    try:
        with path.open("rb") as handle:
            document = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise AuditError(f"pyproject.toml could not be parsed: {exc}") from exc
    if not isinstance(document, dict):
        raise AuditError("pyproject.toml must be a table")
    tool = document.get("tool", {})
    if tool is None:
        tool = {}
    if not isinstance(tool, dict):
        raise AuditError("[tool] must be a table")
    setuptools = tool.get("setuptools", {})
    if setuptools is None:
        setuptools = {}
    if not isinstance(setuptools, dict):
        raise AuditError("[tool.setuptools] must be a table")
    return _SetuptoolsConfig(
        packages=_string_list(setuptools.get("packages", []), "packages"),
        package_dir=_string_table(setuptools.get("package-dir", {}), "package-dir"),
        package_data=_package_data_table(setuptools.get("package-data", {})),
    )


def _string_list(value: object, label: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise AuditError(f"{label} must be an array of strings")
    names: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str) or item.strip() == "":
            raise AuditError(f"{label} must be an array of strings")
        if item not in seen:
            seen.add(item)
            names.append(item)
    return tuple(names)


def _string_table(value: object, label: str) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise AuditError(f"{label} must be a table of strings")
    mapping: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str) or item.strip() == "":
            raise AuditError(f"{label} must be a table of strings")
        mapping[key] = item
    return mapping


def _package_data_table(value: object) -> dict[str, tuple[str, ...]]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise AuditError("package-data must be a table")
    table: dict[str, tuple[str, ...]] = {}
    for key, item in value.items():
        if not isinstance(key, str) or key.strip() == "":
            raise AuditError("package-data keys must be strings")
        table[key] = _string_list(item, f"package-data.{key}")
    return table


def _discover_packages(root: Path, package_dir: Mapping[str, str]) -> dict[str, Path]:
    found: dict[str, Path] = {}
    source_root = package_dir.get("")
    if source_root is None:
        voice = root / _PACKAGE_ROOT
        if _is_package(voice) and _inside(root, voice):
            for directory in _walk_packages(voice):
                found[_package_name(voice, directory)] = directory
    else:
        base = _safe_join(root, source_root)
        voice = None if base is None else base / _PACKAGE_ROOT
        if voice is not None and _is_package(voice) and _inside(root, voice):
            for directory in _walk_packages(voice):
                found[_package_name(voice, directory)] = directory
    for name, relative in package_dir.items():
        if name == "" or not _is_voice_package_name(name):
            continue
        mapped = _safe_join(root, relative)
        if mapped is not None and _is_package(mapped):
            found[name] = mapped
    return found


def _is_voice_package_name(name: str) -> bool:
    return name == _PACKAGE_ROOT or name.startswith(f"{_PACKAGE_ROOT}.")


def _walk_packages(voice: Path) -> list[Path]:
    packages: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(voice):
        dirnames[:] = sorted(
            name for name in dirnames if name != "__pycache__" and not name.startswith(".")
        )
        if "__init__.py" in filenames:
            packages.append(Path(dirpath))
    return packages


def _package_name(voice: Path, directory: Path) -> str:
    relative = directory.relative_to(voice)
    if not relative.parts:
        return _PACKAGE_ROOT
    return _PACKAGE_ROOT + "." + ".".join(relative.parts)


def _data_files(package_dir: Path) -> tuple[str, ...]:
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(package_dir):
        current = Path(dirpath)
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name != "__pycache__"
            and not name.startswith(".")
            and not (current / name / "__init__.py").is_file()
        )
        for name in sorted(filenames):
            if name.startswith(".") or name.endswith((".py", ".pyc", ".pyo")):
                continue
            if _is_data_file(name):
                found.append((current / name).relative_to(package_dir).as_posix())
    return tuple(found)


def _is_data_file(name: str) -> bool:
    suffix = Path(name).suffix.lower()
    if suffix in DATA_SUFFIXES:
        return True
    if suffix:
        return False
    upper = name.upper()
    return any(upper.startswith(prefix) for prefix in _LICENSE_PREFIXES)


def _classify_data(
    data_files: Mapping[str, tuple[str, ...]],
    declared: Mapping[str, tuple[str, ...]],
) -> tuple[tuple[UndeclaredData, ...], tuple[StaleDataGlob, ...], dict[str, tuple[str, ...]]]:
    undeclared: list[UndeclaredData] = []
    stale: list[StaleDataGlob] = []
    recommended: dict[str, tuple[str, ...]] = {}
    for package in sorted(set(data_files) | set(declared)):
        files = data_files.get(package, ())
        declared_globs = declared.get(package, ())
        covered: set[str] = set()
        used: list[str] = []
        for pattern in declared_globs:
            matches = [item for item in files if glob_matches(pattern, item)]
            if matches:
                used.append(pattern)
                covered.update(matches)
            else:
                stale.append(StaleDataGlob(package, pattern))
        uncovered = [item for item in files if item not in covered]
        extra: list[str] = []
        covered_by_extra: set[str] = set()
        for pattern in suggest_globs(uncovered):
            matched = tuple(item for item in uncovered if glob_matches(pattern, item))
            if not matched or pattern in used or pattern in extra:
                continue
            extra.append(pattern)
            covered_by_extra.update(matched)
            undeclared.append(UndeclaredData(package, pattern, matched))
        for item in uncovered:
            if item in covered_by_extra or item in extra:
                continue
            extra.append(item)
            undeclared.append(UndeclaredData(package, item, (item,)))
        chosen = tuple(used + extra)
        if chosen:
            recommended[package] = chosen
    return tuple(undeclared), tuple(stale), recommended


def suggest_globs(files: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    """Group data files into directory globs, one suffix at a time."""
    grouped: dict[tuple[str, str], list[str]] = {}
    exact: list[str] = []
    for relative in files:
        path = Path(relative)
        suffix = path.suffix
        if not suffix:
            exact.append(relative)
            continue
        parent = "" if str(path.parent) == "." else path.parent.as_posix()
        grouped.setdefault((parent, suffix), []).append(relative)
    globs: list[str] = []
    for parent, suffix in sorted(grouped):
        pattern = f"*{suffix}"
        globs.append(f"{parent}/{pattern}" if parent else pattern)
    globs.extend(sorted(exact))
    return tuple(globs)


def _recommended_package_dir(
    root: Path,
    discovered: Mapping[str, Path],
    declared: Mapping[str, str],
) -> dict[str, str]:
    """Keep ``package-dir`` only where the files do not sit at the default path.

    A ``"" = "src"`` root is kept when every discovered package lives under it.
    A package that lives somewhere else, such as ``vendor/naviguide``, keeps
    its own mapping. A root mapping is not emitted together with a package
    that still lives at the repository root, because setuptools would look
    for that package under the alternate root too.
    """
    root_resolved = root.resolve()
    source_root = declared.get("")
    at_default = False
    at_source = False
    explicit: dict[str, str] = {}
    for name in sorted(discovered):
        path = discovered[name].resolve()
        default = root_resolved.joinpath(*name.split("."))
        if path == default:
            at_default = True
            continue
        if source_root is not None:
            source_path = (root_resolved / source_root).joinpath(*name.split(".")).resolve()
            if path == source_path:
                at_source = True
                continue
        try:
            explicit[name] = path.relative_to(root_resolved).as_posix()
        except ValueError:
            continue
    if source_root is not None and at_source and not at_default:
        return {"": source_root, **explicit}
    if source_root is not None and at_source and at_default:
        for name in sorted(discovered):
            path = discovered[name].resolve()
            source_path = (root_resolved / source_root).joinpath(*name.split(".")).resolve()
            if path == source_path and name not in explicit:
                explicit[name] = path.relative_to(root_resolved).as_posix()
    return explicit


def _safe_join(root: Path, relative: str) -> Path | None:
    if relative.startswith(("/", "\\")) or "\x00" in relative:
        return None
    candidate = (root / relative).resolve()
    if not _inside(root, candidate):
        return None
    return candidate


def _inside(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def _is_package(path: Path) -> bool:
    return (path / "__init__.py").is_file()


def _toml_string(value: str) -> str:
    if "\n" in value or "\r" in value:
        raise AuditError("setuptools names must be single-line strings")
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
