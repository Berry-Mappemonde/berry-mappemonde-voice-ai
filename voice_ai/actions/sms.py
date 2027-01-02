"""Public SMS links for the Captain.

``MockSmsSender`` records an SMS in memory and does not open a connection.
``TwilioSmsSender`` posts the same allowlisted page to the Twilio Messages
API on a background thread, then returns without waiting for that post.
``sms_sender_from_env`` uses the Twilio sender when its credentials are set,
and the mock otherwise.

The only URLs that can be sent are the public Berry-Mappemonde pages listed
below: information, membership, and the expedition project, always on
``https://www.berrymappemonde.org``.

The membership link is the public association page, where joining is
explained. A checkout URL is not on the allowlist. Card numbers, keypad
codes, and other payment credentials are not parameters of this sender.
"""

from __future__ import annotations

import os
import queue
import re
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Protocol, runtime_checkable
from urllib.parse import urlsplit

import httpx

from voice_ai.actions.common import require_call_id, require_language
from voice_ai.actions.redact import get_logger

logger = get_logger(__name__)

PUBLIC_ORIGIN = "https://www.berrymappemonde.org"
PUBLIC_HOME = f"{PUBLIC_ORIGIN}/"

# Localized public pages. ``info`` is the home page, ``membership`` is the
# association page (joining is explained there), and ``project`` is the
# expedition page. Paths stay free of digits so a template cannot invent one.
PUBLIC_PAGES: dict[str, dict[str, str]] = {
    "info": {
        "en": f"{PUBLIC_ORIGIN}/en/",
        "fr": f"{PUBLIC_ORIGIN}/fr/",
    },
    "membership": {
        "en": f"{PUBLIC_ORIGIN}/en/association/",
        "fr": f"{PUBLIC_ORIGIN}/fr/association/",
    },
    "project": {
        "en": f"{PUBLIC_ORIGIN}/en/expedition/",
        "fr": f"{PUBLIC_ORIGIN}/fr/expedition/",
    },
}

ALLOWLISTED_URLS: frozenset[str] = frozenset(
    {PUBLIC_HOME, *(url for localized in PUBLIC_PAGES.values() for url in localized.values())}
)

SMS_TEMPLATES: dict[str, str] = {
    "en": "Captain speaking. Public Berry-Mappemonde page: {url}",
    "fr": "Le capitaine à l'appareil. Page publique Berry-Mappemonde : {url}",
}

DEFAULT_SMS_PER_CALL = 3
DEFAULT_SMS_DAILY_CAP = 50

_E164 = re.compile(r"\A\+[1-9]\d{7,14}\Z")
_SEGMENT = re.compile(r"\A[a-z0-9-]+\Z")
# Account SID is interpolated into the Twilio path. Anything else is rejected
# so the request cannot leave /2010-04-01/Accounts/{AccountSid}/Messages.json.
_ACCOUNT_SID = re.compile(r"\A[A-Za-z0-9]{2,64}\Z")
_TWILIO_MESSAGES_URL = (
    "https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"
)
_HTTP_TIMEOUT_S = 10.0
# How long a caller waits on the line for a text that is being sent.
_FORGET_WAIT_S = 3.0


class SmsLinkError(Exception):
    """Base error for an SMS that was not recorded."""


class SmsUrlRejected(SmsLinkError):
    """The URL is not one of the public allowlisted pages."""

    def __init__(self) -> None:
        super().__init__("url is not an allowlisted public Berry-Mappemonde page")


class SmsDestinationRejected(SmsLinkError):
    """The destination is not an E.164 phone number."""

    def __init__(self) -> None:
        super().__init__("destination is not a phone number in E.164 form")


class SmsRateLimitError(SmsLinkError):
    """This call has already used its SMS budget."""

    def __init__(self, call_id: str, limit: int) -> None:
        self.call_id = call_id
        self.limit = limit
        super().__init__(f"sms rate limit of {limit} reached for call {call_id}")


