"""VOICE_AI_MEMORY_DIR keeps returning callers across restarts. No network."""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import CALLER_ID, CALLER_SALT, FRESH
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.orchestrator import CaptainOrchestrator
from voice_ai.orchestrator.app import create_captain_app
from voice_ai.resilience import JsonMemoryStore, hash_caller_id

CAPTAIN_LOGGER = "voice_ai.orchestrator.captain"


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SNAPSHOT_DIR", str(FRESH))
    monkeypatch.setenv("VOICE_AI_CALLER_SALT", CALLER_SALT)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("VOICE_AI_MEMORY_DIR", raising=False)
    monkeypatch.delenv("VOICE_AI_ENABLE_DEMO_UI", raising=False)


def _caller_hash() -> str:
    return hash_caller_id(CALLER_ID, salt=CALLER_SALT)


def _memory_errors(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name == CAPTAIN_LOGGER and record.levelno >= logging.ERROR
    ]


def test_memory_survives_building_a_new_app_with_the_same_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    directory = tmp_path / "data" / "memory"
    monkeypatch.setenv("VOICE_AI_MEMORY_DIR", str(directory))

    first = create_captain_app(llm=FakeLLMProvider())
    with TestClient(first):
        store = first.state.orchestrator.memory
        assert isinstance(store, JsonMemoryStore)
        assert store.path == directory / "callers.json"
        store.save(_caller_hash(), language="fr-FR", film=("ch-1", 3), summary="Asked about wind.")
    assert (directory / "callers.json").is_file()

    second = create_captain_app(llm=FakeLLMProvider())
    with TestClient(second):
        record = second.state.orchestrator.memory.load(_caller_hash())
    assert record is not None
    assert record.language == "fr-FR"
    assert record.film == ("ch-1", 3)
    assert record.summary == "Asked about wind."
    assert (directory / "callers.json").is_file()


def test_memory_dir_is_created_when_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    directory = tmp_path / "not" / "yet" / "there"
    monkeypatch.setenv("VOICE_AI_MEMORY_DIR", str(directory))
    captain = CaptainOrchestrator(llm=FakeLLMProvider())
    try:
        assert directory.is_dir()
        assert captain.memory.path == directory / "callers.json"
        assert list(directory.iterdir()) == []
    finally:
        captain.close()
    assert directory.is_dir()


def test_unset_memory_dir_keeps_the_temporary_store(tmp_path: Path) -> None:
    captain = CaptainOrchestrator(llm=FakeLLMProvider())
    path = captain.memory.path
    try:
        assert path.name == "callers.json"
        assert path.parent.name.startswith("captain-memory-")
    finally:
        captain.close()
    assert not path.parent.exists()


def _assert_falls_back(
    configured: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=CAPTAIN_LOGGER)
    captain = CaptainOrchestrator(llm=FakeLLMProvider())
    path = captain.memory.path
    try:
        assert configured not in path.parents
        assert path.parent.name.startswith("captain-memory-")
        captain.memory.save(_caller_hash(), language="en-US", film=("ch-1", 0), summary="Hi.")
        assert captain.memory.load(_caller_hash()) is not None
    finally:
        captain.close()
    errors = _memory_errors(caplog)
    assert len(errors) == 1
    assert "VOICE_AI_MEMORY_DIR" in errors[0].getMessage()
    assert not path.parent.exists()


def test_memory_dir_under_a_file_falls_back_with_one_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    configured = blocker / "memory"
    monkeypatch.setenv("VOICE_AI_MEMORY_DIR", str(configured))
    _assert_falls_back(configured, caplog)


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="root ignores directory permissions",
)
def test_read_only_memory_dir_falls_back_with_one_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    configured = tmp_path / "memory"
    configured.mkdir()
    configured.chmod(stat.S_IRUSR | stat.S_IXUSR)
    monkeypatch.setenv("VOICE_AI_MEMORY_DIR", str(configured))
    try:
        _assert_falls_back(configured, caplog)
        assert list(configured.iterdir()) == []
    finally:
        configured.chmod(stat.S_IRWXU)


def test_demo_captain_never_writes_to_the_memory_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from voice_ai.demo_ui.app import isolated_demo_captain

    directory = tmp_path / "memory"
    monkeypatch.setenv("VOICE_AI_MEMORY_DIR", str(directory))
    demo = isolated_demo_captain()
    demo_path = demo.memory.path
    try:
        assert directory not in demo_path.parents
        assert demo_path.parent.name.startswith("captain-demo-memory-")
        demo.memory.save(_caller_hash(), language="en-US", film=("ch-1", 0), summary="Demo.")
        assert demo.memory.load(_caller_hash()) is not None
        assert demo_path.is_file()
    finally:
        demo.close()
    assert not (directory / "callers.json").exists()
    del demo
    import gc

    gc.collect()
    assert not demo_path.parent.exists()


def test_mounted_demo_and_live_captain_use_separate_memory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    directory = tmp_path / "memory"
    monkeypatch.setenv("VOICE_AI_MEMORY_DIR", str(directory))
    application = create_captain_app(llm=FakeLLMProvider(), enable_demo_ui=True)
    with TestClient(application):
        live = application.state.orchestrator.memory
        demo = application.state.demo_orchestrator.memory
        assert live.path == directory / "callers.json"
        assert directory not in demo.path.parents
        demo.save(_caller_hash(), language="fr-FR", film=("ch-1", 1), summary="Demo.")
        assert live.load(_caller_hash()) is None
    assert not (directory / "callers.json").exists()
