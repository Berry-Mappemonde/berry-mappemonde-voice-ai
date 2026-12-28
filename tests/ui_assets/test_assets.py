"""``/assets`` serves the page art and fonts, with the right types and nothing else."""

from __future__ import annotations

import asyncio
import mimetypes
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from voice_ai.demo_ui import create_demo_app
from voice_ai.ui_assets import STATIC_DIR, mount_ui_assets

ROOT = Path(__file__).resolve().parents[2]
PAGES = (ROOT / "voice_ai" / "webrtc" / "page.html", ROOT / "voice_ai" / "demo_ui" / "page.html")
TYPES = {
    ".avif": "image/avif",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}


@pytest.fixture
def bare_types(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only Python's own MIME table, as in the slim image, which has no /etc/mime.types.

    A Mac reads Apache's mime.types and knows .woff2 without our help, so the
    type test runs against the bare table to mean the same on every host.
    """

    monkeypatch.setattr(mimetypes, "_db", mimetypes.MimeTypes(filenames=()))


def _bare_app() -> FastAPI:
    application = FastAPI()
    mount_ui_assets(application)
    return application


def _referenced() -> list[str]:
    paths = set()
    for page in PAGES:
        paths |= set(re.findall(r"/assets/[\w./-]+", page.read_text(encoding="utf-8")))
    return sorted(paths)


def _shipped() -> list[str]:
    return sorted(
        "/assets/" + path.relative_to(STATIC_DIR).as_posix()
        for path in STATIC_DIR.rglob("*")
        if path.is_file()
    )


def _raw_status(application: FastAPI, path: str) -> int:
    """Send ``path`` as is. An HTTP client would tidy away the ``..`` first."""

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 1),
        "server": ("testserver", 80),
    }
    sent: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    asyncio.run(application(scope, receive, send))
    return next(message["status"] for message in sent if message["type"] == "http.response.start")


def test_pages_reference_assets_and_every_one_is_shipped() -> None:
    referenced = _referenced()
    assert len(referenced) >= 8, referenced
    missing = [path for path in referenced if path not in _shipped()]
    assert not missing, f"pages reference files that /assets does not have: {missing}"


def test_every_shipped_file_is_served_with_its_type(bare_types: None) -> None:
    shipped = _shipped()
    assert {Path(path).suffix for path in shipped} == set(TYPES)
    with TestClient(_bare_app()) as client:
        for path in shipped:
            response = client.get(path)
            assert response.status_code == 200, path
            assert response.headers["content-type"] == TYPES[Path(path).suffix], path
            assert response.content == (STATIC_DIR / path.removeprefix("/assets/")).read_bytes()


def test_mounting_registers_the_types_the_bare_table_lacks(bare_types: None) -> None:
    """Python 3.12 alone knows neither (later versions may); the mount adds them."""

    _bare_app()
    assert mimetypes.guess_type("font.woff2")[0] == "font/woff2"
    assert mimetypes.guess_type("art.webp")[0] == "image/webp"


def test_the_captain_app_mounts_assets_once(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SNAPSHOT_DIR", "GEMINI_API_KEY", "TWILIO_AUTH_TOKEN", "VOICE_AI_CALLER_SALT"):
        monkeypatch.delenv(name, raising=False)
    application = create_demo_app()
    mount_ui_assets(application)
    mounts = [route for route in application.routes if getattr(route, "path", None) == "/assets"]
    assert len(mounts) == 1
    with TestClient(application) as client:
        for path in _referenced():
            assert client.get(path).status_code == 200, path


@pytest.mark.parametrize(
    "path", ["/assets", "/assets/", "/assets/art", "/assets/art/", "/assets/fonts/"]
)
def test_directories_are_not_listed(path: str) -> None:
    with TestClient(_bare_app()) as client:
        assert client.get(path).status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/assets/../__init__.py",
        "/assets/art/../../__init__.py",
        "/assets/fonts/../../../demo_ui/page.html",
        "/assets/%2e%2e/__init__.py",
        "/assets/..%2f__init__.py",
        "/assets/art/..%2f..%2f__init__.py",
    ],
)
def test_paths_out_of_static_are_refused(path: str) -> None:
    # The target exists one level up from static/, so a 404 means it was refused, not missed.
    assert (STATIC_DIR.parent / "__init__.py").is_file()
    assert _raw_status(_bare_app(), path) == 404
