"""Subpackage discovery against temporary trees and this checkout."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from voice_ai.integrator.audit import AuditError, SubpackageAudit, glob_matches

ROOT = Path(__file__).resolve().parents[2]


def _write(root: Path, relative: str, text: str = "") -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _clean_tree(root: Path) -> Path:
    _write(root, "voice_ai/__init__.py", '"""voice"""\n')
    _write(root, "voice_ai/tools/__init__.py", '"""tools"""\n')
    _write(root, "voice_ai/tools/data/expedition.json", "{}\n")
    _write(root, "vendor/naviguide/__init__.py", '"""vendored"""\n')
    _write(root, "vendor/naviguide/LICENSE-NAVIGUIDE-MIT", "MIT License\n")
    _write(
        root,
        "pyproject.toml",
        """
[tool.setuptools]
packages = [
    "voice_ai.tools",
    "voice_ai",
    "voice_ai.naviguide",
]

[tool.setuptools.package-dir]
"voice_ai.naviguide" = "vendor/naviguide"

[tool.setuptools.package-data]
"voice_ai.tools" = ["data/*.json"]
"voice_ai.naviguide" = ["LICENSE-NAVIGUIDE-MIT"]
""".lstrip(),
    )
    return root


def test_glob_star_does_not_cross_directories() -> None:
    assert glob_matches("fixtures/*.json", "fixtures/a.json") is True
    assert glob_matches("*.json", "top.json") is True
    assert glob_matches("*.json", "fixtures/a.json") is False
    assert glob_matches("fixtures/*.json", "fixtures/nested/a.json") is False
    assert glob_matches("static/**/*.js", "static/css/app.js") is True
    assert glob_matches("LICENSE-NAVIGUIDE-MIT", "LICENSE-NAVIGUIDE-MIT") is True


def test_clean_tree_matches_and_snippet_round_trips(tmp_path: Path) -> None:
    root = _clean_tree(tmp_path)
    audit = SubpackageAudit(root)
    assert audit.clean is True
    assert audit.exit_code == 0
    assert audit.undeclared_packages == ()
    assert audit.missing_packages == ()
    assert audit.undeclared_data == ()
    assert audit.stale_data_globs == ()
    assert audit.discovered_packages == (
        "voice_ai",
        "voice_ai.naviguide",
        "voice_ai.tools",
    )
    assert audit.package_dir == {"voice_ai.naviguide": "vendor/naviguide"}
    assert audit.package_data == {
        "voice_ai.naviguide": ("LICENSE-NAVIGUIDE-MIT",),
        "voice_ai.tools": ("data/*.json",),
    }
    document = tomllib.loads(audit.snippet())
    setuptools = document["tool"]["setuptools"]
    assert setuptools["packages"] == [
        "voice_ai",
        "voice_ai.naviguide",
        "voice_ai.tools",
    ]
    assert setuptools["package-dir"] == {"voice_ai.naviguide": "vendor/naviguide"}
    (root / "pyproject.toml").write_text(audit.snippet(), encoding="utf-8")
    again = SubpackageAudit(root)
    assert again.clean is True
    assert again.snippet() == audit.snippet()


def test_missing_package_and_undeclared_package_are_both_reported(tmp_path: Path) -> None:
    root = _clean_tree(tmp_path)
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    text = text.replace(
        '"voice_ai.tools",\n',
        '"voice_ai.tools",\n    "voice_ai.gone",\n',
    )
    (root / "pyproject.toml").write_text(text, encoding="utf-8")
    _write(root, "voice_ai/web/__init__.py", '"""web"""\n')
    _write(root, "voice_ai/web/ui/__init__.py", '"""ui"""\n')
    _write(root, "voice_ai/web/ui/assets/app.js", "console.log(1)\n")
    _write(root, "voice_ai/web/ui/assets/app.css", "body{}\n")

    audit = SubpackageAudit(root)
    assert audit.clean is False
    assert audit.exit_code == 1
    assert audit.missing_packages == ("voice_ai.gone",)
    assert audit.undeclared_packages == ("voice_ai.web", "voice_ai.web.ui")
    gaps = {(item.package, item.glob, item.files) for item in audit.undeclared_data}
    assert ("voice_ai.web.ui", "assets/*.css", ("assets/app.css",)) in gaps
    assert ("voice_ai.web.ui", "assets/*.js", ("assets/app.js",)) in gaps
    assert all(item.package != "voice_ai.web" for item in audit.undeclared_data)
    snippet = audit.snippet()
    assert "voice_ai.gone" not in snippet
    assert "voice_ai.web.ui" in snippet
    assert "assets/*.js" in snippet
    (root / "pyproject.toml").write_text(snippet, encoding="utf-8")
    # The declared-but-absent package is intentionally dropped from the snippet.
    assert SubpackageAudit(root).missing_packages == ()
    assert SubpackageAudit(root).clean is True


def test_undeclared_json_glob_and_root_glob_do_not_hide_nested_files(tmp_path: Path) -> None:
    root = tmp_path
    _write(root, "voice_ai/__init__.py")
    _write(root, "voice_ai/top.json", "{}\n")
    _write(root, "voice_ai/nested/inner.json", "{}\n")
    _write(
        root,
        "pyproject.toml",
        """
[tool.setuptools]
packages = ["voice_ai"]

