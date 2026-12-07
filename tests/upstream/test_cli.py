"""``python -m voice_ai.upstream --check-dir`` stays offline."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from tests.upstream.recorded import LATITUDE, LONGITUDE, NOW, STAMP, load
from voice_ai.upstream import OpenMeteoMarineAdapter
from voice_ai.upstream.allowlist import ALLOWED_PATHS, FORBIDDEN_HOSTS
from voice_ai.upstream.bounds import BOUNDS
from voice_ai.upstream.cli import main

ROOT = Path(__file__).resolve().parents[2]
MARINE = load("marine.json")
FORECAST = load("forecast_kn.json")


def _store(directory: Path) -> None:
    OpenMeteoMarineAdapter().store(
        directory,
        MARINE,
        FORECAST,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=NOW,
    )


def test_check_dir_smoke(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _store(tmp_path)
    code = main(["--check-dir", str(tmp_path), "--now", STAMP])
    captured = capsys.readouterr()
    assert code == 0
    report = json.loads(captured.out)
    assert report["ok"] is True
    assert report["network"] == "offline"
    assert report["fetch"] is None
    assert report["checked_at"] == STAMP
    lowered = captured.out.lower()
    for host in FORBIDDEN_HOSTS:
        assert host not in lowered


def test_stale_directory_exits_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _store(tmp_path)
    code = main(
        ["--check-dir", str(tmp_path), "--now", "2026-12-02T14:00:00Z"],
    )
    captured = capsys.readouterr()
    assert code == 1
    report = json.loads(captured.out)
    assert report["ok"] is False
    assert report["network"] == "offline"
    codes = {item["code"] for item in report["files"][0]["findings"]}
    assert codes == {"stale_age"}


def test_rejected_invocation_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2
    assert main(["--check-dir", "snapshots", "--now", "yesterday"]) == 2
    assert main(["--check-dir", "snapshots", "--max-age-hours", "0"]) == 2
    captured = capsys.readouterr()
    assert "naviguide" not in captured.err.lower()


def test_check_dir_does_not_construct_an_http_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _store(tmp_path)

    def refuse(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise AssertionError("http client constructed")

    monkeypatch.setattr(httpx.Client, "__init__", refuse)
    monkeypatch.setattr(httpx, "get", refuse)
    monkeypatch.setenv("SNAPSHOT_DIR", str(tmp_path / "somewhere-else"))
    assert main(["--check-dir", str(tmp_path), "--now", STAMP]) == 0


def test_cli_module_smoke(tmp_path: Path) -> None:
    _store(tmp_path)
    env = os.environ.copy()
    env["SNAPSHOT_DIR"] = str(tmp_path / "ignored")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "voice_ai.upstream",
            "--check-dir",
            str(tmp_path),
            "--now",
            STAMP,
        ],
        check=False,
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=env,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
    report = json.loads(completed.stdout)
    assert report["ok"] is True
    assert report["network"] == "offline"
    assert report["fetch"] is None
    for host in FORBIDDEN_HOSTS:
        assert host not in completed.stdout.lower()
        assert host not in completed.stderr.lower()


def test_doc_covers_the_budget_allowlist_and_bounds() -> None:
    text = (ROOT / "docs" / "VA-23-UPSTREAM-WEATHER.md").read_text(encoding="utf-8")
    assert "--check-dir" in text
    assert "--fetch-live" in text
    assert "does not open a socket" in text
    assert "gfs_cycle.json" in text
    assert "sea_state.json" in text
    assert "grib_summary.json" in text
    for host in FORBIDDEN_HOSTS:
        assert host in text
    for host in ALLOWED_PATHS:
        assert host in text
    for field, (low, high) in BOUNDS.items():
        assert field in text
        assert f"{low:g}" in text
        assert f"{high:g}" in text


def test_package_sources_have_no_payment_path_and_one_client() -> None:
    package = ROOT / "voice_ai" / "upstream"
    money = ("paypal", "stripe", "credit card", "carte bancaire", "checkout")
    client_files = []
    for path in package.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        for token in money:
            assert token not in lowered, path.name
        if "httpx.Client" in text:
            client_files.append(path.name)
        if path.name != "cli.py":
            assert "import httpx" not in text
            assert "urllib.request" not in text
    assert client_files == ["cli.py"]
