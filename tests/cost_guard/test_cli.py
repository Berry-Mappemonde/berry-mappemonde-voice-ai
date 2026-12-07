"""Offline ``python -m voice_ai.cost_guard --simulate-cap`` smoke test."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

from voice_ai.cost_guard.cli import main

ROOT = Path(__file__).resolve().parents[2]
_CLEARED = (
    "TWILIO_AUTH_TOKEN",
    "VOICE_AI_COST_CAP_USD",
    "VOICE_AI_COST_GUARD_STATE_PATH",
    "VOICE_AI_GEO_ALLOWLIST",
    "PUBLIC_BASE_URL",
)


def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    for name in _CLEARED:
        env.pop(name, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def test_simulate_cap_cli_exits_zero() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.cost_guard", "--simulate-cap"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env=_child_env(),
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stderr == ""
    assert "active=true" in completed.stdout
    assert "twiml=ok" in completed.stdout
    assert "network_calls=0" in completed.stdout
    assert "cap_usd=5.00" in completed.stdout
    assert "trigger_count=1" in completed.stdout
    xml = completed.stdout[completed.stdout.index("<?xml") :]
    root = ElementTree.fromstring(xml)
    assert [child.tag for child in list(root)] == ["Say", "Say", "Hangup"]
    for tag in ("Pay", "Gather", "Dial"):
        assert ("<" + tag).lower() not in xml.lower()


def test_cli_without_the_flag_exits_2() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.cost_guard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
        env=_child_env(),
    )
    assert completed.returncode == 2


def test_simulate_cap_in_process_exits_zero() -> None:
    assert main(["--simulate-cap"]) == 0
    assert main(["--help"]) == 0
    assert main([]) == 2
