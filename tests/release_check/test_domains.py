"""Forbidden-domain gate: clean denylist constants, and injected violations."""

from __future__ import annotations

from pathlib import Path

from tests.release_check.support import REPO_ROOT, write_tree
from voice_ai.release_check.domains import check_domains
from voice_ai.release_check.scan import is_denylist_name


def test_denylist_constant_passes(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/guard.py": (
                "SUBMITTED_DOMAINS = (\n"
                '    "naviguide.fr",\n'
                '    "escales.naviguide.fr",\n'
                '    "blueintelligence.online",\n'
                ")\n"
            )
        },
    )
    result = check_domains(tmp_path)
    assert result.passed is True
    assert result.findings == ()


def test_denied_name_is_a_denylist(tmp_path: Path) -> None:
    assert is_denylist_name("DENIED_HOSTS") is True
    assert is_denylist_name("denied_domains") is True
    assert is_denylist_name("FORBIDDEN_HOSTS") is True
    assert is_denylist_name("BLOCKED_HOSTS") is True
    assert is_denylist_name("ALLOWED_HOSTS") is False
    write_tree(
        tmp_path,
        {
            "voice_ai/guard.py": (
                "DENIED_HOSTS = (\n"
                '    "naviguide.fr",\n'
                '    "escales.naviguide.fr",\n'
                '    "blueintelligence.online",\n'
                ")\n"
            )
        },
    )
    result = check_domains(tmp_path)
    assert result.passed is True, result.findings
    assert result.findings == ()


def test_unconfigured_name_is_a_reference(tmp_path: Path) -> None:
    write_tree(tmp_path, {"voice_ai/app.py": 'BASE_URL = "https://naviguide.fr/voyage"\n'})
    result = check_domains(tmp_path)
    assert result.passed is False
    assert result.findings[0].code == "reference"
    assert "naviguide.fr" in result.findings[0].message


def test_configured_name_is_allowed(tmp_path: Path) -> None:
    source = 'SAFE_HOSTS = ("https://blueintelligence.online/api",)\n'
    write_tree(tmp_path, {"voice_ai/app.py": source})
    blocked = check_domains(tmp_path)
    allowed = check_domains(tmp_path, denylist_names=frozenset({"SAFE_HOSTS"}))
    assert blocked.passed is False
    assert allowed.passed is True


def test_runtime_call_fails(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/client.py": (
                "import httpx\n\n"
                "def load() -> str:\n"
                '    return httpx.get("https://escales.naviguide.fr/voyage").text\n'
            )
        },
    )
    result = check_domains(tmp_path)
    assert result.passed is False
    assert len(result.findings) == 1
    assert result.findings[0].code == "runtime_call"
    assert "escales.naviguide.fr" in result.findings[0].message
    assert "httpx.get" in result.findings[0].message


def test_network_call_through_denylist_constant_fails(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/client.py": (
                'SUBMITTED_URLS = ("https://naviguide.fr/film",)\n\n'
                "import httpx\n\n"
                "def load() -> str:\n"
                "    return httpx.get(SUBMITTED_URLS[0]).text\n"
            )
        },
    )
    result = check_domains(tmp_path)
    assert result.passed is False
    assert any(
        item.code == "runtime_call" and "SUBMITTED_URLS" in item.message
        for item in result.findings
    )


def test_guard_call_on_denylist_constant_passes(tmp_path: Path) -> None:
    write_tree(
        tmp_path,
        {
            "voice_ai/guard.py": (
                'SUBMITTED_URLS = ("https://naviguide.fr/film",)\n\n'
                "def check() -> None:\n"
                '    assert_public_upstream("GET", SUBMITTED_URLS[0])\n'
            )
        },
    )
    assert check_domains(tmp_path).passed is True


def test_split_literal_fails(tmp_path: Path) -> None:
    write_tree(tmp_path, {"voice_ai/app.py": 'URL = "navi" + "guide.fr"\n'})
    result = check_domains(tmp_path)
    assert result.passed is False
    assert result.findings[0].code == "reference"


def test_comment_fails(tmp_path: Path) -> None:
    write_tree(tmp_path, {"voice_ai/app.py": "# fetch https://blueintelligence.online/api\n"})
    result = check_domains(tmp_path)
    assert result.passed is False
    assert result.findings[0].code == "reference"


def test_subdomain_fails_and_lookalike_passes(tmp_path: Path) -> None:
    write_tree(tmp_path, {"voice_ai/bad.py": 'URL = "https://www.naviguide.fr/x"\n'})
    assert check_domains(tmp_path).passed is False
    write_tree(
        tmp_path,
        {"voice_ai/bad.py": 'URL = "https://naviguide.fr.evil.com/x"\nOTHER = "https://notnaviguide.fr/x"\n'},
    )
    assert check_domains(tmp_path).passed is True


def test_json_reference_fails_and_denylist_key_passes(tmp_path: Path) -> None:
    write_tree(tmp_path, {"voice_ai/film.json": '{"source": "https://naviguide.fr/film"}\n'})
    assert check_domains(tmp_path).passed is False
    write_tree(
        tmp_path,
        {"voice_ai/film.json": '{"forbidden_hosts": ["naviguide.fr", "escales.naviguide.fr"]}\n'},
    )
    assert check_domains(tmp_path).passed is True


def test_syntax_error_fails(tmp_path: Path) -> None:
    write_tree(tmp_path, {"voice_ai/broken.py": "def (\n"})
    result = check_domains(tmp_path)
    assert result.passed is False
    assert result.findings[0].code == "syntax_error"


def test_missing_tree_fails(tmp_path: Path) -> None:
    result = check_domains(tmp_path)
    assert result.passed is False
    assert result.findings[0].code == "missing_tree"


def test_live_repo_passes() -> None:
    result = check_domains(REPO_ROOT)
    assert result.passed is True, result.findings
    assert result.findings == ()
