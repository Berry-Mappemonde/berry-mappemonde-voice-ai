"""Errors for the cost guard.

Messages name the failing rule. They do not include token values, signatures,
caller numbers, or raw callback fields.
"""

from __future__ import annotations


class CostGuardError(Exception):
    """Base error for the cost guard."""


class CostGuardConfigError(CostGuardError):
    """The cap or another setting is missing or not usable."""


class CostGuardStateError(CostGuardError):
    """The kill-switch record cannot be read or written safely."""


class UsagePayloadError(CostGuardError):
    """A signed usage callback is not a price total this guard can apply."""


class TwiMLError(CostGuardError):
    """The unavailable document is missing or not safe to return."""


class GeoPolicyError(CostGuardError):
    """The geo policy leaves the voice-only inbound allowlist."""
