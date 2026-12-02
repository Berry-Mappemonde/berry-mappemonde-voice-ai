"""Optional extension mounting on a FastAPI app."""

from __future__ import annotations

import importlib
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import voice_ai
from voice_ai.integrator.extensions import (
    KNOWN_EXTENSIONS,
    ExtensionFailure,
    MountedExtension,
    SkippedExtension,
    mount_available_extensions,
)


@pytest.fixture
def extra_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    extra = tmp_path / "extra"
    extra.mkdir()
    monkeypatch.setattr(voice_ai, "__path__", [*list(voice_ai.__path__), str(extra)])
    importlib.invalidate_caches()
    yield extra
    for name in list(sys.modules):
        if name in KNOWN_EXTENSIONS or any(
            name.startswith(item + ".") for item in KNOWN_EXTENSIONS
        ):
            sys.modules.pop(name, None)
    importlib.invalidate_caches()


def _write(extra: Path, name: str, source: str) -> None:
    directory = extra.joinpath(*name.removeprefix("voice_ai.").split("."))
    directory.mkdir(parents=True)
    (directory / "__init__.py").write_text(source, encoding="utf-8")


def _mounted_paths(app: FastAPI) -> list[str]:
    """Paths registered on the app, including routers included by FastAPI."""
    paths: list[str] = []
    for route in app.routes:
        path = getattr(route, "path", None)
        if isinstance(path, str) and path:
            paths.append(path)
        original = getattr(route, "original_router", None)
        if original is None:
            continue
        context = getattr(route, "include_context", None)
        prefix = getattr(context, "prefix", "") if context is not None else ""
        if not isinstance(prefix, str):
            prefix = ""
        for child in getattr(original, "routes", ()):
            child_path = getattr(child, "path", None)
            if isinstance(child_path, str):
                paths.append(f"{prefix}{child_path}")
    return paths


def test_known_extensions_are_skipped_when_absent() -> None:
    app = FastAPI()

    @app.get("/healthz")
    def healthz() -> dict[str, bool]:
        return {"ok": True}

    report = mount_available_extensions(app)
    assert report.mounted == ()
    assert report.errors == ()
    assert report.skipped == tuple(SkippedExtension(name, "missing") for name in KNOWN_EXTENSIONS)
    with TestClient(app) as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_present_router_mounts_and_missing_sibling_is_skipped(extra_path: Path) -> None:
    _write(
        extra_path,
        "voice_ai.web",
        """
from fastapi import APIRouter

router = APIRouter()

@router.get("/ext-web")
def ping() -> dict[str, bool]:
    return {"ok": True}
""".lstrip(),
    )
    app = FastAPI()
    report = mount_available_extensions(
        app,
        modules=["voice_ai.web", "voice_ai.not_merged"],
    )
    assert report.errors == ()
    assert report.mounted == (MountedExtension("voice_ai.web", "router"),)
    assert report.skipped == (SkippedExtension("voice_ai.not_merged", "missing"),)
    assert "/ext-web" in _mounted_paths(app)
    with TestClient(app) as client:
        response = client.get("/ext-web")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_import_error_does_not_block_the_next_extension(extra_path: Path) -> None:
    _write(extra_path, "voice_ai.observability", "raise RuntimeError('boom')\n")
    _write(
        extra_path,
        "voice_ai.compliance",
        """
from fastapi import APIRouter

router_prefix = "/compliance"
router = APIRouter()

@router.get("/ping")
def ping() -> dict[str, bool]:
    return {"ok": True}
""".lstrip(),
    )
    app = FastAPI()
    report = mount_available_extensions(
        app,
        modules=[
            "voice_ai.observability",
            "voice_ai.compliance",
            "voice_ai.outreach",
        ],
    )
    assert report.mounted == (MountedExtension("voice_ai.compliance", "router"),)
    assert report.skipped == (SkippedExtension("voice_ai.outreach", "missing"),)
    assert report.errors == (ExtensionFailure("voice_ai.observability", "RuntimeError: boom"),)
    assert "/compliance/ping" in _mounted_paths(app)
    with TestClient(app) as client:
        response = client.get("/compliance/ping")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_mount_get_router_and_routers_are_attached(extra_path: Path) -> None:
    _write(
        extra_path,
        "voice_ai.web",
        """
from fastapi import APIRouter

def mount(app) -> None:
    router = APIRouter()

    @router.get("/from-mount")
    def ping() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(router)
""".lstrip(),
    )
    _write(
        extra_path,
        "voice_ai.demo_ui",
        """
from fastapi import APIRouter

def get_router():
    router = APIRouter()

    @router.get("/from-factory")
    def ping() -> dict[str, bool]:
        return {"ok": True}

    return router
""".lstrip(),
    )
    _write(
        extra_path,
        "voice_ai.offline_pack",
        """
from fastapi import APIRouter

first = APIRouter()
second = APIRouter()

@first.get("/one")
def one() -> dict[str, int]:
    return {"n": 1}

@second.get("/two")
def two() -> dict[str, int]:
    return {"n": 2}

routers = (first, second)
""".lstrip(),
    )
    app = FastAPI()
    report = mount_available_extensions(
        app,
        modules=["voice_ai.web", "voice_ai.demo_ui", "voice_ai.offline_pack"],
    )
    assert [item.via for item in report.mounted] == ["mount", "get_router", "routers"]
    assert report.errors == ()
    assert {"/from-mount", "/from-factory", "/one", "/two"} <= set(_mounted_paths(app))
    with TestClient(app) as client:
        assert client.get("/from-mount").json() == {"ok": True}
        assert client.get("/from-factory").json() == {"ok": True}
        assert client.get("/one").json() == {"n": 1}
        assert client.get("/two").json() == {"n": 2}


def test_absent_router_export_and_bad_router_are_isolated(extra_path: Path) -> None:
    _write(extra_path, "voice_ai.web", "READY = True\n")
    _write(extra_path, "voice_ai.demo_ui", "router = object()\n")
    _write(
        extra_path,
        "voice_ai.outreach",
        """
def mount(app) -> None:
    raise RuntimeError("mount failed")
""".lstrip(),
    )
    app = FastAPI()
    report = mount_available_extensions(
        app,
        modules=["voice_ai.web", "voice_ai.demo_ui", "voice_ai.outreach"],
    )
    assert report.mounted == ()
    assert report.skipped == (SkippedExtension("voice_ai.web", "no-router"),)
    assert [item.module for item in report.errors] == [
        "voice_ai.demo_ui",
        "voice_ai.outreach",
    ]
    assert report.errors[0].error.startswith("TypeError:")
    assert report.errors[1].error == "RuntimeError: mount failed"
    assert "/ext-web" not in _mounted_paths(app)


def test_second_call_skips_an_already_mounted_extension(extra_path: Path) -> None:
    _write(
        extra_path,
        "voice_ai.web",
        """
from fastapi import APIRouter

router = APIRouter()

@router.get("/ext-web")
def ping() -> dict[str, bool]:
    return {"ok": True}
""".lstrip(),
    )
    app = FastAPI()
    first = mount_available_extensions(app, modules=["voice_ai.web"])
    second = mount_available_extensions(app, modules=["voice_ai.web"])
    assert first.mounted == (MountedExtension("voice_ai.web", "router"),)
    assert second.skipped == (SkippedExtension("voice_ai.web", "already-mounted"),)
    assert second.mounted == ()
    assert _mounted_paths(app).count("/ext-web") == 1
    with TestClient(app) as client:
        response = client.get("/ext-web")
    assert response.status_code == 200
    assert response.json() == {"ok": True}
