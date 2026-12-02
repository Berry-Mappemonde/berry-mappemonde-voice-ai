"""The simulator package does not name a network client or a forbidden host."""

from __future__ import annotations

import ast
from pathlib import Path

from voice_ai.audio_sim.cli import main
from voice_ai.audio_sim.replay import LOCAL_SALT, LOCAL_TICKET, SYNTHETIC_CALLED, SYNTHETIC_CALLER
from voice_ai.eval.netguard import install_net_guard

PACKAGE = Path(__file__).resolve().parents[2] / "voice_ai" / "audio_sim"
FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
_BANNED_ROOTS = {
    "aiohttp",
    "elevenlabs",
    "http",
    "httpx",
    "requests",
    "socket",
    "twilio",
    "urllib",
    "urllib3",
    "websockets",
}


def _sources() -> list[Path]:
    files = [path for path in PACKAGE.rglob("*.py") if "__pycache__" not in path.parts]
    assert files
    return files


def test_audio_sim_sources_do_not_name_forbidden_hosts() -> None:
    for path in _sources():
        lowered = path.read_text(encoding="utf-8").lower()
        assert "http://" not in lowered
        assert "https://" not in lowered
        for host in FORBIDDEN_HOSTS:
            assert host not in lowered, f"{host} appears in {path.name}"


def test_audio_sim_sources_do_not_import_network_clients() -> None:
    for path in _sources():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module in modules:
                root = module.split(".", 1)[0]
                assert root not in _BANNED_ROOTS, f"{path.name} imports {module}"
                assert not module.startswith("urllib.request")


def test_cli_makes_no_network_call(tmp_path: Path) -> None:
    with install_net_guard() as guard:
        code = main(["--out-dir", str(tmp_path / "demo")])
    assert code == 0
    assert guard.network_calls == 0
    assert guard.forbidden_calls == 0
    combined = "\n".join(
        path.read_text(encoding="utf-8") for path in (tmp_path / "demo").iterdir()
    )
    lowered = combined.lower()
    for host in FORBIDDEN_HOSTS:
        assert host not in lowered
    for secret in (LOCAL_TICKET, LOCAL_SALT, SYNTHETIC_CALLER, SYNTHETIC_CALLED):
        assert secret not in combined
