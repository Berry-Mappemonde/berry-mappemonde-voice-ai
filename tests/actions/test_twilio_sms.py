"""Twilio SMS posts through a fake httpx transport. No live network calls."""

from __future__ import annotations

import base64
import gc
import logging
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl

import httpx
import pytest

from voice_ai.actions.redact import PiiRedactionFilter
from voice_ai.actions.sms import (
    DEFAULT_SMS_DAILY_CAP,
    DEFAULT_SMS_PER_CALL,
    MockSmsSender,
    SmsDelivery,
    SmsDestinationRejected,
    SmsLinkSender,
    SmsRateLimitError,
    SmsUrlRejected,
    TwilioSmsSender,
    allowlisted_url,
    render_sms,
    sms_sender_from_env,
)

_ACCOUNT = "ACtestaccount"
_FROM = "+15555550199"
_TO = "+15555550100"
_API_SID = "SKtestkey"
_API_PASSWORD = "key-material-1"
_AUTH_PASSWORD = "token-material-1"
_ENV_NAMES = (
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_API_KEY_SID",
    "TWILIO_API_KEY_SECRET",
    "TWILIO_PHONE_NUMBER",
    "TWILIO_SMS_DAILY_CAP",
)
_Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(autouse=True)
def _block_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("real network call")

    monkeypatch.setattr(socket, "create_connection", fail)
    monkeypatch.setattr(socket.socket, "connect", fail)


