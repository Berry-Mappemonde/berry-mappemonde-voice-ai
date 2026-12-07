"""LICENSE and NOTICE provenance: present files pass, a gap fails."""

from __future__ import annotations

from pathlib import Path

from tests.release_check.support import NOTICE_TEXT, REPO_ROOT, codes, provenance_files, write_tree
from voice_ai.release_check.provenance import check_provenance


def test_license_and_notice_pass(tmp_path: Path) -> None:
    write_tree(tmp_path, provenance_files())
    result = check_provenance(tmp_path)
    assert result.passed is True, result.findings


def test_missing_license_fails(tmp_path: Path) -> None:
    files = provenance_files()
    del files["LICENSE"]
    write_tree(tmp_path, files)
    result = check_provenance(tmp_path)
    assert result.passed is False
    assert "missing_license" in codes(result)


def test_empty_license_fails(tmp_path: Path) -> None:
    files = provenance_files()
    files["LICENSE"] = " \n"
    write_tree(tmp_path, files)
    result = check_provenance(tmp_path)
    assert result.passed is False
    assert "empty_license" in codes(result)


def test_notice_without_citation_fails(tmp_path: Path) -> None:
    files = provenance_files()
    files["NOTICE"] = NOTICE_TEXT.replace(
        "(see vendor/naviguide/LICENSE-NAVIGUIDE-MIT)",
        "vendor/naviguide/LICENSE-NAVIGUIDE-MIT",
    )
    write_tree(tmp_path, files)
    result = check_provenance(tmp_path)
    assert result.passed is False
    assert "notice_provenance" in codes(result)


def test_missing_mit_file_fails(tmp_path: Path) -> None:
    files = provenance_files()
    del files["vendor/naviguide/LICENSE-NAVIGUIDE-MIT"]
    write_tree(tmp_path, files)
    result = check_provenance(tmp_path)
    assert result.passed is False
    assert "missing_third_party_license" in codes(result)


def test_remote_citation_fails(tmp_path: Path) -> None:
    files = provenance_files()
    files["NOTICE"] = (
        "Berry-Mappemonde\n"
        "NAVIGUIDE\n"
        "MIT License\n"
        "vendor/naviguide/LICENSE-NAVIGUIDE-MIT\n"
        "(see https://example.com/LICENSE)\n"
    )
    write_tree(tmp_path, files)
    result = check_provenance(tmp_path)
    assert result.passed is False
    assert "path_escape" in codes(result)


def test_live_repo_passes() -> None:
    result = check_provenance(REPO_ROOT)
    assert result.passed is True, result.findings
