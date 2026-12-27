"""Allowlisted public SMS links, templates, and the per-call budget."""

import inspect
import logging
import re
from pathlib import Path

import pytest

from voice_ai.actions import (
    ALLOWLISTED_URLS,
    DEFAULT_SMS_PER_CALL,
    PUBLIC_HOME,
    PUBLIC_PAGES,
    SMS_TEMPLATES,
    MockSmsSender,
    SmsDestinationRejected,
    SmsLinkSender,
    SmsRateLimitError,
    SmsUrlRejected,
    allowlisted_url,
    canonical_public_url,
    page_for_url,
    render_sms,
)

_ACTIONS = Path(__file__).resolve().parents[2] / "voice_ai" / "actions"
_DEST = "+15555550100"
_OTHER = "+15555550101"


def test_public_pages_cover_info_membership_and_project():
    assert set(PUBLIC_PAGES) == {"info", "membership", "project"}
    for page, localized in PUBLIC_PAGES.items():
        assert set(localized) == {"en", "fr"}
        for language, url in localized.items():
            assert url == allowlisted_url(page, language)
            assert url in ALLOWLISTED_URLS
            assert canonical_public_url(url) == url
            assert page_for_url(url) == page
            assert url.startswith("https://www.berrymappemonde.org/")
            assert "?" not in url
            assert not any(char.isdigit() for char in url)
    assert PUBLIC_HOME in ALLOWLISTED_URLS
    assert page_for_url(PUBLIC_HOME) == "info"
    assert page_for_url("https://www.berrymappemonde.org") == "info"


@pytest.mark.parametrize(
    ("page", "language", "path"),
    [
        ("info", "en", "/en/"),
        ("info", "fr", "/fr/"),
        ("membership", "en", "/en/association/"),
        ("membership", "fr", "/fr/association/"),
        ("project", "en", "/en/expedition/"),
        ("project", "fr", "/fr/expedition/"),
    ],
)
def test_allowlisted_pages_send(page: str, language: str, path: str):
    sender = MockSmsSender()
    url = allowlisted_url(page, language)
    assert url.endswith(path)
    delivery = sender.send_link(call_id="call-1", to=_DEST, url=url, language=language)
    assert delivery.page == page
    assert delivery.url == url
    assert delivery.language == language
    assert delivery.body == render_sms(url, language)
    assert delivery.body == SMS_TEMPLATES[language].replace("{url}", url)
    assert url in delivery.body
    assert _DEST not in delivery.body
    assert _DEST not in repr(delivery)
    assert sender.sent == [delivery]


def test_uppercase_host_and_missing_slash_canonicalize():
    raw = "HTTPS://WWW.BERRYMAPPEMONDE.ORG/EN/Expedition"
    canonical = "https://www.berrymappemonde.org/en/expedition/"
    assert canonical_public_url(raw) == canonical
    sender = MockSmsSender()
    delivery = sender.send_link(call_id="call-1", to=_DEST, url=raw, language="en-US")
    assert delivery.url == canonical
    assert delivery.page == "project"
    assert delivery.language == "en"
    assert delivery.body.startswith("Captain speaking.")


@pytest.mark.parametrize(
    "url",
    [
        "http://www.berrymappemonde.org/en/",
        "https://berrymappemonde.org/en/",
        "https://www.berrymappemonde.org.evil/en/",
        "https://user:secret@www.berrymappemonde.org/en/",
        "https://www.berrymappemonde.org:443/en/",
        "https://www.berrymappemonde.org/en/?utm=sms",
        "https://www.berrymappemonde.org/en/#top",
        "https://www.berrymappemonde.org/en/faq/",
        "https://www.berrymappemonde.org/en/association/extra/",
        "https://www.berrymappemonde.org/en/association/../expedition/",
        "https://www.berrymappemonde.org/en/%2e%2e/secret/",
        "https://www.berrymappemonde.org/donate/",
        "https://www.paypal.com/checkout",
        "https://pay.example/card",
        "javascript:alert(1)",
        "https://example.com/en/",
        "",
        "   ",
    ],
)
def test_non_allowlisted_urls_are_rejected(url: str):
    sender = MockSmsSender(per_call_limit=1)
    with pytest.raises(SmsUrlRejected):
        sender.send_link(call_id="call-1", to=_DEST, url=url, language="en")
    assert sender.sent == []
    # A rejected URL does not consume the per-call budget.
    delivery = sender.send_link(
        call_id="call-1",
        to=_DEST,
        url=allowlisted_url("info", "fr"),
        language="fr",
    )
    assert delivery.page == "info"
    assert len(sender.sent) == 1


