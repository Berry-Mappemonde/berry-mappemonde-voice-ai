"""FastAPI routes for the local live-map page.

``GET /`` and ``GET /ui`` return the same self-contained HTML document.
``GET /api/expedition`` returns the vendored route and the local film.
Neither route opens a socket.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse

from voice_ai.web.catalog import build_expedition_payload

_PAGE_PATH = Path(__file__).resolve().parent / "page.html"
_PAGE = _PAGE_PATH.read_text(encoding="utf-8")
_router = APIRouter()


def mount_live_map(application: FastAPI) -> None:
    """Attach the map page and the read-only expedition document."""

    if not isinstance(application, FastAPI):
        raise TypeError("application must be a FastAPI instance")
    application.include_router(_router)


@_router.get("/", include_in_schema=False)
def live_map_root() -> HTMLResponse:
    """Serve the live map at the site root."""

    return HTMLResponse(_PAGE)


@_router.get("/ui")
def live_map_page() -> HTMLResponse:
    """Serve the live map."""

    return HTMLResponse(_PAGE)


@_router.get("/api/expedition")
def expedition(request: Request) -> dict[str, object]:
    """Return vendored stopovers, harbors, and framed film chapters."""

    captain = getattr(request.app.state, "orchestrator", None)
    directory = getattr(captain, "snapshot_dir", None)
    return build_expedition_payload(directory)
