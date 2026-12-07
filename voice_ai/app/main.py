"""Library FastAPI app for ``RelaySession`` tests.

The served Captain is ``voice_ai.orchestrator.app:create_captain_app``.
``create_app`` stays so the relay library tests can mount ``RelaySession``
without opening a second unguarded Captain. ``app`` is that served Captain,
built on first access. ``run`` starts the factory.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import parse_qsl

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import Response

from voice_ai.app.llm import GeminiLLMProvider, LLMProvider
from voice_ai.app.relay import CallTokenStore, handle_conversation_relay
from voice_ai.app.signatures import (
    install_secret_redaction,
    signature_is_valid,
    signed_url_for_request,
)
from voice_ai.app.twiml import (
    build_conversation_relay_twiml,
    conversation_relay_websocket_url,
    lang_from_request,
)

logger = logging.getLogger(__name__)
install_secret_redaction(logger)


def create_app(
    *,
    llm: LLMProvider | None = None,
    tokens: CallTokenStore | None = None,
) -> FastAPI:
    """Build the app. Tests pass a ``FakeLLMProvider`` and never open the network."""
    application = FastAPI(title="Berry-Mappemonde Voice AI", lifespan=_lifespan)
    application.state.llm = llm if llm is not None else GeminiLLMProvider()
    application.state.tokens = tokens if tokens is not None else CallTokenStore()

    @application.api_route("/twiml", methods=["GET", "POST"])
    async def twiml_endpoint(request: Request) -> Response:
        await _require_twilio_signature(request)
        token = application.state.tokens.issue()
        websocket_url = conversation_relay_websocket_url(request, token)
        voice_id = os.environ.get("ELEVENLABS_VOICE_ID", "").strip() or None
        lang = await lang_from_request(request)
        xml = build_conversation_relay_twiml(
            websocket_url=websocket_url,
            voice_id=voice_id,
            lang=lang,
        )
        return Response(content=xml, media_type="text/xml")

    @application.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await handle_conversation_relay(
            websocket,
            llm=application.state.llm,
            tokens=application.state.tokens,
        )

    return application


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    yield
    closer = getattr(application.state.llm, "aclose", None)
    if closer is not None:
        await closer()


def _form_params(body: bytes) -> dict[str, str | list[str]]:
    """Parse ``application/x-www-form-urlencoded`` without python-multipart."""
    grouped: dict[str, list[str]] = {}
    for key, value in parse_qsl(body.decode("utf-8"), keep_blank_values=True):
        grouped.setdefault(key, []).append(value)
    return {key: values[0] if len(values) == 1 else values for key, values in grouped.items()}


async def _require_twilio_signature(request: Request) -> None:
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    if not auth_token:
        logger.warning("rejected twiml webhook: TWILIO_AUTH_TOKEN is unset")
        raise HTTPException(status_code=403, detail="Forbidden")
    signature = request.headers.get("x-twilio-signature")
    try:
        params = _form_params(await request.body())
    except UnicodeError:
        logger.warning("rejected twiml webhook: unreadable form body")
        raise HTTPException(status_code=403, detail="Forbidden") from None
    url = signed_url_for_request(request)
    if not signature_is_valid(auth_token, url, params, signature):
        logger.warning("rejected twiml webhook: missing or invalid signature")
        raise HTTPException(status_code=403, detail="Forbidden")


def __getattr__(name: str) -> object:
    if name == "app":
        from voice_ai.orchestrator.app import create_captain_app

        application = create_captain_app()
        globals()["app"] = application
        return application
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def run() -> None:
    """Serve the Captain on ``0.0.0.0:$PORT``. Access logs stay off."""
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(
        "voice_ai.orchestrator.app:create_captain_app",
        factory=True,
        host="0.0.0.0",
        port=port,
        access_log=False,
    )


if __name__ == "__main__":
    run()
