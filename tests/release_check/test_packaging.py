"""Packaging parity: disk packages must be listed, except the gate itself."""

from __future__ import annotations

from pathlib import Path

from tests.release_check.support import REPO_ROOT, codes, pyproject_listing, write_tree
from voice_ai.release_check.packaging import SELF_PACKAGE, check_packaging


def test_listed_packages_pass(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/__init__.py": "",
            "voice_ai/app/__init__.py": "",
            "pyproject.toml": pyproject_listing(["voice_ai", "voice_ai.app"]),
        },
    )
    result = check_packaging(tmp_path)
    assert result.passed is True, result.findings


def test_unlisted_package_fails(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/__init__.py": "",
            "voice_ai/extra/__init__.py": "",
            "pyproject.toml": pyproject_listing(["voice_ai"]),
        },
    )
    result = check_packaging(tmp_path)
    assert result.passed is False
    assert "package_not_listed" in codes(result)
    assert any("voice_ai.extra" in item.message for item in result.findings)


def test_self_package_is_excluded_by_default(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/__init__.py": "",
            "voice_ai/release_check/__init__.py": "",
            "pyproject.toml": pyproject_listing(["voice_ai"]),
        },
    )
    result = check_packaging(tmp_path)
    assert result.passed is True, result.findings
    assert any(SELF_PACKAGE in note and "tmp_path" in note for note in result.notes)


def test_self_package_is_required_when_asked(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/__init__.py": "",
            "voice_ai/release_check/__init__.py": "",
            "pyproject.toml": pyproject_listing(["voice_ai"]),
        },
    )
    result = check_packaging(tmp_path, exclude_self=False)
    assert result.passed is False
    assert "package_not_listed" in codes(result)
    assert any(SELF_PACKAGE in item.message for item in result.findings)


def test_package_dir_target_passes(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/__init__.py": "",
            "vendor/naviguide/__init__.py": "",
            "pyproject.toml": pyproject_listing(
                ["voice_ai", "voice_ai.naviguide"],
                {"voice_ai.naviguide": "vendor/naviguide"},
            ),
        },
    )
    assert check_packaging(tmp_path).passed is True


def test_package_dir_target_missing_fails(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/__init__.py": "",
            "pyproject.toml": pyproject_listing(
                ["voice_ai", "voice_ai.naviguide"],
                {"voice_ai.naviguide": "vendor/naviguide"},
            ),
        },
    )
    result = check_packaging(tmp_path)
    assert result.passed is False
    assert "package_dir_missing" in codes(result)


def test_missing_pyproject_fails(tmp_path: Path) -> None:
    write_tree(tmp_path, {"voice_ai/__init__.py": ""})
    result = check_packaging(tmp_path)
    assert result.passed is False
    assert "missing_pyproject" in codes(result)


def test_live_repo_passes_and_notes_the_exclusion() -> None:
    result = check_packaging(REPO_ROOT)
    assert result.passed is True, result.findings
    assert any(SELF_PACKAGE in note and "tmp_path" in note for note in result.notes)
    required = check_packaging(REPO_ROOT, exclude_self=False)
    assert required.passed is False
    assert any(SELF_PACKAGE in item.message for item in required.findings)
