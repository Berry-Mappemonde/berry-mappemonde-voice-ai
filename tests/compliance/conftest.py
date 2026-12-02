"""Offline fixtures for the VA-27 compliance pack. No network."""

from __future__ import annotations

import pytest

PHONE = "+1 555 555 0199"
SALT = "test-salt-value"


@pytest.fixture
def phone() -> str:
    return PHONE


@pytest.fixture
def salt() -> str:
    return SALT