def _check_templates() -> None:
    for language, template in SMS_TEMPLATES.items():
        if template.count("{url}") != 1:
            raise RuntimeError(f"SMS template for {language} must contain one URL placeholder")
        if any(char.isdigit() for char in template.replace("{url}", "")):
            raise RuntimeError(f"SMS template for {language} must not contain digits")


_check_templates()


def allowlisted_url(page: str, language: str) -> str:
    """Return the public URL for ``page`` (``info``, ``membership``, or ``project``)."""
    lang = require_language(language)
    localized = PUBLIC_PAGES.get(page)
    if localized is None:
        raise ValueError("unknown public page")
    return localized[lang]


def canonical_public_url(url: str) -> str:
    """Return the allowlisted form of ``url``, or reject it.

    The match is exact after a narrow normalization: ``https``, the host
    ``www.berrymappemonde.org``, no user info, no port, no query, no fragment,
    and no percent-encoding. A missing trailing slash is added. Anything else
    is rejected, including other hosts and other paths on this host.
    """
    if not isinstance(url, str):
        raise TypeError("url must be a string")
    candidate = url.strip()
    if not candidate or any(char.isspace() for char in candidate):
        raise SmsUrlRejected()
    if any(char in candidate for char in "?#\\%"):
        raise SmsUrlRejected()
    parts = urlsplit(candidate)
    if parts.scheme.lower() != "https":
        raise SmsUrlRejected()
    if parts.username is not None or parts.password is not None:
        raise SmsUrlRejected()
    if parts.port is not None:
        raise SmsUrlRejected()
    if parts.query or parts.fragment:
        raise SmsUrlRejected()
    if parts.netloc.casefold() != "www.berrymappemonde.org":
        raise SmsUrlRejected()
    raw_path = parts.path or "/"
    if not raw_path.startswith("/"):
        raise SmsUrlRejected()
    path = raw_path.casefold()
    if "//" in path or ".." in path:
        raise SmsUrlRejected()
    if any(segment in {".", ".."} for segment in path.split("/")):
        raise SmsUrlRejected()
    if path != "/" and not path.endswith("/"):
        path = f"{path}/"
    body = path.strip("/")
    if body:
        for segment in body.split("/"):
            if _SEGMENT.fullmatch(segment) is None:
                raise SmsUrlRejected()
    canonical = f"{PUBLIC_ORIGIN}{path}"
    if canonical not in ALLOWLISTED_URLS:
        raise SmsUrlRejected()
    return canonical


def page_for_url(url: str) -> str:
    """Return ``info``, ``membership``, or ``project`` for an allowlisted URL."""
    canonical = canonical_public_url(url)
    if canonical == PUBLIC_HOME:
        return "info"
    for name, localized in PUBLIC_PAGES.items():
        if canonical in localized.values():
            return name
    raise SmsUrlRejected()


def render_sms(url: str, language: str) -> str:
    """Fill the English or French template with a canonical public URL."""
    canonical = canonical_public_url(url)
    lang = require_language(language)
    return SMS_TEMPLATES[lang].replace("{url}", canonical)


def _require_destination(destination: object) -> str:
    if not isinstance(destination, str) or _E164.fullmatch(destination) is None:
        raise SmsDestinationRejected()
    return destination


@dataclass(frozen=True, slots=True)
class SmsDelivery:
    """One SMS recorded in memory. ``repr`` hides the destination number."""

    call_id: str
    to: str
    url: str
    language: str
    page: str
    body: str

    def __repr__(self) -> str:
        return (
            "SmsDelivery("
            f"call_id={self.call_id!r}, to='redacted', url={self.url!r}, "
            f"language={self.language!r}, page={self.page!r}, body={self.body!r})"
        )


@runtime_checkable
class SmsLinkSender(Protocol):
    """Sends one allowlisted public link. No payment method is part of this API."""

    def send_link(
        self,
        *,
        call_id: str,
        to: str,
        url: str,
        language: str,
    ) -> SmsDelivery:
        """Record an SMS whose body is the public-page template."""

    def forget(self, *, call_id: str, to: str | None) -> None:
        """Delete what is kept about this call's texts, and any text to this number."""


def _texted(delivery: SmsDelivery, call_id: str, to: str | None) -> bool:
    return delivery.call_id == call_id or (to is not None and delivery.to == to)


