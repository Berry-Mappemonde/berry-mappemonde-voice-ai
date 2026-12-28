"""P0-3 fact gate: the official 2027 figures pass, a 2026 conflation fails."""

from __future__ import annotations

from pathlib import Path

import pytest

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


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        ("is envisaged from", "is on"),
        ("est envisagé à partir du", "est fixé au"),
        (", once the boat is financed", ""),
        (", lorsque le bateau sera financé", ""),
        ("The official expedition", "We leave on 15 May 2027. The official expedition"),
        ("L'expédition officielle", "Départ le 15 mai 2027. L'expédition officielle"),
        ("The official expedition", "Departure is 2027-05-15. The official expedition"),
    ],
)
def test_prompt_requires_the_whole_condition(
    tmp_path: Path, original: str, replacement: str
) -> None:
    files = expedition_files()
    path = "voice_ai/persona/prompts.py"
    files[path] = files[path].replace(original, replacement)
    write_tree(tmp_path, files)
    result = check_expedition(tmp_path)
    assert any(f.code == "prose_mismatch" and f.path == path for f in result.findings)


def test_prompt_uses_the_checked_tree_without_running_it(tmp_path: Path) -> None:
    files = expedition_files()
    prompts = "voice_ai/persona/prompts.py"
    facts = "voice_ai/offline_pack/facts.py"
    files[prompts] = (REPO_ROOT / prompts).read_text(encoding="utf-8")
    files[facts] = (REPO_ROOT / facts).read_text(encoding="utf-8") + "\nraise RuntimeError()\n"
    write_tree(tmp_path, files)
    assert check_expedition(tmp_path).passed

    # Keep the examples in the prompts and break only the imported port sentence.
    changed = files[facts].replace(
        "Le départ de La Rochelle est envisagé à partir du", "Le départ de La Rochelle est fixé au"
    )
    (tmp_path / facts).write_text(changed, encoding="utf-8")
    assert "prose_mismatch" in codes(check_expedition(tmp_path))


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
