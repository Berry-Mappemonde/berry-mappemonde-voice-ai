"""`/var/data` cache, and a writable fallback when that directory is closed."""

from __future__ import annotations

from pathlib import Path

import pytest

from voice_ai.narrative.cache import CACHE_ENV, DEFAULT_CACHE_DIR, NarrativeCache, resolve_cache_dir
from voice_ai.narrative.pregenerate import pregenerate_plan


def test_default_directory_and_env_name() -> None:
    assert CACHE_ENV == "VOICE_AI_NARRATIVE_CACHE_DIR"
    assert DEFAULT_CACHE_DIR == Path("/var/data/narrative_cache")


def test_disk_cache_reloads_after_memory_is_cleared(tmp_path: Path) -> None:
    cache = NarrativeCache(directory=tmp_path / "disk")
    assert cache.mode == "disk"
    assert cache.put_json("plan", {"chapters": [{"id": "leg-0"}], "n": 1}) == "disk"
    cache._memory.clear()
    assert cache.get_json("plan") == {"chapters": [{"id": "leg-0"}], "n": 1}
    stored = list((tmp_path / "disk").rglob("*.json"))
    assert stored and stored[0].name != "plan.json"


def test_env_directory_is_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "from-env"
    monkeypatch.setenv(CACHE_ENV, str(target))
    directory, mode = resolve_cache_dir(None)
    assert mode == "disk"
    assert directory == target


def test_readonly_directory_falls_back(tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    blocked.chmod(0o555)
    probe = blocked / ".narrative_write_probe"
    writable = False
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        writable = True
    except OSError:
        writable = False
    if writable:
        blocked.chmod(0o755)
        blocked = tmp_path / "not-a-directory"
        blocked.write_text("closed", encoding="utf-8")
    try:
        cache = NarrativeCache(directory=blocked)
        assert cache.mode in {"fallback", "memory"}
        assert cache.directory != blocked
        assert cache.put_json("k", {"ok": True}) in {"fallback", "memory"}
        assert cache.get_json("k") == {"ok": True}
    finally:
        if blocked.is_dir():
            blocked.chmod(0o755)


def test_memory_when_disk_and_temp_both_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("closed", encoding="utf-8")

    def _no_temp(*_args: object, **_kwargs: object) -> str:
        raise OSError("temp unavailable")

    monkeypatch.setattr("voice_ai.narrative.cache.tempfile.mkdtemp", _no_temp)
    cache = NarrativeCache(directory=blocked)
    assert cache.mode == "memory"
    assert cache.directory is None
    assert cache.put_json("k", {"mem": 1}) == "memory"
    assert cache.get_json("k") == {"mem": 1}


def test_pregenerate_uses_the_cache(tmp_path: Path) -> None:
    cache = NarrativeCache(directory=tmp_path / "plans")
    first = pregenerate_plan("en", 600, cache=cache)
    cache._memory.clear()
    second = pregenerate_plan("en", 600, cache=cache)
    assert second == first