def _require_limit(per_call_limit: int) -> int:
    if isinstance(per_call_limit, bool) or not isinstance(per_call_limit, int):
        raise TypeError("per_call_limit must be a positive integer")
    if per_call_limit < 1:
        raise ValueError("per_call_limit must be a positive integer")
    return per_call_limit


def _prepare_link(
    *,
    call_id: str,
    to: str,
    url: str,
    language: str,
    counts: dict[str, int],
    limit: int,
) -> tuple[SmsDelivery, int]:
    """Run the shared checks and return the delivery plus the current count.

    A rejected call id, language, destination, URL, or per-call budget leaves
    ``counts`` unchanged.
    """
    checked_call = require_call_id(call_id)
    lang = require_language(language)
    destination = _require_destination(to)
    canonical = canonical_public_url(url)
    count = counts.get(checked_call, 0)
    if count >= limit:
        raise SmsRateLimitError(checked_call, limit)
    page = page_for_url(canonical)
    delivery = SmsDelivery(
        call_id=checked_call,
        to=destination,
        url=canonical,
        language=lang,
        page=page,
        body=SMS_TEMPLATES[lang].replace("{url}", canonical),
    )
    return delivery, count


def _accept_link(
    *,
    call_id: str,
    to: str,
    url: str,
    language: str,
    counts: dict[str, int],
    limit: int,
) -> SmsDelivery:
    """Run the shared checks and reserve one slot in the per-call budget."""
    delivery, count = _prepare_link(
        call_id=call_id,
        to=to,
        url=url,
        language=language,
        counts=counts,
        limit=limit,
    )
    counts[delivery.call_id] = count + 1
    return delivery


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _utc_day(moment: datetime) -> date:
    if not isinstance(moment, datetime):
        raise TypeError("clock must return a datetime")
    if moment.tzinfo is None or moment.tzinfo.utcoffset(moment) is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).date()


def _daily_cap_from_env() -> int:
    """Return ``TWILIO_SMS_DAILY_CAP``, or 50 when it is unset or unusable."""
    raw = os.environ.get("TWILIO_SMS_DAILY_CAP", "").strip()
    if not raw or not raw.isascii() or not raw.isdigit():
        return DEFAULT_SMS_DAILY_CAP
    value = int(raw)
    if value < 1:
        return DEFAULT_SMS_DAILY_CAP
    return value


def _messages_url(account_sid: str) -> str:
    if _ACCOUNT_SID.fullmatch(account_sid) is None:
        raise ValueError("account_sid is not a Twilio account SID")
    return _TWILIO_MESSAGES_URL.format(account_sid=account_sid)


def _setting(name: str) -> str:
    return os.environ.get(name, "").strip()


def _twilio_error_code(response: httpx.Response) -> str:
    """Return Twilio's numeric ``code``, never the error message.

    The message often repeats the destination number. It is not logged.
    """
    try:
        payload = response.json()
    except ValueError:
        return "unavailable"
    if not isinstance(payload, dict):
        return "unavailable"
    code = payload.get("code")
    if isinstance(code, bool) or not isinstance(code, int | str):
        return "unavailable"
    if isinstance(code, int):
        return str(code)
    if code.isascii() and code.isdigit() and 1 <= len(code) <= 8:
        return code
    return "unavailable"


class MockSmsSender:
    """In-memory ``SmsLinkSender`` with a per-call budget.

    Rejected URLs and rejected destinations do not consume the budget.
    The destination number is kept on the delivery so a later adapter could
    pass it on, and it is omitted from the log line.
    """

    def __init__(self, *, per_call_limit: int = DEFAULT_SMS_PER_CALL) -> None:
        self.per_call_limit = _require_limit(per_call_limit)
        self.sent: list[SmsDelivery] = []
        self._counts: dict[str, int] = {}

    def send_link(
        self,
        *,
        call_id: str,
        to: str,
        url: str,
        language: str,
    ) -> SmsDelivery:
        """Record one allowlisted link, or reject the URL, the number, or the budget."""
        delivery = _accept_link(
            call_id=call_id,
            to=to,
            url=url,
            language=language,
            counts=self._counts,
            limit=self.per_call_limit,
        )
        self.sent.append(delivery)
        logger.info(
            "sms_link_recorded call_id=%s language=%s page=%s",
            delivery.call_id,
            delivery.language,
            delivery.page,
        )
        return delivery

    def forget(self, *, call_id: str, to: str | None) -> None:
        """Delete what is kept about this call's texts, and any text to this number."""
        self.sent[:] = [item for item in self.sent if not _texted(item, call_id, to)]
        self._counts.pop(call_id, None)


