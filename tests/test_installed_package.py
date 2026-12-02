"""Non-editable install test: the installed copy carries every package and data file.

CI and local dev use an editable install, which reads the source tree, so a
package missing from ``[tool.setuptools] packages`` or a data file missing from
``package-data`` only fails in the Docker image. This test installs a copy of
the project into a fresh venv, the way the Dockerfile does, and checks the
installed copy against the source tree.

It needs network access to install dependencies from PyPI.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "voice_ai"
VENDORED = ROOT / "vendor" / "naviguide"
BUILD_FILES = ("pyproject.toml", "README.md")
SKIP_DIRS = {"__pycache__"}

CHECK_SCRIPT = r"""
import importlib
import json
import sys
from importlib.resources import files
from pathlib import Path

expected = json.loads(sys.argv[1])
site = Path(sys.argv[2]).resolve()

for name in expected["modules"]:
    module = importlib.import_module(name)
    origin = Path(module.__file__).resolve()
    assert origin.is_relative_to(site), f"{name} imported from {origin}, not {site}"

missing = [rel for rel in expected["data_files"] if not files("voice_ai").joinpath(rel).is_file()]
assert not missing, f"data files missing from the installed copy: {missing}"

license_file = files("voice_ai.naviguide").joinpath("LICENSE-NAVIGUIDE-MIT")
assert license_file.is_file(), "LICENSE-NAVIGUIDE-MIT missing from voice_ai.naviguide"

from fastapi import FastAPI
from voice_ai.orchestrator.app import create_captain_app

assert isinstance(create_captain_app(), FastAPI)
print("ok")
"""


def _package_dirs(root: Path) -> list[Path]:
    return [
        path
        for path in [root, *sorted(root.rglob("*"))]
        if path.is_dir()
        and not SKIP_DIRS.intersection(path.relative_to(root).parts)
        and (path / "__init__.py").is_file()
    ]


def _expected_modules() -> list[str]:
    modules = [".".join(d.relative_to(ROOT).parts) for d in _package_dirs(PACKAGE)]
    modules += [
        ".".join(("voice_ai", "naviguide", *d.relative_to(VENDORED).parts))
        for d in _package_dirs(VENDORED)
    ]
    return modules


def _expected_data_files() -> list[str]:
    return [
        path.relative_to(PACKAGE).as_posix()
        for path in sorted(PACKAGE.rglob("*"))
        if path.is_file()
        and path.suffix not in {".py", ".pyc"}
        and not SKIP_DIRS.intersection(path.relative_to(PACKAGE).parts)
    ]


def _venv_python(env_dir: Path) -> Path:
    return env_dir / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def test_non_editable_install_has_every_package_and_data_file(tmp_path: Path) -> None:
    modules = _expected_modules()
    assert "voice_ai.naviguide" in modules
    assert "voice_ai.orchestrator" in modules

    src = tmp_path / "src"
    src.mkdir()
    for name in BUILD_FILES:
        shutil.copy2(ROOT / name, src / name)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(PACKAGE, src / "voice_ai", ignore=ignore)
    shutil.copytree(ROOT / "vendor", src / "vendor", ignore=ignore)

    env_dir = tmp_path / "venv"
    # Symlink like `python -m venv` does on POSIX: a copied interpreter from a
    # relocatable build (uv, python-build-standalone) cannot find libpython.
    venv.create(env_dir, with_pip=True, symlinks=os.name != "nt")
    python = _venv_python(env_dir)

    install = subprocess.run(
        [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", str(src)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )
    assert install.returncode == 0, install.stdout + install.stderr

    site = subprocess.run(
        [str(python), "-I", "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    expected = {"modules": modules, "data_files": _expected_data_files()}
    check = subprocess.run(
        [str(python), "-I", "-c", CHECK_SCRIPT, json.dumps(expected), site],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert check.returncode == 0, check.stdout + check.stderr
    assert check.stdout.strip() == "ok"
