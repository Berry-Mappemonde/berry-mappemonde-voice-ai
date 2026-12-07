from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import FRESH
from voice_ai.app.llm import FakeLLMProvider
from voice_ai.orchestrator import create_captain_app


def test_empty_disk_becomes_ready_when_a_playable_snapshot_arrives(tmp_path: Path) -> None:
    application = create_captain_app(snapshot_dir=tmp_path, llm=FakeLLMProvider())
    captain = application.state.orchestrator
    with TestClient(application) as client:
        assert captain.narration is None
        response = client.get("/healthz")
        assert response.status_code == 503
        assert response.json()["status"] == "warming_up"
        assert response.json()["snapshot_dir_writable"] is True
        assert response.json()["ready_count"] == 0

        for name in ("sea_state.json", "grib_summary.json"):
            shutil.copyfile(FRESH / name, tmp_path / name)
        bad_film = tmp_path / "film_chapters.fr.json"
        bad_film.write_text(json.dumps({"stale": False, "payload": {"chapters": []}}))
        response = client.get("/healthz")
        assert response.status_code == 503
        assert response.json()["fresh_count"] == 3
        assert response.json()["ready_count"] == 0

        name = "film_chapters.en.json"
        shutil.copyfile(FRESH / name, tmp_path / name)
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert response.json()["ready_snapshots"] == [name]
        call = captain.fork_call()
        try:
            assert call.narration is not None
            assert call.narration.cursor is not None
            call.switch_language("fr")
            assert call.narration is None
        finally:
            call.close()


def test_health_is_degraded_if_the_snapshot_disk_cannot_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "film_chapters.en.json"
    shutil.copyfile(FRESH / name, tmp_path / name)
    application = create_captain_app(snapshot_dir=tmp_path, llm=FakeLLMProvider())

    def deny_write(*, dir: Path) -> None:
        assert dir == tmp_path
        raise PermissionError

    monkeypatch.setattr("voice_ai.orchestrator.health.tempfile.TemporaryFile", deny_write)
    with TestClient(application) as client:
        response = client.get("/healthz")
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["snapshot_dir_writable"] is False
    assert response.json()["ready_snapshots"] == [name]
