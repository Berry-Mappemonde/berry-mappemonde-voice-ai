"""Inbound voice allowlist and the outbound-dialing invariant."""

from __future__ import annotations

import pytest

from voice_ai.cost_guard.errors import GeoPolicyError
from voice_ai.cost_guard.geo import (
    BASE_INBOUND_ALLOWLIST,
    EU_MEMBER_ISO2,
    US_ISO2,
    GeoPolicyValidator,
)

_EXPECTED = frozenset(
    {
        "AT",
        "BE",
        "BG",
        "CY",
        "CZ",
        "DE",
        "DK",
        "EE",
        "ES",
        "FI",
        "FR",
        "GR",
        "HR",
        "HU",
        "IE",
        "IT",
        "LT",
        "LU",
        "LV",
        "MT",
        "NL",
        "PL",
        "PT",
        "RO",
        "SE",
        "SI",
        "SK",
        "US",
    }
)


def test_builtin_allowlist_is_us_plus_eu_member_codes() -> None:
    assert US_ISO2 == "US"
    assert len(EU_MEMBER_ISO2) == 27
    assert "US" not in EU_MEMBER_ISO2
    assert BASE_INBOUND_ALLOWLIST == _EXPECTED
    validator = GeoPolicyValidator()
    assert validator.allowlist == _EXPECTED
    for code in ("US", "FR", "DE"):
        assert validator.permits_inbound(code) is True
        assert validator.require_inbound(code.lower()) == code
    for code in ("JP", "GB", "NO", "CH", "BR"):
        assert validator.permits_inbound(code) is False
    assert validator.permits_inbound("usa") is False
    assert validator.permits_inbound("") is False
    with pytest.raises(GeoPolicyError):
        validator.require_inbound("JP")


def test_voice_inbound_subset_is_accepted() -> None:
    policy = GeoPolicyValidator().validate(
        {
            "channel": "VOICE",
            "inbound_countries": ["us", "fr", "de"],
            "allow_outbound_dialing": False,
        }
    )
    assert policy.channel == "voice"
    assert policy.inbound_countries == frozenset({"US", "FR", "DE"})
    assert policy.allow_outbound_dialing is False


def test_empty_config_stays_voice_only_and_inbound() -> None:
    policy = GeoPolicyValidator().validate({})
    assert policy.allow_outbound_dialing is False
    assert policy.channel == "voice"
    assert policy.inbound_countries == frozenset()


@pytest.mark.parametrize("flag", [False, "false", "0", "no", "off", 0])
def test_explicit_false_outbound_flag_is_accepted(flag: object) -> None:
    policy = GeoPolicyValidator().validate(
        {"allow_outbound_dialing": flag, "inbound_countries": ["FR"]}
    )
    assert policy.allow_outbound_dialing is False


@pytest.mark.parametrize("flag", [True, "true", "1", "yes", "on", 1, "maybe", 2])
def test_outbound_dialing_is_rejected(flag: object) -> None:
    with pytest.raises(GeoPolicyError, match="allow_outbound_dialing"):
        GeoPolicyValidator().validate(
            {"allow_outbound_dialing": flag, "inbound_countries": ["US", "FR"]}
        )


def test_non_voice_channel_is_rejected() -> None:
    with pytest.raises(GeoPolicyError, match="voice-only"):
        GeoPolicyValidator().validate({"channel": "sms", "allow_outbound_dialing": False})


def test_country_outside_the_allowlist_is_rejected() -> None:
    with pytest.raises(GeoPolicyError, match="allowlist"):
        GeoPolicyValidator().validate({"inbound_countries": ["US", "JP"]})


def test_extra_allowlist_adds_a_code_and_keeps_the_builtin_set() -> None:
    validator = GeoPolicyValidator(extra_allowlist=["jp"])
    assert "JP" in validator.allowlist
    assert "FR" in validator.allowlist
    policy = validator.validate({"inbound_countries": ["JP", "FR"], "allow_outbound_dialing": "no"})
    assert policy.inbound_countries == frozenset({"JP", "FR"})
    assert validator.require_inbound("jp") == "JP"


def test_unknown_field_is_rejected() -> None:
    with pytest.raises(GeoPolicyError, match="unknown"):
        GeoPolicyValidator().validate(
            {"allow_outbound_dialing": False, "outbound_countries": ["US"]}
        )


def test_inbound_countries_must_be_a_list() -> None:
    with pytest.raises(GeoPolicyError):
        GeoPolicyValidator().validate({"inbound_countries": "US"})


def test_bad_extra_code_is_rejected() -> None:
    with pytest.raises(GeoPolicyError):
        GeoPolicyValidator(extra_allowlist=["JPN"])
    with pytest.raises(GeoPolicyError):
        GeoPolicyValidator(extra_allowlist="JP")


def test_from_env_parses_extra_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VOICE_AI_GEO_ALLOWLIST", " jp, DE ")
    validator = GeoPolicyValidator.from_env()
    assert validator.permits_inbound("JP") is True
    assert validator.permits_inbound("DE") is True
    monkeypatch.setenv("VOICE_AI_GEO_ALLOWLIST", "")
    assert GeoPolicyValidator.from_env().permits_inbound("JP") is False