[tool.setuptools.package-data]
"voice_ai" = ["*.json"]
""".lstrip(),
    )
    audit = SubpackageAudit(root)
    assert audit.undeclared_packages == ()
    assert audit.missing_packages == ()
    assert [(item.glob, item.files) for item in audit.undeclared_data] == [
        ("nested/*.json", ("nested/inner.json",)),
    ]
    assert audit.package_data["voice_ai"] == ("*.json", "nested/*.json")
    (root / "pyproject.toml").write_text(audit.snippet(), encoding="utf-8")
    assert SubpackageAudit(root).clean is True


def test_stale_glob_is_reported_and_omitted_from_the_snippet(tmp_path: Path) -> None:
    root = _clean_tree(tmp_path)
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    text = text.replace(
        '"voice_ai.tools" = ["data/*.json"]',
        '"voice_ai.tools" = ["data/*.json", "missing/*.json"]',
    )
    (root / "pyproject.toml").write_text(text, encoding="utf-8")
    audit = SubpackageAudit(root)
    assert audit.clean is False
    assert [(item.package, item.glob) for item in audit.stale_data_globs] == [
        ("voice_ai.tools", "missing/*.json"),
    ]
    assert "missing/*.json" not in audit.snippet()
    assert audit.package_data["voice_ai.tools"] == ("data/*.json",)
    (root / "pyproject.toml").write_text(audit.snippet(), encoding="utf-8")
    assert SubpackageAudit(root).clean is True


def test_package_dir_outside_the_root_is_not_read(tmp_path: Path) -> None:
    root = tmp_path / "checkout"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    _write(root, "voice_ai/__init__.py")
    _write(outside, "__init__.py", "SECRET = 'do-not-read'\n")
    _write(
        root,
        "pyproject.toml",
        """
[tool.setuptools]
packages = ["voice_ai", "voice_ai.secret"]

[tool.setuptools.package-dir]
"voice_ai.secret" = "../outside"
""".lstrip(),
    )
    audit = SubpackageAudit(root)
    assert audit.missing_packages == ("voice_ai.secret",)
    assert "voice_ai.secret" not in audit.discovered
    assert "SECRET" not in audit.snippet()
    assert list(outside.iterdir()) == [outside / "__init__.py"]


def test_src_layout_is_discovered(tmp_path: Path) -> None:
    root = tmp_path
    _write(root, "src/voice_ai/__init__.py")
    _write(root, "src/voice_ai/web/__init__.py")
    _write(root, "src/voice_ai/web/static/app.js", "\n")
    _write(
        root,
        "pyproject.toml",
        """
[tool.setuptools]
packages = ["voice_ai", "voice_ai.web"]

[tool.setuptools.package-dir]
"" = "src"

[tool.setuptools.package-data]
"voice_ai.web" = ["static/*.js"]
""".lstrip(),
    )
    audit = SubpackageAudit(root)
    assert audit.clean is True
    assert audit.discovered_packages == ("voice_ai", "voice_ai.web")
    assert audit.package_dir == {"": "src"}
    (root / "pyproject.toml").write_text(audit.snippet(), encoding="utf-8")
    again = SubpackageAudit(root)
    assert again.clean is True
    assert again.package_dir == {"": "src"}


def test_malformed_pyproject_raises(tmp_path: Path) -> None:
    root = tmp_path
    _write(root, "voice_ai/__init__.py")
    _write(root, "pyproject.toml", "packages = [\n")
    with pytest.raises(AuditError, match="could not be parsed"):
        SubpackageAudit(root)


def test_checkout_packages_and_data_match() -> None:
    audit = SubpackageAudit(ROOT)
    assert audit.clean is True
    assert audit.missing_packages == ()
    assert audit.undeclared_packages == ()
    assert audit.undeclared_data == ()
    assert audit.stale_data_globs == ()
    assert audit.package_dir == {"voice_ai.naviguide": "vendor/naviguide"}
    assert audit.package_data["voice_ai.harness"] == ("fixtures/*.json",)
    assert audit.package_data["voice_ai.naviguide"] == ("LICENSE-NAVIGUIDE-MIT",)
    assert audit.package_data["voice_ai.submission"] == ("pack/*.md",)
    assert audit.package_data["voice_ai.tools"] == ("data/*.json",)
    assert "voice_ai.integrator" in audit.snippet()
    assert "voice_ai.submission" in audit.snippet()
    parsed = tomllib.loads(audit.snippet())
    packages = parsed["tool"]["setuptools"]["packages"]
    assert packages == sorted(packages)
    assert "voice_ai.integrator" in packages
    assert "voice_ai.submission" in packages
    assert audit.exit_code == 0


def test_page_art_and_fonts_left_out_of_package_data_are_reported(tmp_path: Path) -> None:
    root = _clean_tree(tmp_path)
    _write(root, "voice_ai/ui_assets/__init__.py", '"""assets"""\n')
    _write(root, "voice_ai/ui_assets/static/art/yacht.avif", "avif")
    _write(root, "voice_ai/ui_assets/static/art/yacht.webp", "webp")
    _write(root, "voice_ai/ui_assets/static/fonts/serif.woff2", "woff2")
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    text = text.replace('"voice_ai.tools",\n', '"voice_ai.tools",\n    "voice_ai.ui_assets",\n')
    declared = '"voice_ai.ui_assets" = ["static/art/*.webp"]\n'
    (root / "pyproject.toml").write_text(text + declared, encoding="utf-8")

    audit = SubpackageAudit(root)
    assert audit.clean is False
    gaps = {(item.package, item.glob) for item in audit.undeclared_data}
    assert gaps == {
        ("voice_ai.ui_assets", "static/art/*.avif"),
        ("voice_ai.ui_assets", "static/fonts/*.woff2"),
    }

    complete = '"voice_ai.ui_assets" = ["static/art/*.avif", "static/art/*.webp", '
    complete += '"static/fonts/*.woff2"]\n'
    (root / "pyproject.toml").write_text(text + complete, encoding="utf-8")
    assert SubpackageAudit(root).clean is True
