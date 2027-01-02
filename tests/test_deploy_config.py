"""Deploy contract for the image, the Render blueprint, and the env example.

The parser covers the YAML subset this repository commits. It is not a
general YAML loader.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "Dockerfile"
RENDER_YAML = ROOT / "render.yaml"
ENV_EXAMPLE = ROOT / ".env.example"
RUNBOOK = ROOT / "docs" / "DEPLOYMENT.md"
START_SCRIPT = ROOT / "scripts" / "start.sh"
DEPLOY_FILES = (DOCKERFILE, RENDER_YAML, ENV_EXAMPLE, RUNBOOK, START_SCRIPT)

FORBIDDEN_DOMAINS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)

PLACEHOLDER = "<set-in-dashboard>"

DATA_MOUNT = "/var/data"
SNAPSHOT_DIR = f"{DATA_MOUNT}/snapshots"
COST_GUARD_STATE = f"{DATA_MOUNT}/cost_guard_state.json"
MEMORY_DIR = f"{DATA_MOUNT}/memory"

ENV_DEFAULTS = {
    "PORT": "",
    "TWILIO_ACCOUNT_SID": PLACEHOLDER,
    "TWILIO_AUTH_TOKEN": PLACEHOLDER,
    "TWILIO_PHONE_NUMBER": PLACEHOLDER,
    "TWILIO_TWIML_APP_SID": PLACEHOLDER,
    "TWILIO_API_KEY_SID": PLACEHOLDER,
    "TWILIO_API_KEY_SECRET": PLACEHOLDER,
    "CREW_DIAL_NUMBER": "",
    "BREVO_API_KEY": "",
    "CALLBACK_NOTE_TO": "",
    "CALLBACK_NOTE_FROM": "",
    "PSTN_WELCOME_MENU_NUMBER": "",
    "WEBRTC_ENABLED": "false",
    "WEBRTC_ALLOWED_ORIGINS": "",
    "WEBRTC_TRUSTED_PROXY_CIDRS": "",
    "TURNSTILE_SITE_KEY": "",
    "TURNSTILE_SECRET_KEY": "",
    "ELEVENLABS_VOICE_ID": PLACEHOLDER,
    "TTS_PROVIDER": "ElevenLabs",
    "STT_PROVIDER": "Deepgram",
    "GEMINI_API_KEY": PLACEHOLDER,
    "GEMINI_MODEL": "gemini-3.5-flash-lite",
    "HARNESS_PROVIDER": "fake",
    "LLM_CHAIN": "",
    "NVIDIA_API_KEY": PLACEHOLDER,
    "AZURE_API_KEY": PLACEHOLDER,
    "NEBIUS_API_KEY": PLACEHOLDER,
    "AZURE_BASE_URL": "",
    "LLM_FIRST_TOKEN_TIMEOUT_S": "3.0",
    "NIM_BASE_URL": "",
    "NIM_EXTRA_BODY": "",
    "PUBLIC_BASE_URL": "https://example.com",
    "TWILIO_VALIDATE_SIGNATURES": "true",
    "SNAPSHOT_DIR": SNAPSHOT_DIR,
    "BOAT_LATITUDE": PLACEHOLDER,
    "BOAT_LONGITUDE": PLACEHOLDER,
    "VOICE_AI_CALLER_SALT": PLACEHOLDER,
    "VOICE_AI_ENABLE_DEMO_UI": "false",
    "MAX_CALL_SECONDS": "900",
    "VOICE_AI_COST_CAP_USD": PLACEHOLDER,
    "VOICE_AI_COST_GUARD_STATE_PATH": COST_GUARD_STATE,
    "DAILY_CALL_MINUTES_CAP": "60",
    "MAX_CONCURRENT_CALLS": "2",
    "TWILIO_SMS_DAILY_CAP": "50",
    "KILL_SWITCH": "false",
}

RENDER_PUBLIC_BASE_URL = "https://berry-mappemonde-voice-9xwe.onrender.com"
RENDER_ELEVENLABS_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"

WEB_SYNC_FALSE = (
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_PHONE_NUMBER",
    "PSTN_WELCOME_MENU_NUMBER",
    "TWILIO_TWIML_APP_SID",
    "TWILIO_API_KEY_SID",
    "TWILIO_API_KEY_SECRET",
    "WEBRTC_ALLOWED_ORIGINS",
    "WEBRTC_TRUSTED_PROXY_CIDRS",
    "TURNSTILE_SITE_KEY",
    "TURNSTILE_SECRET_KEY",
    "ELEVENLABS_VOICE_ID_EN",
    "ELEVENLABS_VOICE_ID_FR",
    "GEMINI_API_KEY",
    "LLM_CHAIN",
    "NVIDIA_API_KEY",
    "AZURE_API_KEY",
    "NEBIUS_API_KEY",
)

WEB_GENERATE_VALUE = ("VOICE_AI_CALLER_SALT",)

WEB_LITERALS = {
    "TTS_PROVIDER": "ElevenLabs",
    "STT_PROVIDER": "Deepgram",
    "GEMINI_MODEL": "gemini-3.5-flash-lite",
    "LLM_FIRST_TOKEN_TIMEOUT_S": "3.0",
    "ELEVENLABS_VOICE_ID": RENDER_ELEVENLABS_VOICE_ID,
    "PUBLIC_BASE_URL": RENDER_PUBLIC_BASE_URL,
    "VOICE_AI_COST_CAP_USD": "20",
    "VOICE_AI_ENABLE_DEMO_UI": "false",
    "WEBRTC_ENABLED": "false",
    "TWILIO_VALIDATE_SIGNATURES": "true",
    "TWILIO_SMS_DAILY_CAP": "50",
    "MAX_CALL_SECONDS": "900",
    "SNAPSHOT_DIR": SNAPSHOT_DIR,
    "VOICE_AI_COST_GUARD_STATE_PATH": COST_GUARD_STATE,
    "BOAT_LATITUDE": "43.5528",
    "BOAT_LONGITUDE": "7.0174",
    "VOICE_AI_MEMORY_DIR": MEMORY_DIR,
    "KILL_SWITCH": "false",
}

WEB_DISK = {
    "name": "voice-data",
    "mountPath": DATA_MOUNT,
    "sizeGB": 1,
}

LITERAL_VALUES = frozenset(WEB_LITERALS.values())

_SECRET_RES = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bsk_live_[0-9A-Za-z]+\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAC[0-9a-fA-F]{32}\b"),
    re.compile(
        r"(?i)(?:api[_-]?key|auth[_-]?token|secret|password)\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{12,}"
    ),
    re.compile(r"(?i)\b(?:auth[_-]?token|api[_-]?key)\b.{0,40}\b[0-9a-f]{32}\b"),
)


class DeployConfigError(ValueError):
    """A deploy file is not in the subset this test accepts."""


def test_deploy_files_have_no_forbidden_domains_or_secret_tokens():
    for path in DEPLOY_FILES:
        text = path.read_text(encoding="utf-8")
        lowered = text.casefold()
        for domain in FORBIDDEN_DOMAINS:
            assert domain not in lowered, f"{path.name} mentions {domain}"
        for pattern in _SECRET_RES:
            match = pattern.search(text)
            assert match is None, f"{path.name} matches {pattern.pattern}: {match.group(0)!r}"


def test_env_example_documents_every_runtime_name_with_safe_placeholders():
    values = _parse_env_example(ENV_EXAMPLE.read_text(encoding="utf-8"))
    assert set(values) == set(ENV_DEFAULTS)
    assert values == ENV_DEFAULTS
    for key, value in values.items():
        assert " " not in key
        assert value == value.strip()
        assert not value.casefold().startswith(("sk-", "akia", "aiza"))


def test_dockerfile_is_python_312_and_drops_to_non_root():
    text = DOCKERFILE.read_text(encoding="utf-8")
    instructions = _dockerfile_instructions(text)
    names = [name for name, _arg in instructions]
    assert "FROM" in names
    assert "USER" not in names
    assert "CMD" in names
    from_args = [arg for name, arg in instructions if name == "FROM"]
    assert len(from_args) == 1
    assert from_args[0].startswith("python:3.12")
    assert "drops to uid 10001" in text
    assert "COPY scripts/start.sh /app/start.sh" in text
    assert "chmod 755 /app/start.sh" in text
    command = "\n".join(arg for name, arg in instructions if name in {"CMD", "ENTRYPOINT"})
    assert command == '["/app/start.sh"]'
    env_args = [arg for name, arg in instructions if name == "ENV"]
    assert all(not arg.startswith("PORT") for arg in env_args)
    assert "pip install" in text
    assert "COPY . " not in text
    assert "/var/data/snapshots" in text


def test_start_script_fixes_disk_ownership_and_starts_worker():
    assert START_SCRIPT.is_file()
    syntax = subprocess.run(
        ["sh", "-n", str(START_SCRIPT)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert syntax.returncode == 0, syntax.stderr
    text = START_SCRIPT.read_text(encoding="utf-8")
    assert text.startswith("#!/bin/sh")
    assert "set -eu" in text
    assert 'SNAPSHOT_DIR="${SNAPSHOT_DIR:-/var/data/snapshots}"' in text
    assert 'chown -R "${CAPTAIN_UID}:${CAPTAIN_GID}" /var/data' in text
    assert "setpriv" in text
    assert "--reuid=" in text
    assert "--regid=" in text
    assert "--init-groups" in text
    assert "python -m voice_ai.worker" in text
    assert "21600" in text
    assert "exec uvicorn" in text
    assert "voice_ai.orchestrator.app:create_captain_app" in text
    assert "--factory" in text
    assert "--no-proxy-headers" in text
    assert "0.0.0.0" in text
    assert "${PORT:-8000}" in text
    assert "--no-access-log" in text


def test_render_blueprint_defines_web_with_persistent_disk():
    document = load_simple_yaml(RENDER_YAML.read_text(encoding="utf-8"))
    assert document["previews"] == {"generation": "off"}
    services = document["services"]
    assert isinstance(services, list)
    assert len(services) == 1
    web = services[0]
    assert web["type"] == "web"
    assert web["name"] == "berry-mappemonde-voice"
    assert web["runtime"] == "docker"
    assert web["plan"] == "starter"
    assert web["region"] == "oregon"
    assert web["branch"] == "dev/voice-ai"
    assert web["numInstances"] == 1
    assert web["autoDeployTrigger"] == "off"
    assert web["healthCheckPath"] == "/healthz"
    assert web["dockerfilePath"] == "./Dockerfile"
    assert web["dockerContext"] == "."
    assert "dockerCommand" not in web
    blueprint = RENDER_YAML.read_text(encoding="utf-8")
    assert "dockerCommand is omitted on purpose" in blueprint
    assert "scaling" not in web
    assert web["disk"] == WEB_DISK

    web_env = _env_map(web["envVars"])
    assert set(web_env) == set(WEB_SYNC_FALSE) | set(WEB_LITERALS) | set(WEB_GENERATE_VALUE)
    for key in WEB_SYNC_FALSE:
        assert web_env[key] == {"key": key, "sync": False}
        assert "value" not in web_env[key]
    for key in WEB_GENERATE_VALUE:
        assert web_env[key] == {"key": key, "generateValue": True}
    for key, value in WEB_LITERALS.items():
        assert web_env[key] == {"key": key, "value": value}
    for entry in web_env.values():
        if entry.get("generateValue"):
            assert entry == {"key": entry["key"], "generateValue": True}
            continue
        if "value" in entry:
            assert entry["value"] in LITERAL_VALUES
            assert "sync" not in entry
        else:
            assert entry["sync"] is False

    mount = web["disk"]["mountPath"]
    assert web_env["SNAPSHOT_DIR"]["value"].startswith(mount)
    assert web_env["VOICE_AI_COST_GUARD_STATE_PATH"]["value"].startswith(mount)
    assert "maxShutdownDelaySeconds" not in web


def test_render_disked_services_have_no_max_shutdown_delay():
    """Render rejects maxShutdownDelaySeconds on services with a persistent disk."""
    document = load_simple_yaml(RENDER_YAML.read_text(encoding="utf-8"))
    services = document.get("services")
    assert isinstance(services, list)
    for service in services:
        if "disk" not in service:
            continue
        assert "maxShutdownDelaySeconds" not in service


def test_runbook_covers_console_gates_rollback_and_zero_money():
    text = RUNBOOK.read_text(encoding="utf-8")
    for heading in (
        "### Q1 — Account gate",
        "### Q2 — Webhook and Conversation Relay gate",
        "### Q3 — Week 6 and week 7 gate",
        "## 4. Rollback",
        "## 5. Zero-money path",
    ):
        assert heading in text
    assert "GET /healthz" in text
    assert "python -m voice_ai.worker" in text
    assert "VOICE_AI_CALLER_SALT" in text
    assert "dev/voice-ai" in text


def test_simple_yaml_rejects_tabs_and_duplicate_keys():
    try:
        load_simple_yaml("root:\n\tchild: 1\n")
    except DeployConfigError:
        pass
    else:
        raise AssertionError("tab indent was accepted")
    try:
        load_simple_yaml("name: one\nname: two\n")
    except DeployConfigError:
        pass
    else:
        raise AssertionError("duplicate key was accepted")


def load_simple_yaml(text: str) -> dict:
    """Load the block-style YAML subset used by ``render.yaml``."""
    lines = _yaml_lines(text)
    if not lines:
        raise DeployConfigError("empty YAML")
    value, index = _parse_node(lines, 0)
    if index != len(lines):
        raise DeployConfigError(f"trailing YAML at line {lines[index][0]}")
    if not isinstance(value, dict):
        raise DeployConfigError("YAML root must be a mapping")
    return value


def _yaml_lines(text: str) -> list[tuple[int, int, str]]:
    prepared: list[tuple[int, int, str]] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        code = _strip_yaml_comment(raw).rstrip()
        if not code.strip():
            continue
        indent = len(code) - len(code.lstrip(" "))
        if "\t" in code[:indent] or "\t" in code:
            raise DeployConfigError(f"tab on line {number}")
        prepared.append((number, indent, code.strip()))
    return prepared


def _strip_yaml_comment(raw: str) -> str:
    quote: str | None = None
    escaped = False
    for index, char in enumerate(raw):
        if quote == '"' and escaped:
            escaped = False
            continue
        if quote == '"' and char == "\\":
            escaped = True
            continue
        if char in {'"', "'"}:
            quote = None if quote == char else char if quote is None else quote
            continue
        if char == "#" and quote is None:
            return raw[:index]
    return raw


def _parse_node(lines: list[tuple[int, int, str]], index: int) -> tuple[object, int]:
    text = lines[index][2]
    indent = lines[index][1]
    if text.startswith("- "):
        return _parse_list(lines, index, indent)
    return _parse_mapping(lines, index, indent)


def _parse_mapping(
    lines: list[tuple[int, int, str]], index: int, indent: int
) -> tuple[dict, int]:
    mapping: dict = {}
    while index < len(lines) and lines[index][1] == indent:
        number, _line_indent, text = lines[index]
        if text.startswith("- "):
            break
        key, rest = _split_key(text, number)
        if key in mapping:
            raise DeployConfigError(f"duplicate key {key} on line {number}")
        index += 1
        if rest == "":
            if index < len(lines) and lines[index][1] > indent:
                mapping[key], index = _parse_node(lines, index)
            else:
                mapping[key] = None
        else:
            mapping[key] = _scalar(rest, number)
    return mapping, index


def _parse_list(
    lines: list[tuple[int, int, str]], index: int, indent: int
) -> tuple[list, int]:
    items: list = []
    while index < len(lines) and lines[index][1] == indent and lines[index][2].startswith("- "):
        number, _line_indent, text = lines[index]
        body = text[2:].strip()
        index += 1
        if not body:
            raise DeployConfigError(f"empty list item on line {number}")
        if _looks_like_key(body):
            key, rest = _split_key(body, number)
            item: dict = {}
            if rest == "":
                if index < len(lines) and lines[index][1] > indent:
                    item[key], index = _parse_node(lines, index)
                else:
                    item[key] = None
            else:
                item[key] = _scalar(rest, number)
            if index < len(lines) and lines[index][1] > indent:
                extra, index = _parse_mapping(lines, index, lines[index][1])
                overlap = set(item) & set(extra)
                if overlap:
                    raise DeployConfigError(f"duplicate key in list item: {sorted(overlap)}")
                item.update(extra)
            items.append(item)
        else:
            items.append(_scalar(body, number))
    if not items:
        raise DeployConfigError("expected a list")
    return items, index


def _looks_like_key(text: str) -> bool:
    if text.startswith(("'", '"', "-")):
        return False
    colon = text.find(":")
    if colon <= 0:
        return False
    key = text[:colon]
    return bool(key) and " " not in key


def _split_key(text: str, number: int) -> tuple[str, str]:
    if not _looks_like_key(text):
        raise DeployConfigError(f"expected a key on line {number}")
    key, rest = text.split(":", 1)
    return key.strip(), rest.strip()


def _scalar(text: str, number: int) -> object:
    if text.startswith("'"):
        if len(text) < 2 or not text.endswith("'"):
            raise DeployConfigError(f"unclosed quote on line {number}")
        return text[1:-1].replace("''", "'")
    if text.startswith('"'):
        if len(text) < 2 or not text.endswith('"'):
            raise DeployConfigError(f"unclosed quote on line {number}")
        return _unescape_double(text[1:-1], number)
    if text in {"true", "True", "TRUE"}:
        return True
    if text in {"false", "False", "FALSE"}:
        return False
    if text in {"null", "Null", "NULL", "~"}:
        return None
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if text.startswith(("{", "[")):
        raise DeployConfigError(f"flow style is not accepted on line {number}")
    return text


def _unescape_double(text: str, number: int) -> str:
    pieces: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char != "\\":
            pieces.append(char)
            index += 1
            continue
        if index + 1 >= len(text):
            raise DeployConfigError(f"dangling escape on line {number}")
        nxt = text[index + 1]
        mapped = {'"': '"', "\\": "\\", "n": "\n", "t": "\t"}.get(nxt)
        if mapped is None:
            raise DeployConfigError(f"bad escape on line {number}")
        pieces.append(mapped)
        index += 2
    return "".join(pieces)


def _env_map(entries: object) -> dict[str, dict]:
    if not isinstance(entries, list) or not entries:
        raise DeployConfigError("envVars must be a non-empty list")
    mapped: dict[str, dict] = {}
    for entry in entries:
        if not isinstance(entry, dict) or "key" not in entry:
            raise DeployConfigError("env var entry needs a key")
        key = entry["key"]
        if not isinstance(key, str) or key in mapped:
            raise DeployConfigError(f"bad env var key {key!r}")
        mapped[key] = entry
    return mapped


def _parse_env_example(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, separator, value = stripped.partition("=")
        if not separator or not key or " " in key:
            raise DeployConfigError(f"bad env line {number}")
        if key in values:
            raise DeployConfigError(f"duplicate env key {key}")
        values[key] = value
    return values


def _dockerfile_instructions(text: str) -> list[tuple[str, str]]:
    logical: list[str] = []
    buffer = ""
    for raw in text.splitlines():
        stripped = raw.strip()
        if not buffer and (not stripped or stripped.startswith("#")):
            continue
        if stripped.endswith("\\"):
            buffer += stripped[:-1].rstrip() + " "
            continue
        buffer += stripped
        logical.append(buffer.strip())
        buffer = ""
    if buffer:
        raise DeployConfigError("Dockerfile ends with a continuation")
    instructions: list[tuple[str, str]] = []
    for line in logical:
        name, separator, arg = line.partition(" ")
        if not separator or not name.isalpha():
            raise DeployConfigError(f"bad Dockerfile instruction: {line}")
        instructions.append((name.upper(), arg.strip()))
    return instructions
