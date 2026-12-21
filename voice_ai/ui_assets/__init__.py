"""Static files for the browser pages: the background art and self-hosted fonts.

``mount_ui_assets`` serves ``static/`` at ``/assets`` so ``/call`` and ``/demo``
load them from this server. Nothing here is fetched from another host.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from starlette.staticfiles import StaticFiles

ASSETS_PATH = "/assets"
STATIC_DIR = Path(__file__).resolve().parent / "static"


def mount_ui_assets(application: FastAPI) -> None:
    """Serve the page art and fonts at ``/assets``. Calling it twice is a no-op."""

    if any(getattr(route, "path", None) == ASSETS_PATH for route in application.routes):
        return
    application.mount(ASSETS_PATH, StaticFiles(directory=STATIC_DIR), name="ui-assets")
