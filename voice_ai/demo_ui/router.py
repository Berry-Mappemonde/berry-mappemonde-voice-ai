"""Judge-demo routes mounted on the Captain app.

``GET /demo`` is inline HTML. ``GET /demo/scenarios`` lists the five beats.
``POST /demo/run/{scenario_id}`` and ``POST /demo/turn`` drive the orchestrator.
"""

from __future__ import annotations

import html
from pathlib import Path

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
    """Fill the local page template with official figures and beat buttons."""

    framing = official_framing()
    payment = payment_guardrail()
    replacements = {
        "__DEPARTURE_DATE__": str(framing["departure_date"]),
        "__ROUTE_DISPLAY__": str(framing["route_nm_display"]),
        "__CREW_COUNT__": str(framing["crew_count"]),
        "__SIMULATED_APPROACH_NM__": str(framing["simulated_approach_nm"]),
        "__PAYMENT_FOOTER__": html.escape(str(payment["footer"])),
        "__BEATS__": _beat_buttons(),
    }
    page = _PAGE
    for token, value in replacements.items():
        page = page.replace(token, value)
    return page


def _beat_buttons() -> str:
    parts: list[str] = []
    for scenario in SCENARIOS:
        parts.append(
            '<button type="button" class="beat" data-scenario="'
            + scenario.id
            + '"><span class="beat-index">Beat '
            + str(scenario.beat)
            + '</span><span class="beat-title">'
            + html.escape(scenario.title)
            + '</span><span class="beat-clock">'
            + html.escape(scenario.clock)
            + "</span></button>"
        )
    return "".join(parts)
