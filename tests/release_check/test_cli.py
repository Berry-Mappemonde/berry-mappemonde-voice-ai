"""CLI smoke: text and json on the live tree, and a deterministic tmp_path tree."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.release_check.support import REPO_ROOT, clean_repo_files, write_tree
from voice_ai.release_check.cli import main


def test_text_and_json_on_the_live_repo(capsys: pytest.CaptureFixture[str]) -> None:
    text_code = main(["--format", "text", "--root", str(REPO_ROOT)])
    text = capsys.readouterr().out
    assert text_code == 0
    assert "VA-25 release readiness: PASS" in text
    assert "network_calls: 0" in text
    assert "findings: 0" in text
    assert "[PASS] forbidden-domains" in text
    assert "[PASS] zero-money-by-phone" in text
    assert "[PASS] expedition-facts" in text
    assert "[PASS] packaging-parity" in text
    assert "[PASS] license-notice" in text
    assert "voice_ai.release_check" in text
    assert "tmp_path" in text

    json_code = main(["--format", "json", "--root", str(REPO_ROOT)])
    payload = json.loads(capsys.readouterr().out)
    assert json_code == 0
    assert payload["passed"] is True
    assert payload["exit_code"] == 0
    assert payload["network_calls"] == 0
    assert payload["version"] == "va-25"
    assert [gate["gate"] for gate in payload["gates"]] == [
        "forbidden-domains",
        "zero-money-by-phone",
        "expedition-facts",
        "packaging-parity",
        "license-notice",
    ]
    assert all(gate["passed"] is True for gate in payload["gates"])


def test_module_cli_text_and_json() -> None:
    for report_format, needle in (
        ("text", "VA-25 release readiness: PASS"),
        ("json", '"passed": true'),
    ):
        completed = subprocess.run(
            [sys.executable, "-m", "voice_ai.release_check", "--format", report_format],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        assert needle in completed.stdout
        assert completed.stderr == ""


def test_tmp_tree_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_tree(tmp_path, clean_repo_files())
    code = main(["--format", "json", "--root", str(tmp_path)])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["passed"] is True
    assert payload["network_calls"] == 0


def test_tmp_tree_violation_exits_1(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = clean_repo_files()
    files["voice_ai/leak.py"] = 'URL = "https://naviguide.fr/film"\n'
    write_tree(tmp_path, files)
    code = main(["--format", "json", "--root", str(tmp_path)])
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["passed"] is False
    assert payload["exit_code"] == 1
    domains = next(gate for gate in payload["gates"] if gate["gate"] == "forbidden-domains")
    assert domains["passed"] is False
    assert domains["findings"][0]["code"] == "reference"


def test_bad_format_exits_2() -> None:
    assert main(["--format", "xml"]) == 2


def test_no_self_exclude_on_the_live_repo_exits_1(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--format", "json", "--no-self-exclude", "--root", str(REPO_ROOT)])
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    packaging = next(gate for gate in payload["gates"] if gate["gate"] == "packaging-parity")
    assert packaging["passed"] is False
    assert any("voice_ai.release_check" in item["message"] for item in packaging["findings"])


def test_checklist_documents_the_gate() -> None:
    text = (REPO_ROOT / "docs" / "VA-25-RELEASE-CHECKLIST.md").read_text(encoding="utf-8")
    for needle in (
        "python -m voice_ai.release_check",
        "--format",
        "--no-self-exclude",
        "tmp_path",
        "2027-05-15",
        "15 May 2027",
        "38747",
        "38,747",
        "crew of 6",
        "2026 virtual simulation",
        "naviguide.fr",
        "escales.naviguide.fr",
        "blueintelligence.online",
        "LICENSE",
        "NOTICE",
        "pytest",
        "ruff",
        "gitleaks",
        "Clément",
        "Hamid",
    ):
        assert needle in text
