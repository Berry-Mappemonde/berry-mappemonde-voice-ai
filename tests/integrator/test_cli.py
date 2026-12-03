"""CLI smoke tests for ``python -m voice_ai.integrator``."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from voice_ai.integrator.cli import main

ROOT = Path(__file__).resolve().parents[2]


def test_audit_text_and_json_on_a_clean_tree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    voice = tmp_path / "voice_ai"
    voice.mkdir()
    (voice / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[tool.setuptools]\npackages = ["voice_ai"]\n',
        encoding="utf-8",
    )
    assert main(["--audit", "--root", str(tmp_path), "--format", "text"]) == 0
    text = capsys.readouterr()
    assert text.err == ""
    assert "status: clean" in text.out
    assert "Undeclared packages:" in text.out
    assert "(none)" in text.out
    assert "--- snippet ---" not in text.out

    assert main(["--audit", "--root", str(tmp_path), "--format", "json", "--snippet"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["clean"] is True
    assert payload["exit_code"] == 0
    assert payload["undeclared_packages"] == []
    assert payload["missing_packages"] == []
    assert "voice_ai" in payload["snippet"]
    assert "snippet" in payload


def test_audit_requires_the_flag_and_rejects_a_bad_tree(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main([]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--audit is required" in captured.err

    assert main(["--snippet", "--root", str(tmp_path)]) == 2
    (tmp_path / "pyproject.toml").write_text("packages = [\n", encoding="utf-8")
    assert main(["--audit", "--root", str(tmp_path), "--format", "json"]) == 2
    assert "could not be parsed" in capsys.readouterr().err


def test_module_audit_text_and_json() -> None:
    text = subprocess.run(
        [sys.executable, "-m", "voice_ai.integrator", "--audit", "--format", "text"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert text.returncode == 0, text.stderr
    assert text.stderr == ""
    assert "status: clean" in text.stdout
    assert "Undeclared packages:" in text.stdout
    assert "  (none)" in text.stdout
    assert "voice_ai.integrator" not in text.stdout
    assert "Missing packages:" in text.stdout

    document = subprocess.run(
        [sys.executable, "-m", "voice_ai.integrator", "--audit", "--format", "json", "--snippet"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert document.returncode == 0, document.stderr
    assert document.stderr == ""
    payload = json.loads(document.stdout)
    assert payload["clean"] is True
    assert payload["exit_code"] == 0
    assert payload["undeclared_packages"] == []
    assert payload["missing_packages"] == []
    assert "voice_ai.integrator" in payload["snippet"]
    assert "voice_ai.submission" in payload["snippet"]
    assert payload["snippet"].startswith("[tool.setuptools]\n")
