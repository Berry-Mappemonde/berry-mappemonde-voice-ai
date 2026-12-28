"""Standalone judge-demo app.

Run with ``uvicorn voice_ai.demo_ui.app:create_demo_app --factory
--host 0.0.0.0 --port ${PORT:-8000}``. The default captain uses the fake
language model and the snapshots packaged next to this module.
"""

from __future__ import annotations

import shutil
import tempfile
import weakref
from dataclasses import replace
from functools import partial
from pathlib import Path

from fastapi import FastAPI

from voice_ai.app.llm import FakeLLMProvider, LLMProvider
from voice_ai.demo_ui.router import create_demo_router
from voice_ai.orchestrator import create_captain_app
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.resilience import AntiFraudGuard, JsonMemoryStore
from voice_ai.tools import ToolRegistry, captain_registry, get_boat_position_and_weather

# Not a credential. It only separates demo caller hashes inside this process.
_DEMO_SALT = "judge-demo-local"
# One hour after the packaged sea and wind were fetched.
_PACKAGED_NOW = "2026-12-02T07:00:00Z"


def packaged_snapshot_dir() -> Path:
    """Local film, sea, and wind snapshots shipped with the demo."""

    return Path(__file__).resolve().parent / "packaged"


def _packaged_registry() -> ToolRegistry:
    """The Captain's tools, reading the packaged weather as of its own date.

    The packaged files never change, so against today's clock the Captain would
    call them old. Only the demo has this: the live tools always use the time now.
    """

    tools = captain_registry()
    weather = partial(get_boat_position_and_weather, now=_PACKAGED_NOW)
    return ToolRegistry(
        replace(tools.get(name), handler=weather)
        if name == "get_boat_position_and_weather"
        else tools.get(name)
        for name in tools.names()
    )


def isolated_demo_captain(
    *,
    llm: LLMProvider | None = None,
    snapshot_dir: str | Path | None = None,
) -> CaptainOrchestrator:
    """Build a demo-only captain. Callers must not use it for a live phone route.

    The language model is the fake provider unless a test passes another one.
    The caller salt is the demo constant, not ``VOICE_AI_CALLER_SALT``.
    Caller memory lives in a private temporary folder, never in
    ``VOICE_AI_MEMORY_DIR``; the folder is removed with the captain.
    """

    provider = llm if llm is not None else FakeLLMProvider()
    directory = Path(snapshot_dir) if snapshot_dir else packaged_snapshot_dir()
    memory_dir = tempfile.mkdtemp(prefix="captain-demo-memory-")
    captain = CaptainOrchestrator(
        snapshot_dir=directory,
        registry=None if snapshot_dir else _packaged_registry(),
        llm=provider,
        caller_salt=_DEMO_SALT,
        memory=JsonMemoryStore(Path(memory_dir) / "callers.json", ttl_seconds=86_400),
        anti_fraud=AntiFraudGuard(
            salt=_DEMO_SALT,
            max_requests=48,
            failure_threshold=12,
        ),
        filler_elapsed_s=0.0,
    )
    weakref.finalize(captain, shutil.rmtree, memory_dir, True)
    return captain


def create_demo_app(
    *,
    orchestrator: CaptainOrchestrator | None = None,
    llm: LLMProvider | None = None,
    snapshot_dir: str | Path | None = None,
) -> FastAPI:
    """Wrap ``create_captain_app`` with the judge-demo router.

    When ``orchestrator`` is omitted, the app builds one captain with a fake
    language model and the local snapshot directory. No model provider is
    constructed that would open a socket. The optional mount on
    ``create_captain_app`` stays off here so this router and ``/events`` share
    the same captain.
    """

    captain = orchestrator if orchestrator is not None else isolated_demo_captain(
        llm=llm,
        snapshot_dir=snapshot_dir,
    )
    application = create_captain_app(orchestrator=captain, enable_demo_ui=False)
    application.include_router(create_demo_router(orchestrator=captain))
    return application