class TwilioSmsSender:
    """``SmsLinkSender`` that posts to Twilio off the call thread.

    ``send_link`` uses the same allowlist, E.164, and per-call checks as
    ``MockSmsSender`` and returns the delivery before the HTTP call. The POST
    runs on a daemon thread with a 10-second timeout. A failed post is logged
    with the Twilio error code and is not raised. Logs omit the destination
    number, the auth secret, and the message body.

    A daily cap (``TWILIO_SMS_DAILY_CAP``, default 50) counts every call this
    sender accepts. It resets at UTC midnight. Past the cap, ``send_link``
    raises ``SmsRateLimitError`` and queues nothing.
    """

    def __init__(
        self,
        *,
        account_sid: str,
        from_number: str,
        username: str,
        password: str,
        per_call_limit: int = DEFAULT_SMS_PER_CALL,
        daily_cap: int | None = None,
        now: Callable[[], datetime] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        if not isinstance(from_number, str) or not from_number:
            raise ValueError("from_number is empty")
        if not isinstance(username, str) or not username:
            raise ValueError("username is empty")
        if not isinstance(password, str) or not password:
            raise ValueError("password is empty")
        self.per_call_limit = _require_limit(per_call_limit)
        self.daily_cap = (
            _require_limit(daily_cap) if daily_cap is not None else _daily_cap_from_env()
        )
        self._now = _utc_now if now is None else now
        self._daily_day: date | None = None
        self._daily_count = 0
        self._daily_warned = False
        self._url = _messages_url(account_sid)
        self._from_number = from_number
        self._username = username
        self._password = password
        self._client = client
        self._owns_client = client is None
        self._counts: dict[str, int] = {}
        # Guards everything below. Notified each time a post ends.
        self._lock = threading.Condition()
        self._waiting: deque[SmsDelivery] = deque()
        self._sending: SmsDelivery | None = None
        self._queue: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._thread: threading.Thread | None = None

    def send_link(
        self,
        *,
        call_id: str,
        to: str,
        url: str,
        language: str,
    ) -> SmsDelivery:
        """Accept one allowlisted link and queue the Twilio post."""
        with self._lock:
            delivery, count = _prepare_link(
                call_id=call_id,
                to=to,
                url=url,
                language=language,
                counts=self._counts,
                limit=self.per_call_limit,
            )
            if not self._take_daily_locked():
                if not self._daily_warned:
                    self._daily_warned = True
                    logger.warning("sms_daily_cap limit=%s", self.daily_cap)
                raise SmsRateLimitError(delivery.call_id, self.daily_cap)
            self._counts[delivery.call_id] = count + 1
            self._waiting.append(delivery)
            self._start_worker_locked()
        self._queue.put(self._post_next)
        logger.info(
            "sms_link_accepted call_id=%s language=%s page=%s",
            delivery.call_id,
            delivery.language,
            delivery.page,
        )
        return delivery

    def forget(self, *, call_id: str, to: str | None) -> None:
        """Cancel this caller's unsent texts and drop what is kept about the call.

        A text already on its way cannot be recalled. This waits for that post
        to end, which releases the number, and raises ``TimeoutError`` when it
        does not end in time.
        """
        with self._lock:
            self._waiting = deque(
                item for item in self._waiting if not _texted(item, call_id, to)
            )
            self._counts.pop(call_id, None)
            if not self._lock.wait_for(
                lambda: self._sending is None or not _texted(self._sending, call_id, to),
                timeout=_FORGET_WAIT_S,
            ):
                raise TimeoutError("a text to this caller is still being sent")

    def flush(self, timeout: float = 5.0) -> None:
        """Wait until queued posts have finished. The call path does not call this."""
        if self._thread is None:
            return
        finished = threading.Event()
        self._queue.put(finished.set)
        if not finished.wait(timeout):
            raise TimeoutError("timed out waiting for the SMS send")

    def close(self) -> None:
        """Stop the worker after the queued posts and close an owned HTTP client."""
        thread = self._thread
        if thread is not None and thread.is_alive():
            self._queue.put(None)
            thread.join(timeout=5)
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def _take_daily_locked(self) -> bool:
        today = _utc_day(self._now())
        if self._daily_day != today:
            self._daily_day = today
            self._daily_count = 0
            self._daily_warned = False
        if self._daily_count >= self.daily_cap:
            return False
        self._daily_count += 1
        return True

    def _start_worker_locked(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            return
        thread = threading.Thread(target=self._loop, name="sms-twilio", daemon=True)
        thread.start()
        self._thread = thread

    def _loop(self) -> None:
        while True:
            job = self._queue.get()
            if job is None:
                return
            try:
                job()
            except Exception:  # noqa: BLE001 - the traceback can contain the number and the body
                logger.warning("sms_send_failed twilio_code=internal")

    def _post_next(self) -> None:
        """Post the oldest waiting text. ``forget`` may have removed it."""
        with self._lock:
            if not self._waiting:
                return
            self._sending = self._waiting.popleft()
        try:
            self._post(self._sending)
        finally:
            with self._lock:
                self._sending = None
                self._lock.notify_all()

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                timeout=_HTTP_TIMEOUT_S,
                follow_redirects=False,
                trust_env=False,
            )
            self._owns_client = True
        return self._client

    def _post(self, delivery: SmsDelivery) -> None:
        try:
            response = self._http().post(
                self._url,
                data={
                    "To": delivery.to,
                    "From": self._from_number,
                    "Body": delivery.body,
                },
                auth=(self._username, self._password),
                timeout=_HTTP_TIMEOUT_S,
            )
            status = response.status_code
            if 200 <= status < 300:
                logger.info(
                    "sms_send_completed call_id=%s http_status=%s",
                    delivery.call_id,
                    status,
                )
                return
            code = _twilio_error_code(response)
        except Exception:  # noqa: BLE001 - the error text can contain the number and the body
            logger.warning(
                "sms_send_failed call_id=%s http_status=none twilio_code=transport",
                delivery.call_id,
            )
            return
        logger.warning(
            "sms_send_failed call_id=%s http_status=%s twilio_code=%s",
            delivery.call_id,
            status,
            code,
        )


def sms_sender_from_env() -> SmsLinkSender:
    """Return a Twilio sender when the required settings are set, else the mock.

    ``TWILIO_API_KEY_SID`` and ``TWILIO_API_KEY_SECRET`` authenticate the
    request when both are set. Otherwise ``TWILIO_ACCOUNT_SID`` and
    ``TWILIO_AUTH_TOKEN`` do. Both paths also need ``TWILIO_PHONE_NUMBER``
    and a usable ``TWILIO_ACCOUNT_SID`` for the Messages URL.
    """
    account_sid = _setting("TWILIO_ACCOUNT_SID")
    from_number = _setting("TWILIO_PHONE_NUMBER")
    api_key_sid = _setting("TWILIO_API_KEY_SID")
    api_key_secret = _setting("TWILIO_API_KEY_SECRET")
    auth_token = _setting("TWILIO_AUTH_TOKEN")
    if api_key_sid and api_key_secret:
        username, password = api_key_sid, api_key_secret
    elif auth_token:
        username, password = account_sid, auth_token
    else:
        return MockSmsSender()
    if not account_sid or not from_number or not username or not password:
        return MockSmsSender()
    if _ACCOUNT_SID.fullmatch(account_sid) is None:
        return MockSmsSender()
    return TwilioSmsSender(
        account_sid=account_sid,
        from_number=from_number,
        username=username,
        password=password,
    )
