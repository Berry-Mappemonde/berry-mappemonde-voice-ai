"""Budgets, condensation, and the absence of any network client."""

from __future__ import annotations

import ast
from pathlib import Path

from voice_ai.narrative.budget import film_char_budget, film_estimated_seconds, resolve_duration
from voice_ai.narrative.cache import NarrativeCache
from voice_ai.narrative.condense import condense_written_plan
from voice_ai.narrative.pregenerate import _groups, pregenerate_plan

_ROOT = Path(__file__).resolve().parents[2]
_PACKAGE = _ROOT / "voice_ai" / "narrative"
_BANNED_MODULES = {"aiohttp", "ftplib", "httpx", "requests", "socket", "urllib"}
_BANNED_HOSTS = ("naviguide.fr", "escales.naviguide.fr", "blueintelligence.online")
_BANNED_MONEY = ("<Pay", "<Gather", "<Dial")


def test_duration_marks_and_character_budget() -> None:
    assert resolve_duration("2") == 120
    assert resolve_duration("3min") == 180
    assert resolve_duration("5 minutes") == 300
    assert resolve_duration(10) == 600
    assert resolve_duration(120) == 120
    assert resolve_duration(150) == 150
    assert resolve_duration("full") == 0
    assert resolve_duration(0) == 0
    assert film_char_budget(120) == 1800
    assert film_char_budget(180) == 2700
    assert film_char_budget(300) == 4500
    assert film_char_budget(600) == 9000
    assert film_char_budget("full") == 0
    assert film_estimated_seconds(1500) == 100


def test_full_story_is_kept_and_short_cuts_only_delete(tmp_path: Path) -> None:
    cache = NarrativeCache(directory=tmp_path / "full")
    full = pregenerate_plan("fr", "full", cache=cache)
    assert full["targetSeconds"] == 0
    assert len(full["chapters"]) == 18
    full_groups = set(_groups(" ".join(chapter["text"] for chapter in full["chapters"])))
    for seconds in (120, 180, 300, 600):
        short = pregenerate_plan("fr", seconds, cache=NarrativeCache(directory=tmp_path / str(seconds)))
        assert short["chars"] <= film_char_budget(seconds)
        if seconds >= 300:
            assert short["chars"] == full["chars"]
            assert len(short["chapters"]) == 18
        assert short["chapters"][-1]["id"] == "leg-17"
        assert "bateau est à La Rochelle" in short["chapters"][-1]["text"]
        short_groups = set(_groups(" ".join(chapter["text"] for chapter in short["chapters"])))
        assert short_groups <= full_groups


def test_french_fifteen_second_cut_fits_the_budget(tmp_path: Path) -> None:
    full = pregenerate_plan("fr", "full", cache=NarrativeCache(directory=tmp_path / "full"))
    full_groups = set(_groups(" ".join(chapter["text"] for chapter in full["chapters"])))
    for lang, ending in (
        ("fr", "bateau est à La Rochelle"),
        ("en", "boat is in La Rochelle"),
    ):
        plan = pregenerate_plan(lang, 15, cache=NarrativeCache(directory=tmp_path / lang))
        assert plan["targetSeconds"] == 15
        assert plan["chars"] <= film_char_budget(15)
        assert plan["estimatedSeconds"] <= 15
        assert plan["estimatedSeconds"] == film_estimated_seconds(plan["chars"])
        assert plan["chapters"]
        assert plan["chapters"][-1]["id"] == "leg-17"
        assert ending in plan["chapters"][-1]["text"]
        if lang == "fr":
            spoken = " ".join(chapter["text"] for chapter in plan["chapters"])
            assert set(_groups(spoken)) <= full_groups


def test_english_and_french_are_both_deterministic(tmp_path: Path) -> None:
    for lang, framing in (("fr", "simulation virtuelle de 2026"), ("en", "2026 virtual simulation")):
        first = pregenerate_plan(lang, "2min", cache=NarrativeCache(directory=tmp_path / f"a-{lang}"))
        second = pregenerate_plan(lang, "2min", cache=NarrativeCache(directory=tmp_path / f"b-{lang}"))
        assert first == second
        blob = " ".join(chapter["text"] for chapter in first["chapters"])
        assert framing in blob
        assert "39384" not in blob
        assert "38747" not in blob


def test_condense_does_not_rewrite_digits() -> None:
    plan = {
        "chapters": [
            {"id": "leg-0", "text": "Départ 1 819 milles. Détail qui peut partir. Arrivée."},
            {"id": "leg-1", "text": "Autre départ 5 153 milles. Encore un détail. Arrivée suivante."},
        ]
    }
    condensed = condense_written_plan(plan, 120, lang="fr")
    before = set(_groups(" ".join(chapter["text"] for chapter in plan["chapters"])))
    after = set(_groups(" ".join(chapter["text"] for chapter in condensed["chapters"])))
    assert after <= before
    assert condensed["chars"] <= film_char_budget(120)
    assert "1819" in after


def test_package_has_no_network_client_money_path_or_forbidden_host() -> None:
    for path in _PACKAGE.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        folded = text.casefold()
        for host in _BANNED_HOSTS:
            assert host not in folded
        for marker in _BANNED_MONEY:
            assert marker not in text
        tree = ast.parse(text)
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module.split(".")[0]]
            assert _BANNED_MODULES.isdisjoint(modules)
