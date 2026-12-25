"""Judge-demo routes mounted on the Captain app.

``GET /demo`` is inline HTML. ``GET /demo/scenarios`` lists the five beats.
``POST /demo/run/{scenario_id}`` and ``POST /demo/turn`` drive the orchestrator.
"""

from __future__ import annotations

import html
import itertools
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from starlette.requests import Request

from voice_ai.demo_ui.scenarios import (
    SCENARIOS,
    known_scenario,
    official_framing,
    payment_guardrail,
    run_scenario,
    run_turn,
    scenario_catalog,
)
from voice_ai.orchestrator.captain import CaptainOrchestrator

_PAGE_PATH = Path(__file__).resolve().parent / "page.html"
_PAGE = _PAGE_PATH.read_text(encoding="utf-8")
_FILM_PATH = Path(__file__).resolve().parent / "packaged" / "film_chapters.en.json"
_ROUTE_WIDTH = 1000.0
_ROUTE_PAD = 16


def create_demo_router(*, orchestrator: CaptainOrchestrator) -> APIRouter:
    """Routes for one judge-demo captain. The same instance feeds ``/events``."""

    if not isinstance(orchestrator, CaptainOrchestrator):
        raise TypeError("orchestrator must be a CaptainOrchestrator")
    router = APIRouter()

    @router.get("/demo", response_class=HTMLResponse)
    def demo_page() -> HTMLResponse:
        """Self-contained judge page. No remote script, font, or tile."""

        return HTMLResponse(render_demo_page())

    @router.get("/demo/scenarios")
    def demo_scenarios() -> dict[str, object]:
        """The five scripted hackathon beats and the official framing."""

        return scenario_catalog()

    @router.post("/demo/run/{scenario_id}")
    async def demo_run(scenario_id: str) -> dict[str, object]:
        """Run one beat against the captain and publish its map events."""

        if not known_scenario(scenario_id):
            raise HTTPException(status_code=404, detail="Unknown scenario")
        try:
            return await run_scenario(orchestrator, scenario_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Scenario could not run") from None

    @router.post("/demo/turn")
    async def demo_turn(request: Request) -> dict[str, object]:
        """Answer one typed or simulated-mic line. Payment is refused first."""

        try:
            payload = await request.json()
        except ValueError:
            raise HTTPException(status_code=400, detail="Text is required") from None
        text = payload.get("text") if isinstance(payload, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(status_code=400, detail="Text is required")
        try:
            return await run_turn(orchestrator, text)
        except ValueError:
            raise HTTPException(status_code=400, detail="Text is required") from None

    return router


def render_demo_page() -> str:
    """Fill the local page template with official figures, the steps, and the route."""

    framing = official_framing()
    payment = payment_guardrail()
    stops = route_stops()
    replacements = {
        "__DEPARTURE_DATE__": str(framing["departure_date"]),
        "__ROUTE_DISPLAY__": str(framing["route_nm_display"]),
        "__CREW_COUNT__": str(framing["crew_count"]),
        "__PAYMENT_FOOTER__": html.escape(str(payment["footer"])),
        "__STEPS__": _steps(),
        "__FIRST_STOP__": html.escape(str(stops[0]["name"])),
        "__ROUTE_SVG__": _route_svg(stops),
        "__ROUTE_DATA__": _route_data(stops),
        "__ROUTE_GAPS__": html.escape(_route_gaps()),
    }
    page = _PAGE
    for token, value in replacements.items():
        page = page.replace(token, value)
    return page


def _film_chapters() -> list[dict[str, Any]]:
    """The packaged film chapters, in the order they are told."""

    return json.loads(_FILM_PATH.read_text(encoding="utf-8"))["payload"]["chapters"]


def _has_arrival(chapter: dict[str, Any]) -> bool:
    """True when a chapter carries the position where it ends."""

    return chapter.get("toLatitude") is not None and chapter.get("toLongitude") is not None


def route_stops() -> list[dict[str, Any]]:
    """The film's stops in order, from the packaged chapters, as points to draw.

    Each chapter starts at its departure position. A chapter that starts where
    the previous one did (a return to the same port) adds no stop. No chapter
    follows the last one, so its own arrival position ends the route. Longitudes
    are unwrapped so the voyage runs west around the world in one line. Points
    are in a 1000-unit-wide box, north up.
    """

    chapters = _film_chapters()
    points = [
        (chapter["fromName"], chapter["latitude"], chapter["longitude"], [str(chapter["id"])])
        for chapter in chapters
    ]
    last = chapters[-1]
    if _has_arrival(last):
        points.append((last["toName"], last["toLatitude"], last["toLongitude"], []))
    stops: list[dict[str, Any]] = []
    for name, north_south, east_west, ids in points:
        latitude, longitude = float(north_south), float(east_west)
        if stops and (stops[-1]["latitude"], stops[-1]["raw_longitude"]) == (latitude, longitude):
            stops[-1]["chapters"].extend(ids)
            continue
        if stops:
            previous = stops[-1]["longitude"]
            longitude = min(
                (longitude + turn for turn in (-360.0, 0.0, 360.0)),
                key=lambda value: abs(value - previous),
            )
        stops.append(
            {
                "name": str(name),
                "latitude": latitude,
                "raw_longitude": float(east_west),
                "longitude": longitude,
                "chapters": ids,
            }
        )
    west = min(stop["longitude"] for stop in stops)
    east = max(stop["longitude"] for stop in stops)
    north = max(stop["latitude"] for stop in stops)
    scale = _ROUTE_WIDTH / (east - west)
    for stop in stops:
        stop["x"] = round((stop["longitude"] - west) * scale, 1)
        stop["y"] = round((north - stop["latitude"]) * scale, 1)
    return stops


def _route_svg(stops: list[dict[str, Any]]) -> str:
    """The route as one faint plan line, one path per leg, and a dot per stop."""

    pad = _ROUTE_PAD
    height = max(stop["y"] for stop in stops)
    names = ", ".join(stop["name"] for stop in stops)
    points = " ".join(f"{stop['x']},{stop['y']}" for stop in stops)
    parts = [
        (
            f'<svg class="route" viewBox="{-pad} {-pad} {_ROUTE_WIDTH + 2 * pad}'
            f' {round(height + 2 * pad, 1)}" role="img" aria-labelledby="route-title"'
            ' preserveAspectRatio="xMinYMid meet" focusable="false">'
        ),
        f'<title id="route-title">Official route: {html.escape(names)}</title>',
        f'<polyline class="plan" points="{points}"/>',
    ]
    for index, (start, end) in enumerate(itertools.pairwise(stops)):
        parts.append(
            f'<path class="leg" data-leg="{index}" pathLength="1"'
            f' d="M{start["x"]} {start["y"]}L{end["x"]} {end["y"]}"/>'
        )
    for index, stop in enumerate(stops):
        parts.append(
            f'<circle class="stop" data-stop="{index}" cx="{stop["x"]}" cy="{stop["y"]}" r="5"/>'
        )
    first = stops[0]
    parts.append(f'<circle class="marker" id="marker" cx="{first["x"]}" cy="{first["y"]}" r="11"/>')
    parts.append("</svg>")
    return "".join(parts)


def _route_gaps() -> str:
    """Name the legs left out of the drawing because their end has no coordinates.

    A chapter ends where the next one starts. A place that no chapter starts
    from cannot be drawn, and the last chapter needs its own arrival position.
    """

    chapters = _film_chapters()
    starts = {str(chapter["fromName"]) for chapter in chapters}
    missing: list[str] = []
    for chapter in chapters:
        name = str(chapter.get("toName") or "")
        short = name.split(" (")[0]
        drawn = _has_arrival(chapter) if chapter is chapters[-1] else name in starts
        if name and not drawn and short not in missing:
            missing.append(short)
    if not missing:
        return ""
    places = " and ".join(missing) if len(missing) < 3 else ", ".join(missing)
    leg = "leg" if len(missing) == 1 else "legs"
    them = "it" if len(missing) == 1 else "them"
    verb = "isn't" if len(missing) == 1 else "aren't"
    return f"The {leg} to {places} {verb} drawn: the film data has no coordinates for {them}."


def _route_data(stops: list[dict[str, Any]]) -> str:
    """Stop names and which stop each film chapter starts from, for the script."""

    chapters = {chapter: index for index, stop in enumerate(stops) for chapter in stop["chapters"]}
    data = {"stops": [stop["name"] for stop in stops], "chapters": chapters}
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def _steps() -> str:
    parts: list[str] = []
    for scenario in SCENARIOS:
        parts.append(
            '<li data-scenario="' + scenario.id + '">' + html.escape(scenario.title) + "</li>"
        )
    return "".join(parts)
