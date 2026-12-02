"""Public SMS links for the Captain.

``MockSmsSender`` records an SMS in memory. It does not call Twilio and it
does not open a network connection. The only URLs that can be sent are the
public Berry-Mappemonde pages listed below: information, membership, and the
expedition project, always on ``https://www.berrymappemonde.org``.

The membership link is the public association page, where joining is
explained. A checkout URL is not on the allowlist. Card numbers, keypad
codes, and other payment credentials are not parameters of this sender.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from urllib.parse import urlsplit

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

_E164 = re.compile(r"\A\+[1-9]\d{7,14}\Z")
_SEGMENT = re.compile(r"\A[a-z0-9-]+\Z")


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


class MockSmsSender:
    """In-memory ``SmsLinkSender`` with a per-call budget.

    Rejected URLs and rejected destinations do not consume the budget.
    The destination number is kept on the delivery so a later adapter could
    pass it on, and it is omitted from the log line.
    """

    def __init__(self, *, per_call_limit: int = DEFAULT_SMS_PER_CALL) -> None:
        if isinstance(per_call_limit, bool) or not isinstance(per_call_limit, int):
            raise TypeError("per_call_limit must be a positive integer")
        if per_call_limit < 1:
            raise ValueError("per_call_limit must be a positive integer")
        self.per_call_limit = per_call_limit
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
        checked_call = require_call_id(call_id)
        lang = require_language(language)
        destination = _require_destination(to)
        canonical = canonical_public_url(url)
        count = self._counts.get(checked_call, 0)
        if count >= self.per_call_limit:
            raise SmsRateLimitError(checked_call, self.per_call_limit)
        page = page_for_url(canonical)
        delivery = SmsDelivery(
            call_id=checked_call,
            to=destination,
            url=canonical,
            language=lang,
            page=page,
            body=SMS_TEMPLATES[lang].replace("{url}", canonical),
        )
        self._counts[checked_call] = count + 1
        self.sent.append(delivery)
        logger.info(
            "sms_link_recorded call_id=%s language=%s page=%s",
            delivery.call_id,
            delivery.language,
            delivery.page,
        )
        return delivery
