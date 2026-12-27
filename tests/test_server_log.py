"""The call token must not reach the log of the server that production starts."""

from __future__ import annotations

import asyncio
import logging
import logging.config

import pytest
import uvicorn
from uvicorn.config import LOGGING_CONFIG
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from voice_ai.app.relay import CallTokenStore
from voice_ai.orchestrator.app import create_captain_app


@pytest.fixture
def uvicorn_logging():
    """Give uvicorn its own logging setup, then put the loggers back."""

    names = ("uvicorn", "uvicorn.error", "uvicorn.access")
    before = [
        (log, log.level, log.handlers[:], log.propagate) for log in map(logging.getLogger, names)
    ]
    yield
    for log, level, handlers, propagate in before:
        log.setLevel(level)
        log.handlers[:] = handlers
        log.propagate = propagate


def test_the_call_token_is_hidden_in_the_server_log(
    uvicorn_logging, capfd, monkeypatch, tmp_path
) -> None:
    for name in (
        "TWILIO_VALIDATE_SIGNATURES",
        "APP_ENV",
        "KILL_SWITCH",
        "DAILY_CALL_MINUTES_CAP",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")
    monkeypatch.setenv("VOICE_AI_COST_GUARD_STATE_PATH", str(tmp_path / "cost-guard.json"))
    tokens = CallTokenStore()
    good = tokens.issue()
    bad = "NotATokenThisServerIssued"

    async def run() -> None:
        # The options of scripts/start.sh, on a free local port.
        config = uvicorn.Config(
            lambda: create_captain_app(tokens=tokens),
            factory=True,
            host="127.0.0.1",
            port=0,
            access_log=False,
            proxy_headers=False,
            log_config=LOGGING_CONFIG,
        )
        server = uvicorn.Server(config)
        serving = asyncio.create_task(server.serve())
        while not server.started:
            assert not serving.done()
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        url = f"ws://127.0.0.1:{port}/ws?token="
        async with connect(url + good, proxy=None):
            pass
        with pytest.raises(InvalidStatus):
            async with connect(url + bad, proxy=None):
                pass
        server.should_exit = True
        await serving

    asyncio.run(asyncio.wait_for(run(), timeout=20))
    out, err = capfd.readouterr()
    log = out + err
    # uvicorn does write a line for each socket: only the token is missing.
    assert '"WebSocket /ws?redacted" [accepted]' in log
    assert '"WebSocket /ws?redacted" 403' in log
    assert good not in log
    assert bad not in log


@pytest.mark.parametrize("query", ["token=S3cret", "%74oken=S3cret", "Token=S3cret", "token='S3cret"])
def test_no_spelling_of_the_query_reaches_the_server_log(query, caplog) -> None:
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    logging.getLogger("uvicorn.error").info('%s - "WebSocket %s" 403', "1.2.3.4:5", f"/ws?{query}")
    assert "S3cret" not in caplog.text


def test_the_twilio_signature_is_hidden_even_in_debug_logs(caplog) -> None:
    # The websockets library writes each header like this at the debug level.
    caplog.set_level(logging.DEBUG, logger="uvicorn.error")
    logging.getLogger("uvicorn.error").debug("< %s: %s", "X-Twilio-Signature", "S3cret=")
    assert "X-Twilio-Signature: redacted" in caplog.text
    assert "S3cret" not in caplog.text
