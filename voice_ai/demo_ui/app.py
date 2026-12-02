"""Standalone judge-demo app.

Run with ``uvicorn voice_ai.demo_ui.app:create_demo_app --factory
--host 0.0.0.0 --port ${PORT:-8000}``. The default captain uses the fake
language model and the snapshots packaged next to this module.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI

from voice_ai.app.llm import FakeLLMProvider, LLMProvider
from voice_ai.demo_ui.router import create_demo_router
from voice_ai.orchestrator import create_captain_app
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.resilience import AntiFraudGuard

# Not a credential. It only separates demo caller hashes inside this process.
_DEMO_SALT = "judge-demo-local"


def packaged_snapshot_dir() -> Path:
    """Local film, sea, and wind snapshots shipped with the demo."""

    return Path(__file__).resolve().parent / "packaged"


def create_demo_app(
    *,
    orchestrator: CaptainOrchestrator | None = None,
    llm: LLMProvider | None = None,
    snapshot_dir: str | Path | None = None,
) -> FastAPI:
    """Wrap ``create_captain_app`` with the judge-demo router.

    When ``orchestrator`` is omitted, the app builds one captain with a fake
    language model and the local snapshot directory. No model provider is
    constructed that would open a socket.
    """

    captain = orchestrator
    if captain is None:
        provider = llm if llm is not None else FakeLLMProvider()
        directory = Path(snapshot_dir) if snapshot_dir else packaged_snapshot_dir()
        captain = CaptainOrchestrator(
            snapshot_dir=directory,
            llm=provider,
            caller_salt=_DEMO_SALT,
            anti_fraud=AntiFraudGuard(
                salt=_DEMO_SALT,
                max_requests=48,
                failure_threshold=12,
            ),
            filler_elapsed_s=0.0,
        )
    application = create_captain_app(orchestrator=captain)
    application.include_router(create_demo_router(orchestrator=captain))
    return application