def test_default_budget_allows_three_messages_per_call():
    sender = MockSmsSender()
    url = allowlisted_url("project", "en")
    for _ in range(DEFAULT_SMS_PER_CALL):
        sender.send_link(call_id="call-1", to=_DEST, url=url, language="en")
    with pytest.raises(SmsRateLimitError) as caught:
        sender.send_link(call_id="call-1", to=_DEST, url=url, language="en")
    assert caught.value.limit == DEFAULT_SMS_PER_CALL
    assert len(sender.sent) == DEFAULT_SMS_PER_CALL
    assert _DEST not in str(caught.value)


def test_per_call_rate_limit_is_independent_per_call():
    sender = MockSmsSender(per_call_limit=2)
    url = allowlisted_url("membership", "en")
    first = sender.send_link(call_id="call-1", to=_DEST, url=url, language="en")
    second = sender.send_link(call_id="call-1", to=_DEST, url=url, language="fr")
    assert first.body != second.body
    with pytest.raises(SmsRateLimitError) as caught:
        sender.send_link(call_id="call-1", to=_DEST, url=url, language="en")
    assert caught.value.call_id == "call-1"
    assert caught.value.limit == 2
    assert _DEST not in str(caught.value)
    other = sender.send_link(
        call_id="call-2",
        to=_OTHER,
        url=allowlisted_url("project", "fr"),
        language="fr_FR",
    )
    assert [item.call_id for item in sender.sent] == ["call-1", "call-1", "call-2"]
    assert other.page == "project"
    assert DEFAULT_SMS_PER_CALL == 3


def test_sms_log_omits_the_destination(caplog: pytest.LogCaptureFixture):
    sender = MockSmsSender()
    with caplog.at_level(logging.INFO, logger="voice_ai.actions.sms"):
        sender.send_link(
            call_id="call-1",
            to=_DEST,
            url=allowlisted_url("info", "en"),
            language="en",
        )
    assert _DEST not in caplog.text
    assert "page=info" in caplog.text
    assert "call_id=call-1" in caplog.text


def test_bad_destination_does_not_send_or_consume_budget():
    sender = MockSmsSender(per_call_limit=1)
    for destination in ("15555550100", "not-a-phone", "+0123", "++15555550100"):
        with pytest.raises(SmsDestinationRejected):
            sender.send_link(
                call_id="call-1",
                to=destination,
                url=allowlisted_url("info", "en"),
                language="en",
            )
    assert sender.sent == []
    sender.send_link(
        call_id="call-1",
        to=_DEST,
        url=allowlisted_url("info", "en"),
        language="en",
    )
    assert len(sender.sent) == 1


def test_sms_api_does_not_accept_payment_fields():
    params = set(inspect.signature(MockSmsSender.send_link).parameters)
    assert params == {"self", "call_id", "to", "url", "language"}
    forbidden = {"card", "cvv", "cvc", "pan", "paypal", "amount", "expiry", "iban"}
    assert params.isdisjoint(forbidden)
    assert isinstance(MockSmsSender(), SmsLinkSender)


def test_templates_are_english_and_french_and_have_no_digits():
    assert set(SMS_TEMPLATES) == {"en", "fr"}
    assert "Captain" in SMS_TEMPLATES["en"]
    assert "capitaine" in SMS_TEMPLATES["fr"]
    for template in SMS_TEMPLATES.values():
        assert template.count("{url}") == 1
        assert not any(char.isdigit() for char in template)


def test_actions_package_network_is_only_twilio_and_brevo():
    """Texts go to Twilio and callback notes to Brevo. The rest stays offline."""
    banned = (
        "import requests",
        "import twilio",
        "import socket",
        "urllib.request",
        "http.client",
        "urlopen(",
    )
    seen = False
    hosts: set[str] = set()
    for path in _ACTIONS.rglob("*.py"):
        seen = True
        text = path.read_text(encoding="utf-8")
        for token in banned:
            assert token not in text, f"{token} appears in {path.name}"
        if path.name not in ("sms.py", "callback_notes.py"):
            assert "import httpx" not in text, path.name
        hosts.update(re.findall(r"https://([A-Za-z0-9.-]+)", text))
    assert seen
    sms = (_ACTIONS / "sms.py").read_text(encoding="utf-8")
    assert "import httpx" in sms
    assert hosts == {"www.berrymappemonde.org", "api.twilio.com", "api.brevo.com"}


def test_forget_deletes_one_callers_texts_only():
    sender = MockSmsSender(per_call_limit=1)

    def send(call_id: str, to: str):
        return sender.send_link(
            call_id=call_id, to=to, url=allowlisted_url("info", "en"), language="en"
        )

    send("call-earlier", _DEST)
    send("call-now", _DEST)
    kept = send("call-other", _OTHER)
    sender.forget(call_id="call-now", to=_DEST)
    assert sender.sent == [kept]
    assert "call-now" not in sender._counts
    sender.forget(call_id="call-other", to=None)
    assert sender.sent == []