def _clear_env(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    for name in _ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def _basic(username: str, password: str) -> str:
    token = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
    return f"Basic {token}"


def _form(request: httpx.Request) -> dict[str, str]:
    pairs = parse_qsl(request.content.decode())
    return {key: value for key, value in pairs}


def _logged(caplog: pytest.LogCaptureFixture) -> str:
    parts = [caplog.text]
    for record in caplog.records:
        parts.append(record.getMessage())
        if isinstance(record.args, tuple):
            parts.extend(str(arg) for arg in record.args)
    return "\n".join(parts)


@contextmanager
def _silence_redaction() -> Iterator[None]:
    target = logging.getLogger("voice_ai.actions.sms")
    removed = [item for item in list(target.filters) if isinstance(item, PiiRedactionFilter)]
    for item in removed:
        target.removeFilter(item)
    try:
        yield
    finally:
        for item in removed:
            if item not in target.filters:
                target.addFilter(item)


@contextmanager
def _client(handler: _Handler) -> Iterator[tuple[httpx.Client, list[httpx.Request]]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    with httpx.Client(transport=httpx.MockTransport(wrapped), timeout=1.0) as client:
        yield client, seen


def _sender(
    client: httpx.Client,
    *,
    username: str = _API_SID,
    password: str = _API_PASSWORD,
    per_call_limit: int = DEFAULT_SMS_PER_CALL,
    daily_cap: int | None = None,
    now: Callable[[], datetime] | None = None,
) -> TwilioSmsSender:
    return TwilioSmsSender(
        account_sid=_ACCOUNT,
        from_number=_FROM,
        username=username,
        password=password,
        per_call_limit=per_call_limit,
        daily_cap=daily_cap,
        now=now,
        client=client,
    )


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(201, json={"sid": "SM1"})


def _assert_no_secrets(text: str, *extra: str) -> None:
    forbidden = (_TO, _FROM, _API_PASSWORD, _AUTH_PASSWORD, "Captain speaking", *extra)
    for secret in forbidden:
        assert secret not in text


def test_post_sends_the_twilio_form_with_a_ten_second_timeout() -> None:
    with _client(_ok) as (client, seen):
        sender = _sender(client)
        delivery = sender.send_link(
            call_id="call-1",
            to=_TO,
            url=allowlisted_url("project", "fr"),
            language="fr",
        )
        sender.flush()
        sender.close()
    assert isinstance(delivery, SmsDelivery)
    assert delivery.page == "project"
    assert delivery.body == render_sms(delivery.url, "fr")
    assert len(seen) == 1
    request = seen[0]
    assert request.method == "POST"
    assert request.url.host == "api.twilio.com"
    assert request.url.path == f"/2010-04-01/Accounts/{_ACCOUNT}/Messages.json"
    assert _form(request) == {"To": _TO, "From": _FROM, "Body": delivery.body}
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert request.headers["authorization"] == _basic(_API_SID, _API_PASSWORD)
    timeout = request.extensions["timeout"]
    assert timeout == {"connect": 10.0, "read": 10.0, "write": 10.0, "pool": 10.0}


def test_account_token_auth_uses_the_account_sid_and_auth_token() -> None:
    with _client(_ok) as (client, seen):
        sender = _sender(client, username=_ACCOUNT, password=_AUTH_PASSWORD)
        sender.send_link(
            call_id="call-1",
            to=_TO,
            url=allowlisted_url("info", "en"),
            language="en",
        )
        sender.flush()
        sender.close()
    assert seen[0].headers["authorization"] == _basic(_ACCOUNT, _AUTH_PASSWORD)
    assert _API_PASSWORD not in seen[0].headers["authorization"]


def test_send_link_returns_before_the_post_finishes() -> None:
    entered = threading.Event()
    release = threading.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        entered.set()
        assert release.wait(timeout=2)
        return _ok(request)

    with _client(handler) as (client, seen):
        sender = _sender(client)
        started = time.monotonic()
        delivery = sender.send_link(
            call_id="call-1",
            to=_TO,
            url=allowlisted_url("info", "en"),
            language="en",
        )
        elapsed = time.monotonic() - started
        assert delivery.page == "info"
        assert elapsed < 1
        release.set()
        sender.flush()
        sender.close()
    assert entered.is_set()
    assert len(seen) == 1


@pytest.mark.parametrize(
    "url",
    [
        "https://pay.example/card",
        "https://www.berrymappemonde.org/en/?utm=sms",
        "javascript:alert(1)",
    ],
)
def test_rejected_urls_send_nothing_and_do_not_spend_the_budget(url: str) -> None:
    with _client(_ok) as (client, seen):
        sender = _sender(client, per_call_limit=1)
        with pytest.raises(SmsUrlRejected):
            sender.send_link(call_id="call-1", to=_TO, url=url, language="en")
        sender.flush()
        assert seen == []
        sender.send_link(
            call_id="call-1",
            to=_TO,
            url=allowlisted_url("info", "en"),
            language="en",
        )
        sender.flush()
        sender.close()
    assert len(seen) == 1


def test_rejected_destinations_send_nothing_and_do_not_spend_the_budget() -> None:
    with _client(_ok) as (client, seen):
        sender = _sender(client, per_call_limit=1)
        for destination in ("15555550100", "not-a-phone", "+0123", "++15555550100"):
            with pytest.raises(SmsDestinationRejected):
                sender.send_link(
                    call_id="call-1",
                    to=destination,
                    url=allowlisted_url("info", "en"),
                    language="en",
                )
        sender.flush()
        assert seen == []
        sender.send_link(
            call_id="call-1",
            to=_TO,
            url=allowlisted_url("info", "en"),
            language="en",
        )
        sender.flush()
        sender.close()
    assert len(seen) == 1


def test_per_call_limit_sends_nothing_after_the_budget() -> None:
    with _client(_ok) as (client, seen):
        sender = _sender(client, per_call_limit=1)
        sender.send_link(
            call_id="call-1",
            to=_TO,
            url=allowlisted_url("membership", "en"),
            language="en",
        )
        with pytest.raises(SmsRateLimitError) as caught:
            sender.send_link(
                call_id="call-1",
                to=_TO,
                url=allowlisted_url("membership", "en"),
                language="en",
            )
        other = sender.send_link(
            call_id="call-2",
            to=_TO,
            url=allowlisted_url("project", "fr"),
            language="fr",
        )
        sender.flush()
        sender.close()
    assert caught.value.call_id == "call-1"
    assert caught.value.limit == 1
    assert _TO not in str(caught.value)
    assert other.page == "project"
    assert len(seen) == 2
    assert [item.url.path.endswith("Messages.json") for item in seen] == [True, True]


@pytest.mark.parametrize(("status", "code"), [(400, 21211), (500, 20500)])
def test_twilio_http_errors_are_logged_and_swallowed(
    status: int,
    code: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    leaked = f"The number {_TO} failed token={_AUTH_PASSWORD} body=Captain speaking."

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"code": code, "message": leaked, "status": status})

    with _client(handler) as (client, seen), _silence_redaction():
        sender = _sender(client, password=_AUTH_PASSWORD)
        with caplog.at_level(logging.DEBUG, logger="voice_ai.actions.sms"):
            delivery = sender.send_link(
                call_id="call-1",
                to=_TO,
                url=allowlisted_url("info", "en"),
                language="en",
            )
            sender.flush()
        sender.close()
    assert delivery.body.startswith("Captain speaking.")
    assert len(seen) == 1
    text = _logged(caplog)
    assert f"twilio_code={code}" in text
    assert f"http_status={status}" in text
    _assert_no_secrets(text, leaked, _basic(_ACCOUNT, _AUTH_PASSWORD))


def test_non_json_and_transport_failures_omit_the_body_and_the_number(
    caplog: pytest.LogCaptureFixture,
) -> None:
    leaked = f"{_TO} {_AUTH_PASSWORD} Captain speaking."
    calls = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(502, text=leaked)
        raise httpx.ConnectError(leaked)

    with _client(handler) as (client, seen), _silence_redaction():
        sender = _sender(client, password=_AUTH_PASSWORD, per_call_limit=2)
        with caplog.at_level(logging.DEBUG, logger="voice_ai.actions.sms"):
            first = sender.send_link(
                call_id="call-1",
                to=_TO,
                url=allowlisted_url("info", "en"),
                language="en",
            )
            sender.flush()
            second = sender.send_link(
                call_id="call-1",
                to=_TO,
                url=allowlisted_url("info", "fr"),
                language="fr",
            )
            sender.flush()
        sender.close()
    assert first.page == "info"
    assert second.language == "fr"
    assert len(seen) == 2
    text = _logged(caplog)
    assert "http_status=502" in text
    assert "twilio_code=unavailable" in text
    assert "twilio_code=transport" in text
    _assert_no_secrets(text, leaked)


def test_factory_returns_the_mock_when_settings_are_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cases = (
        {},
        {"TWILIO_ACCOUNT_SID": _ACCOUNT},
        {"TWILIO_AUTH_TOKEN": _AUTH_PASSWORD, "TWILIO_PHONE_NUMBER": _FROM},
        {
            "TWILIO_ACCOUNT_SID": _ACCOUNT,
            "TWILIO_API_KEY_SID": _API_SID,
            "TWILIO_PHONE_NUMBER": _FROM,
        },
        {
            "TWILIO_ACCOUNT_SID": "   ",
            "TWILIO_AUTH_TOKEN": _AUTH_PASSWORD,
            "TWILIO_PHONE_NUMBER": _FROM,
        },
        {
            "TWILIO_ACCOUNT_SID": "../not-a-sid",
            "TWILIO_AUTH_TOKEN": _AUTH_PASSWORD,
            "TWILIO_PHONE_NUMBER": _FROM,
        },
    )
    for values in cases:
        _clear_env(monkeypatch, **values)
        sender = sms_sender_from_env()
        assert isinstance(sender, MockSmsSender)


def test_factory_strips_settings_and_prefers_the_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[httpx.Request] = []
    constructed: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok(request)

    transport = httpx.MockTransport(handler)
    real = httpx.Client

    def factory(*_args: object, **kwargs: object) -> httpx.Client:
        constructed.update(kwargs)
        kwargs["transport"] = transport
        return real(**kwargs)

    monkeypatch.setattr("voice_ai.actions.sms.httpx.Client", factory)
    _clear_env(
        monkeypatch,
        TWILIO_ACCOUNT_SID=f"  {_ACCOUNT}  ",
        TWILIO_AUTH_TOKEN=f"  {_AUTH_PASSWORD}  ",
        TWILIO_API_KEY_SID=f"  {_API_SID}  ",
        TWILIO_API_KEY_SECRET=f"  {_API_PASSWORD}  ",
        TWILIO_PHONE_NUMBER=f"  {_FROM}  ",
    )
    sender = sms_sender_from_env()
    assert isinstance(sender, TwilioSmsSender)
    assert isinstance(sender, SmsLinkSender)
    delivery = sender.send_link(
        call_id="call-1",
        to=_TO,
        url=allowlisted_url("info", "en"),
        language="en-US",
    )
    sender.flush()
    sender.close()
    assert delivery.language == "en"
    assert constructed["timeout"] == 10.0
    assert constructed["follow_redirects"] is False
    assert constructed["trust_env"] is False
    assert len(seen) == 1
    request = seen[0]
    assert request.headers["authorization"] == _basic(_API_SID, _API_PASSWORD)
    assert _AUTH_PASSWORD not in request.headers["authorization"]
    assert _form(request)["From"] == _FROM
    assert _form(request)["To"] == _TO
    assert _form(request)["Body"] == delivery.body


def test_factory_uses_the_auth_token_when_the_api_key_is_incomplete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok(request)

    transport = httpx.MockTransport(handler)
    real = httpx.Client

    def factory(*_args: object, **kwargs: object) -> httpx.Client:
        kwargs["transport"] = transport
        return real(**kwargs)

    monkeypatch.setattr("voice_ai.actions.sms.httpx.Client", factory)
    _clear_env(
        monkeypatch,
        TWILIO_ACCOUNT_SID=_ACCOUNT,
        TWILIO_AUTH_TOKEN=_AUTH_PASSWORD,
        TWILIO_API_KEY_SID=_API_SID,
        TWILIO_PHONE_NUMBER=_FROM,
    )
    sender = sms_sender_from_env()
    assert isinstance(sender, TwilioSmsSender)
    sender.send_link(
        call_id="call-1",
        to=_TO,
        url=allowlisted_url("membership", "fr"),
        language="fr",
    )
    sender.flush()
    sender.close()
    assert seen[0].headers["authorization"] == _basic(_ACCOUNT, _AUTH_PASSWORD)


def _twilio_env(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_env(
        monkeypatch,
        TWILIO_ACCOUNT_SID=_ACCOUNT,
        TWILIO_AUTH_TOKEN=_AUTH_PASSWORD,
        TWILIO_API_KEY_SID=_API_SID,
        TWILIO_API_KEY_SECRET=_API_PASSWORD,
        TWILIO_PHONE_NUMBER=_FROM,
        TWILIO_SMS_DAILY_CAP="50",
    )


def test_captain_default_stays_on_the_mock_when_twilio_is_configured(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from voice_ai.app.llm import FakeLLMProvider
    from voice_ai.orchestrator.captain import CaptainOrchestrator
    from voice_ai.resilience import JsonMemoryStore

    _twilio_env(monkeypatch)
    captain = CaptainOrchestrator(
        llm=FakeLLMProvider(tokens=["ok"]),
        memory=JsonMemoryStore(tmp_path / "callers.json", ttl_seconds=3600),
        load_narration=False,
        owns_memory=False,
    )
    try:
        assert isinstance(captain.sms, MockSmsSender)
    finally:
        captain.close()


def test_isolated_demo_captain_stays_on_the_mock_when_twilio_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from voice_ai.demo_ui.app import isolated_demo_captain

    _twilio_env(monkeypatch)
    captain = isolated_demo_captain()
    try:
        assert isinstance(captain.sms, MockSmsSender)
    finally:
        captain.close()


def test_live_app_uses_the_env_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    from voice_ai.orchestrator.app import create_captain_app

    _twilio_env(monkeypatch)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("VOICE_AI_ENABLE_DEMO_UI", raising=False)
    application = create_captain_app()
    sender = application.state.orchestrator.sms
    try:
        assert isinstance(sender, TwilioSmsSender)
    finally:
        sender.close()
        application.state.orchestrator.close()


def test_daily_cap_blocks_every_call_until_utc_midnight(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = {"now": datetime(2026, 12, 1, 23, 59, tzinfo=UTC)}

    def now() -> datetime:
        return clock["now"]

    def send(sender: TwilioSmsSender, call_id: str) -> None:
        sender.send_link(
            call_id=call_id,
            to=_TO,
            url=allowlisted_url("info", "en"),
            language="en",
        )

    with _client(_ok) as (client, seen), _silence_redaction():
        sender = _sender(client, daily_cap=2, per_call_limit=3, now=now)
        with caplog.at_level(logging.DEBUG, logger="voice_ai.actions.sms"):
            send(sender, "call-1")
            send(sender, "call-2")
            with pytest.raises(SmsRateLimitError) as blocked:
                send(sender, "call-1")
            with pytest.raises(SmsRateLimitError) as other:
                send(sender, "call-3")
            sender.flush()
            assert len(seen) == 2
            clock["now"] = datetime(2026, 12, 2, 0, 0, tzinfo=UTC)
            send(sender, "call-3")
            sender.flush()
        sender.close()
    assert blocked.value.limit == 2
    assert other.value.call_id == "call-3"
    assert other.value.limit == 2
    assert _TO not in str(blocked.value)
    assert _TO not in str(other.value)
    assert len(seen) == 3
    warnings = [record for record in caplog.records if record.levelno >= logging.WARNING]
    assert len(warnings) == 1
    assert warnings[0].getMessage() == "sms_daily_cap limit=2"
    _assert_no_secrets(_logged(caplog))


def test_daily_cap_defaults_to_50_and_reads_the_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TWILIO_SMS_DAILY_CAP", raising=False)
    unset = TwilioSmsSender(
        account_sid=_ACCOUNT,
        from_number=_FROM,
        username=_API_SID,
        password=_API_PASSWORD,
    )
    try:
        assert unset.daily_cap == DEFAULT_SMS_DAILY_CAP == 50
    finally:
        unset.close()
    monkeypatch.setenv("TWILIO_SMS_DAILY_CAP", "12")
    configured = TwilioSmsSender(
        account_sid=_ACCOUNT,
        from_number=_FROM,
        username=_API_SID,
        password=_API_PASSWORD,
    )
    try:
        assert configured.daily_cap == 12
    finally:
        configured.close()
    monkeypatch.setenv("TWILIO_SMS_DAILY_CAP", "nope")
    fallback = TwilioSmsSender(
        account_sid=_ACCOUNT,
        from_number=_FROM,
        username=_API_SID,
        password=_API_PASSWORD,
    )
    try:
        assert fallback.daily_cap == 50
    finally:
        fallback.close()


def _held(number: str) -> int:
    """How many texts to ``number`` anything in the process can still reach."""
    gc.collect()
    return sum(
        isinstance(item, SmsDelivery) and item.to == number for item in gc.get_objects()
    )


def test_a_sent_number_is_not_kept_until_the_next_text() -> None:
    with _client(_ok) as (client, seen):
        sender = _sender(client)
        sender.send_link(
            call_id="call-1", to=_TO, url=allowlisted_url("info", "en"), language="en"
        )
        # Not ``flush``: its own job would push the last text out of the worker.
        give_up = time.monotonic() + 1
        while (not seen or _held(_TO)) and time.monotonic() < give_up:
            time.sleep(0.01)
        assert len(seen) == 1
        assert _held(_TO) == 0
        sender.close()


def test_forget_cancels_a_text_that_was_not_sent_yet_and_keeps_the_others() -> None:
    release = threading.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        assert release.wait(timeout=2)
        return _ok(request)

    other, first = "+15555550101", "+15555550102"
    with _client(handler) as (client, seen):
        sender = _sender(client)
        for call_id, number in (("call-0", first), ("call-1", _TO), ("call-2", other)):
            sender.send_link(
                call_id=call_id, to=number, url=allowlisted_url("info", "en"), language="en"
            )
        sender.forget(call_id="call-9", to=_TO)
        assert _held(_TO) == 0
        release.set()
        sender.flush()
        sender.close()
    assert [_form(request)["To"] for request in seen] == [first, other]


def test_forget_waits_for_a_text_that_is_being_sent() -> None:
    entered, release = threading.Event(), threading.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        entered.set()
        assert release.wait(timeout=2)
        return _ok(request)

    with _client(handler) as (client, _seen):
        sender = _sender(client)
        sender.send_link(
            call_id="call-1", to=_TO, url=allowlisted_url("info", "en"), language="en"
        )
        assert entered.wait(timeout=2)
        threading.Timer(0.1, release.set).start()
        began = time.monotonic()
        sender.forget(call_id="call-1", to=_TO)
        assert time.monotonic() - began < 1.5  # as soon as it is sent, not after the full wait
        assert _held(_TO) == 0
        assert sender._counts == {}
        sender.close()


def test_forget_does_not_wait_for_a_text_to_somebody_else() -> None:
    entered, release = threading.Event(), threading.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        entered.set()
        assert release.wait(timeout=2)
        return _ok(request)

    with _client(handler) as (client, _seen):
        sender = _sender(client)
        sender.send_link(
            call_id="call-1", to="+15555550101", url=allowlisted_url("info", "en"), language="en"
        )
        assert entered.wait(timeout=2)
        sender.forget(call_id="call-2", to=_TO)
        assert not release.is_set()
        assert _held("+15555550101") == 1  # still on its way
        release.set()
        sender.close()


def test_forget_fails_when_the_send_does_not_finish(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("voice_ai.actions.sms._FORGET_WAIT_S", 0.05)
    entered, release = threading.Event(), threading.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        entered.set()
        assert release.wait(timeout=2)
        return _ok(request)

    with _client(handler) as (client, _seen):
        sender = _sender(client)
        sender.send_link(
            call_id="call-1", to=_TO, url=allowlisted_url("info", "en"), language="en"
        )
        assert entered.wait(timeout=2)
        with pytest.raises(TimeoutError):
            sender.forget(call_id="call-1", to=_TO)
        release.set()
        sender.close()
