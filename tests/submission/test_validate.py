"""VA-35 validator: the real tree passes, and injected faults fail closed."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from voice_ai.submission.content import TAGLINE
from voice_ai.submission.facts import OFFICIAL_ROUTE_NM, ROUTE_PROSE
from voice_ai.submission.policy import FORBIDDEN_HOSTS, FORBIDDEN_WORDS, forbidden_host_hits
from voice_ai.submission.render import build_manifest, render_markdown
from voice_ai.submission.validate import NETWORK_CALLS, validate

PACKAGE = Path(forbidden_host_hits.__code__.co_filename).resolve().parent


def test_checkout_passes_and_is_deterministic() -> None:
    first = validate()
    second = validate()
    assert first.passed is True
    assert first.exit_code == 0
    assert first.network_calls == NETWORK_CALLS == 0
    assert first.to_dict() == second.to_dict()
    assert [gate.gate for gate in first.gates] == [
        "structure",
        "p0-3",
        "forbidden-words",
        "transparency",
        "judging-criteria",
        "video-beats",
        "judge-calls",
        "license",
        "domains-and-secrets",
        "network",
        "pack-integrity",
        "guide",
    ]
    assert all(gate.passed and gate.findings == () for gate in first.gates)
    assert ROUTE_PROSE in render_markdown()
    assert str(OFFICIAL_ROUTE_NM) in render_markdown()
    assert len(TAGLINE) <= 120


def test_missing_official_distance_fails_p0_3() -> None:
    text = render_markdown().replace(ROUTE_PROSE, "12,345")
    report = validate(document=text)
    assert report.passed is False
    assert report.network_calls == 0
    assert report.gate("p0-3").passed is False
    assert any(item.code == "missing_fact" for item in report.gate("p0-3").findings)


def test_simulation_year_conflation_fails_p0_3() -> None:
    report = validate(document=render_markdown() + "\n\n15 May 2026\n")
    assert report.passed is False
    assert report.gate("p0-3").passed is False
    assert report.gate("forbidden-words").passed is True
    assert any(item.code == "conflation" for item in report.gate("p0-3").findings)


def test_forbidden_word_fails_and_leaves_the_fact_gate_green() -> None:
    report = validate(document=render_markdown() + "\n\ntook a payment\n")
    assert report.passed is False
    assert report.gate("forbidden-words").passed is False
    assert report.gate("p0-3").passed is True
    assert report.gate("transparency").passed is True
    assert any(item.code == "forbidden_word" for item in report.gate("forbidden-words").findings)
    assert FORBIDDEN_WORDS


def test_forbidden_host_in_the_paste_fails() -> None:
    report = validate(document=render_markdown() + "\n\n" + FORBIDDEN_HOSTS[0] + "\n")
    assert report.passed is False
    assert report.gate("domains-and-secrets").passed is False
    assert any(item.code == "forbidden_host" for item in report.gate("domains-and-secrets").findings)


def test_secret_like_token_fails_without_echoing_the_token() -> None:
    token = "sk_" + "live_notarealkey123"
    report = validate(document=render_markdown() + "\n\n" + token + "\n")
    assert report.passed is False
    findings = report.gate("domains-and-secrets").findings
    assert any(item.code == "secret" for item in findings)
    assert all(token not in item.message for item in findings)


def test_empty_transparency_cell_fails() -> None:
    report = validate(document=render_markdown().replace("| Existed |", "| |", 1))
    assert report.gate("transparency").passed is False
    assert any(
        item.code in {"empty_cell", "row_mismatch", "bad_status"}
        for item in report.gate("transparency").findings
    )


def test_dropped_transparency_row_fails() -> None:
    lines = [
        line
        for line in render_markdown().splitlines(keepends=True)
        if not line.startswith("| Local snapshot tools |")
    ]
    report = validate(document="".join(lines))
    assert report.gate("transparency").passed is False


def test_criteria_weight_must_stay_twenty_percent() -> None:
    report = validate(document=render_markdown().replace("| 20% |", "| 25% |", 1))
    assert report.gate("judging-criteria").passed is False
    assert any(item.code in {"weight", "weight_sum"} for item in report.gate("judging-criteria").findings)


def test_missing_license_fails(tmp_path: Path) -> None:
    report = validate(tmp_path, document=render_markdown())
    assert report.passed is False
    assert report.gate("license").passed is False
    assert report.gate("p0-3").passed is True
    assert report.gate("guide").passed is True


def test_network_import_fails_and_still_reports_zero_calls(tmp_path: Path) -> None:
    source = tmp_path / "client.py"
    source.write_text("import httpx\n", encoding="utf-8")
    report = validate(document=render_markdown(), extra_sources=(source,))
    assert report.passed is False
    assert report.network_calls == 0
    assert report.gate("network").passed is False
    assert any(item.code == "network_import" for item in report.gate("network").findings)


def test_hosts_are_spelled_only_inside_the_denylist_constant() -> None:
    allowed = (
        "FORBIDDEN_HOSTS = (\n"
        + "".join(f"    {host!r},\n" for host in FORBIDDEN_HOSTS)
        + ")\n"
    )
    assert forbidden_host_hits(allowed, python=True) == []
    commented = allowed + "# " + FORBIDDEN_HOSTS[0] + "\n"
    assert forbidden_host_hits(commented, python=True)

    for path in PACKAGE.rglob("*"):
        if "__pycache__" in path.parts or not path.is_file():
            continue
        if path.suffix not in {".py", ".md"}:
            continue
        text = path.read_text(encoding="utf-8")
        hits = forbidden_host_hits(text, python=path.suffix == ".py")
        assert hits == [], (path.name, hits)


def test_validate_and_manifest_do_not_open_a_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("network call")

    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    report = validate()
    assert report.passed is True
    assert report.network_calls == 0
    assert build_manifest()["network_calls"] == 0
