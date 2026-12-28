"""Static files for the browser pages: the background art and self-hosted fonts.

``mount_ui_assets`` serves ``static/`` at ``/assets`` so ``/call`` and ``/demo``
load them from this server. Nothing here is fetched from another host.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import FastAPI
from starlette.staticfiles import StaticFiles

ASSETS_PATH = "/assets"
STATIC_DIR = Path(__file__).resolve().parent / "static"


def mount_ui_assets(application: FastAPI) -> None:
    """Serve the page art and fonts at ``/assets``. Calling it twice is a no-op."""

    # Python 3.12's own table has no .woff2 or .webp, and the slim image has no
    # /etc/mime.types to add them, so without this the fonts and the WebP art
    # would go out without their real types. Register here (not at import time)
    # so the side effect stays local to this function.
    mimetypes.add_type("font/woff2", ".woff2")
    mimetypes.add_type("image/webp", ".webp")
    if any(getattr(route, "path", None) == ASSETS_PATH for route in application.routes):
        return
    application.mount(ASSETS_PATH, StaticFiles(directory=STATIC_DIR), name="ui-assets")
