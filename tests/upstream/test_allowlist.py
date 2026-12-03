"""Host allowlist and the explicit expedition denylist."""

from __future__ import annotations

import pytest

from voice_ai.upstream.allowlist import (
    ALLOWED_PATHS,
    FORBIDDEN_HOSTS,
    FORECAST_ENDPOINT,
    MARINE_ENDPOINT,
    UpstreamViolation,
    assert_allowed_url,
    text_mentions_denied_host,
)

_DENIED_URLS = (
    "https://naviguide.fr/voyage/official/film",
    "https://escales.naviguide.fr/voyage",
    "https://blueintelligence.online/api",
    "https://www.naviguide.fr/voyage",
    "http://naviguide.fr/voyage",
    "https://user:secret@naviguide.fr/voyage",
    "https://NAVIGUIDE.FR/voyage",
    "https://marine-api.open-meteo.com/v1/marine?next=https://naviguide.fr/x",
)


def test_allowlist_is_only_the_two_public_open_meteo_gets() -> None:
    assert ALLOWED_PATHS == {
        "marine-api.open-meteo.com": "/v1/marine",
        "api.open-meteo.com": "/v1/forecast",
    }
    assert_allowed_url("GET", MARINE_ENDPOINT)
    assert_allowed_url("GET", FORECAST_ENDPOINT + "?latitude=1&longitude=2")
    assert_allowed_url("GET", MARINE_ENDPOINT + "/")


def test_denylist_is_explicit() -> None:
    assert FORBIDDEN_HOSTS == (
        "naviguide.fr",
        "escales.naviguide.fr",
        "blueintelligence.online",
    )


@pytest.mark.parametrize("url", _DENIED_URLS)
def test_denied_hosts_are_refused_without_echoing_the_url(url: str) -> None:
    with pytest.raises(UpstreamViolation) as caught:
        assert_allowed_url("GET", url)
    assert caught.value.code == "denied"
    message = str(caught.value).lower()
    assert message == "upstream request refused"
    assert "naviguide" not in message
    assert "blueintelligence" not in message
    assert url.lower() not in message


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/v1/marine",
        "https://open-meteo.com/v1/forecast",
        "https://customer-api.open-meteo.com/v1/forecast",
        "https://api.open-meteo.com.evil.example/v1/forecast",
        "https://notnaviguide.fr/v1/marine",
        "http://marine-api.open-meteo.com/v1/marine",
        "https://user:secret@marine-api.open-meteo.com/v1/marine",
        "https://marine-api.open-meteo.com:443/v1/marine",
        "https://marine-api.open-meteo.com/v1/marine/extra",
        "https://marine-api.open-meteo.com/v1/forecast",
        "https://api.open-meteo.com/v1/marine",
        "https://1.2.3.4/v1/marine",
        "https://marine-api.open-meteo.com/v1/marine#frag",
        "https://marine-api.open-meteo.com/v1/marine extra",
    ],
)
def test_anything_outside_the_allowlist_is_refused(url: str) -> None:
    with pytest.raises(UpstreamViolation) as caught:
        assert_allowed_url("GET", url)
    assert caught.value.code == "not_allowlisted"
    assert "http" not in str(caught.value).lower()


def test_post_is_refused_even_on_an_allowlisted_url() -> None:
    with pytest.raises(UpstreamViolation) as caught:
        assert_allowed_url("POST", MARINE_ENDPOINT)
    assert caught.value.code == "not_allowlisted"


def test_lookalike_prefix_is_not_treated_as_the_denied_suffix() -> None:
    assert text_mentions_denied_host("notnaviguide.fr") is False
    assert text_mentions_denied_host("see naviguide.fr") is True
    assert text_mentions_denied_host("https://api.open-meteo.com/v1/forecast") is False
