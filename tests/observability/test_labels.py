"""PII label keys and values are rejected and are not echoed."""

from __future__ import annotations

import pytest

from voice_ai.observability.labels import (
    ALLOWED_LABEL_KEYS,
    ALLOWED_LABEL_VALUES,
    FORBIDDEN_LABEL_KEYS,
    LabelRejected,
    validate_labels,
)
from voice_ai.observability.registry import MetricsRegistry


def test_allowlist_and_forbidden_keys_stay_disjoint() -> None:
    assert FORBIDDEN_LABEL_KEYS.isdisjoint(ALLOWED_LABEL_KEYS)
    for key, values in ALLOWED_LABEL_VALUES.items():
        assert values
        for value in values:
            assert validate_labels({key: value}) == ((key, value),)


def test_labels_are_sorted_and_empty_is_allowed() -> None:
    assert validate_labels(None) == ()
    assert validate_labels({}) == ()
    assert validate_labels({"reason": "money", "language": "en"}) == (
        ("language", "en"),
        ("reason", "money"),
    )


@pytest.mark.parametrize(
    ("labels", "reason"),
    [
        ({"language": "+10000000"}, "phone"),
        ({"language": "+15555550100"}, "phone"),
        ({"language": "+1 555 0100"}, "phone"),
        ({"language": "+33"}, "phone"),
        ({"language": "1234567"}, "phone"),
        ({"language": "12345678"}, "phone"),
        ({"language": "12 34 56 78"}, "phone"),
        ({"language": "12-34-567"}, "phone"),
        ({"language": "sailor@example.com"}, "email"),
        ({"language": "a@b.co"}, "email"),
        ({"a@b": "en"}, "email"),
        ({"email": "en"}, "label_key"),
        ({"phone": "en"}, "label_key"),
        ({"caller_id": "en"}, "label_key"),
        ({"msisdn": "en"}, "label_key"),
        ({"account_sid": "en"}, "label_key"),
        ({"token": "en"}, "label_key"),
        ({"secret": "en"}, "label_key"),
        ({"route": "en"}, "label_key"),
        ({"note": "en"}, "label_key"),
        ({"Language": "en"}, "label_key"),
        ({"language": "de"}, "label_value"),
        ({"language": "123456"}, "label_value"),
        ({"language": ""}, "label_value"),
        ({"reason": "paypal"}, "label_value"),
    ],
)
def test_phone_email_and_unknown_keys_are_rejected(labels: dict[str, str], reason: str) -> None:
    registry = MetricsRegistry()
    registry.inc("captain_barge_in_total")
    payload = " ".join((*labels.keys(), *labels.values()))
    with pytest.raises(LabelRejected) as caught:
        registry.inc("captain_barge_in_total", labels=labels)
    assert caught.value.reason == reason
    assert str(caught.value) == f"metric label rejected: {reason}"
    assert payload not in str(caught.value)
    for piece in (*labels.keys(), *labels.values()):
        if piece:
            assert piece not in str(caught.value)
    assert registry.value("captain_barge_in_total") == 1


def test_non_strings_are_rejected_without_echoing_the_value() -> None:
    registry = MetricsRegistry()
    phone = 1234567
    with pytest.raises(TypeError) as caught:
        registry.inc("captain_barge_in_total", labels={"language": phone})  # type: ignore[dict-item]
    assert str(phone) not in str(caught.value)
    with pytest.raises(TypeError):
        validate_labels("en")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        validate_labels([("language", "en")])  # type: ignore[arg-type]


def test_a_bad_label_beside_a_good_one_rejects_the_series() -> None:
    registry = MetricsRegistry()
    with pytest.raises(LabelRejected) as caught:
        registry.inc(
            "captain_barge_in_total",
            labels={"language": "en", "phone": "en"},
        )
    assert caught.value.reason == "label_key"
    assert registry.value("captain_barge_in_total") == 0
