"""The staging kit: env template, logging config, and the script's required names."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "staging.sh"
TEMPLATE = ROOT / ".env.staging.example"


def _template_names() -> dict[str, str]:
    names = {}
    for line in TEMPLATE.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            names[key] = value
    return names


def test_every_name_the_script_requires_is_in_the_template():
    text = SCRIPT.read_text(encoding="utf-8")
    block = re.search(r"for name in (.*?); do", text, re.DOTALL)
    assert block is not None
    required = block.group(1).replace("\\", " ").split()
    assert required
    template = _template_names()
    assert set(required) <= set(template)


def test_template_holds_placeholders_only():
    for key, value in _template_names().items():
        if key.endswith(("_SID", "_TOKEN", "_KEY", "_SECRET", "_NUMBER")) and key != "CREW_DIAL_NUMBER":
            assert value == "<set-locally>", key
    assert _template_names()["CREW_DIAL_NUMBER"] == ""


def test_template_is_tracked_but_the_real_file_is_ignored():
    def ignored(path: str) -> bool:
        result = subprocess.run(
            ["git", "check-ignore", "-q", path], cwd=ROOT, check=False
        )
        return result.returncode == 0

    assert not ignored(".env.staging.example")
    assert ignored(".env.staging")
    assert ignored(".staging/captain.log")


def test_staging_logging_shows_captain_info_lines():
    config = json.loads((ROOT / "scripts" / "staging-logging.json").read_text(encoding="utf-8"))
    assert config["version"] == 1
    assert config["disable_existing_loggers"] is False
    assert config["loggers"]["voice_ai"]["level"] == "INFO"
    assert "--log-config scripts/staging-logging.json" in SCRIPT.read_text(encoding="utf-8")


def test_script_is_valid_bash_and_never_echoes_a_secret_name_with_its_value():
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)
    text = SCRIPT.read_text(encoding="utf-8")
    for secret in ("TWILIO_AUTH_TOKEN", "GEMINI_API_KEY", "TWILIO_API_KEY_SECRET"):
        assert f"echo \"${secret}" not in text and f"echo ${secret}" not in text
    # Credentials reach curl on standard input, never on its command line.
    assert "curl -fsS --config -" in text
    assert "-u \"$TWILIO" not in text
