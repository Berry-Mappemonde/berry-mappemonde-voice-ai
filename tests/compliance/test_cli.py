"""CLI smoke tests. The gate exits 0 on pass, 1 on fail, and places no network call."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from voice_ai.compliance.cli import main
from voice_ai.eval.netguard import install_net_guard

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "voice_ai" / "compliance"
PHONE = "+1 555 555 0199"
HOSTS = ("naviguide.fr", "escales.naviguide.fr", "blueintelligence.online")


def test_package_source_has_no_urls_hosts_or_phone_numbers():
    text = "\n".join(path.read_text(encoding="utf-8") for path in sorted(PACKAGE.glob("*.py")))
    assert "http://" not in text
    assert "https://" not in text
    assert PHONE not in text
    assert "5555550199" not in text
    for host in HOSTS:
        assert host not in text


def test_check_flag_is_required(capsys: pytest.CaptureFixture[str]):
    assert main([]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--check" in captured.err


def test_unknown_format_exits_2():
    assert main(["--check", "--format", "yaml"]) == 2


def test_in_process_text_check_passes(capsys: pytest.CaptureFixture[str]):
    with install_net_guard() as guard:
        code = main(["--check", "--format", "text"])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    assert "Result: PASS" in captured.out
    assert "Network calls: 0" in captured.out
    assert "15 May 2027" in captured.out
    assert "38,747" in captured.out
    assert "virtual simulation" in captured.out
    assert PHONE not in captured.out
    assert guard.network_calls == 0
    assert guard.forbidden_calls == 0


def test_in_process_json_check_passes(capsys: pytest.CaptureFixture[str]):
    with install_net_guard() as guard:
        code = main(["--check", "--format", "json"])
    captured = capsys.readouterr()
    assert code == 0
    payload = json.loads(captured.out)
    assert payload["passed"] is True
    assert payload["network_calls"] == 0
    assert payload["payment_by_voice"] is False
    assert payload["suite"] == "va-27"
    assert payload["expedition"]["departure_date"] == "2027-05-15"
    assert payload["expedition"]["route_nm"] == 38747
    assert payload["expedition"]["crew"] == 6
    assert payload["expedition"]["film_year"] == 2026
    assert guard.network_calls == 0
    assert guard.forbidden_calls == 0


def test_failed_check_exits_1(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    from voice_ai.compliance import report as report_mod

    original = report_mod.run_checks

    def wrapped(manager=None):
        checks = original(manager)
        return [*checks, {"id": "forced", "passed": False, "summary": "forced failure"}]

    monkeypatch.setattr(report_mod, "run_checks", wrapped)
    code = main(["--check", "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["passed"] is False
    assert payload["checks"][-1]["id"] == "forced"


@pytest.mark.parametrize("fmt", ["text", "json"])
def test_module_cli_exits_zero(fmt: str):
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.compliance", "--check", "--format", fmt],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert PHONE not in completed.stdout
    assert "https://" not in completed.stdout
    for host in HOSTS:
        assert host not in completed.stdout
    if fmt == "json":
        payload = json.loads(completed.stdout)
        assert payload["passed"] is True
        assert payload["network_calls"] == 0
        assert payload["payment_by_voice"] is False
        assert payload["expedition"]["departure_date"] == "2027-05-15"
        assert payload["expedition"]["route_nm"] == 38747
        assert payload["expedition"]["crew"] == 6
        assert "virtual simulation" in payload["disclosures"]["en"]["text"]
        assert "simulation virtuelle" in payload["disclosures"]["fr"]["text"]
    else:
        assert "Result: PASS" in completed.stdout
        assert "Network calls: 0" in completed.stdout
        assert "AI transparency" in completed.stdout
        assert "15 May 2027" in completed.stdout
        assert "2027-05-15" in completed.stdout
        assert "38,747" in completed.stdout
        assert "virtual simulation" in completed.stdout
        assert "oublie-moi" in completed.stdout
