"""P0-3 fact gate: the official 2027 figures pass, a 2026 conflation fails."""

from __future__ import annotations

from pathlib import Path

from tests.release_check.support import REPO_ROOT, codes, expedition_files, write_tree
from voice_ai.release_check.expedition import check_expedition


def test_canonical_facts_pass(tmp_path: Path) -> None:
    write_tree(tmp_path, expedition_files())
    result = check_expedition(tmp_path)
    assert result.passed is True, result.findings


def test_wrong_crew_fails(tmp_path: Path) -> None:
    files = expedition_files()
    files["voice_ai/tools/catalog.py"] = files["voice_ai/tools/catalog.py"].replace(
        "CREW_COUNT = 6",
        "CREW_COUNT = 5",
    )
    write_tree(tmp_path, files)
    result = check_expedition(tmp_path)
    assert result.passed is False
    assert "constant_mismatch" in codes(result)


def test_departure_in_2026_fails(tmp_path: Path) -> None:
    files = expedition_files()
    document = files["voice_ai/tools/data/expedition.json"]
    files["voice_ai/tools/data/expedition.json"] = document.replace(
        "2027-05-15",
        "2026-05-15",
    )
    write_tree(tmp_path, files)
    result = check_expedition(tmp_path)
    assert result.passed is False
    assert "constant_mismatch" in codes(result)
    assert "simulation_not_separated" in codes(result)


def test_simulated_distance_equals_route_fails(tmp_path: Path) -> None:
    files = expedition_files()
    files["voice_ai/tools/catalog.py"] = files["voice_ai/tools/catalog.py"].replace(
        "SIMULATED_APPROACH_NM = 39384",
        "SIMULATED_APPROACH_NM = 38747",
    )
    document = files["voice_ai/tools/data/expedition.json"]
    files["voice_ai/tools/data/expedition.json"] = document.replace(
        '"simulated_approach_nm": 39384',
        '"simulated_approach_nm": 38747',
    )
    write_tree(tmp_path, files)
    result = check_expedition(tmp_path)
    assert result.passed is False
    assert "simulation_not_separated" in codes(result)


def test_prompt_drops_official_date_fails(tmp_path: Path) -> None:
    files = expedition_files()
    files["voice_ai/persona/prompts.py"] = files["voice_ai/persona/prompts.py"].replace(
        "15 May 2027",
        "15 May 2030",
    )
    write_tree(tmp_path, files)
    result = check_expedition(tmp_path)
    assert result.passed is False
    assert "prose_mismatch" in codes(result)


def test_conflated_iso_date_fails(tmp_path: Path) -> None:
    files = expedition_files()
    files["voice_ai/persona/framing.py"] += 'NOTE = "2026-05-15"\n'
    write_tree(tmp_path, files)
    result = check_expedition(tmp_path)
    assert result.passed is False
    assert "simulation_not_separated" in codes(result)


def test_missing_file_fails(tmp_path: Path) -> None:
    files = expedition_files()
    del files["voice_ai/tools/catalog.py"]
    write_tree(tmp_path, files)
    result = check_expedition(tmp_path)
    assert result.passed is False
    assert "missing_file" in codes(result)


def test_live_repo_passes() -> None:
    result = check_expedition(REPO_ROOT)
    assert result.passed is True, result.findings
