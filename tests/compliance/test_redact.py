"""Phone numbers and email addresses are redacted. Hashes and official dates stay."""

from __future__ import annotations

import logging

import pytest

from voice_ai.compliance.redact import get_logger, redact_pii

PHONE = "+1 555 555 0199"
DIGEST = "ab" * 32


def test_phone_and_email_are_redacted_and_official_figures_stay():
    raw = (
        f"Call {PHONE} or 06 12 34 56 78. "
        "Mail sailor@example.com. "
        f"Departure 2027-05-15, route 38747, crew 6, film 2026. "
        f"Hash {DIGEST}."
    )
    cleaned = redact_pii(raw)
    assert PHONE not in cleaned
    assert "06 12 34 56 78" not in cleaned
    assert "sailor@example.com" not in cleaned
    assert "2027-05-15" in cleaned
    assert "38747" in cleaned
    assert "2026" in cleaned
    assert DIGEST in cleaned
    assert "[redacted]" in cleaned


def test_redaction_filter_scrubs_log_arguments(caplog: pytest.LogCaptureFixture):
    caplog.set_level(logging.INFO, logger="voice_ai.compliance")
    logger = get_logger("voice_ai.compliance")
    logger.info("caller %s hash %s", PHONE, DIGEST)
    assert PHONE not in caplog.text
    assert "5555550199" not in caplog.text
    assert DIGEST in caplog.text
    assert "[redacted]" in caplog.text


def test_non_string_is_rejected():
    with pytest.raises(TypeError):
        redact_pii(None)  # type: ignore[arg-type]
