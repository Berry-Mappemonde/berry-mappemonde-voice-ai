"""Voice-only inbound geo-permission checks.

The built-in allowlist is ``US`` plus the ISO-2 codes of the 27 EU member
states. ``VOICE_AI_GEO_ALLOWLIST`` adds further ISO-2 codes. It does not
remove the built-in set. Any configuration that enables outbound dialing
is rejected.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from voice_ai.cost_guard.config import GEO_ALLOWLIST_ENV
from voice_ai.cost_guard.errors import GeoPolicyError

US_ISO2 = "US"
EU_MEMBER_ISO2 = frozenset(
    {
        "AT",
        "BE",
        "BG",
        "HR",
        "CY",
        "CZ",
        "DK",
        "EE",
        "FI",
        "FR",
        "DE",
        "GR",
        "HU",
        "IE",
        "IT",
        "LV",
        "LT",
        "LU",
        "MT",
        "NL",
        "PL",
        "PT",
        "RO",
        "SK",
        "SI",
        "ES",
        "SE",
    }
)
BASE_INBOUND_ALLOWLIST = frozenset({US_ISO2}) | EU_MEMBER_ISO2
_ALLOWED_FIELDS = frozenset({"allow_outbound_dialing", "inbound_countries", "channel"})
_ISO2_RE = re.compile(r"[A-Z]{2}")
_FALSE_TOKENS = frozenset({"false", "0", "no", "off"})
_TRUE_TOKENS = frozenset({"true", "1", "yes", "on"})


@dataclass(frozen=True)
class GeoPolicy:
    """A configuration that passed the voice-only inbound checks."""

    channel: str
    inbound_countries: frozenset[str]
    allow_outbound_dialing: bool


class GeoPolicyValidator:
    """Enforce the inbound allowlist and ``allow_outbound_dialing=False``."""

    def __init__(self, extra_allowlist: Iterable[str] = ()) -> None:
        if isinstance(extra_allowlist, str):
            raise GeoPolicyError("extra allowlist must be a list of ISO-2 codes")
        self.extra_allowlist = _normalize_many(extra_allowlist)
        self.allowlist = BASE_INBOUND_ALLOWLIST | self.extra_allowlist

    @classmethod
    def from_env(cls) -> GeoPolicyValidator:
        """Read extra ISO-2 codes from ``VOICE_AI_GEO_ALLOWLIST``."""
        raw = os.environ.get(GEO_ALLOWLIST_ENV, "")
        parts = [part.strip() for part in raw.split(",") if part.strip()]
        return cls(extra_allowlist=parts)

    def validate(self, config: Mapping[str, object]) -> GeoPolicy:
        """Accept a voice-only inbound config inside the allowlist.

        ``allow_outbound_dialing`` must be false. Unknown fields are rejected
        so an outbound flag cannot hide under another name.
        """
        if not isinstance(config, Mapping):
            raise GeoPolicyError("geo policy must be a mapping")
        unknown = [key for key in config if key not in _ALLOWED_FIELDS]
        if unknown:
            raise GeoPolicyError("unknown geo policy field")
        if _outbound_enabled(config.get("allow_outbound_dialing", False)):
            raise GeoPolicyError("allow_outbound_dialing must be false")
        channel = config.get("channel", "voice")
        if not isinstance(channel, str) or channel.strip().lower() != "voice":
            raise GeoPolicyError("geo policy is voice-only")
        countries = _country_list(config.get("inbound_countries"))
        outside = sorted(countries - self.allowlist)
        if outside:
            raise GeoPolicyError("inbound country is outside the allowlist")
        return GeoPolicy(
            channel="voice",
            inbound_countries=countries,
            allow_outbound_dialing=False,
        )

    def permits_inbound(self, iso2: str) -> bool:
        """True when ``iso2`` is on the voice inbound allowlist."""
        try:
            code = normalize_iso2(iso2)
        except GeoPolicyError:
            return False
        return code in self.allowlist

    def require_inbound(self, iso2: str) -> str:
        """Return the normalized code, or raise when it is not allowed."""
        try:
            code = normalize_iso2(iso2)
        except GeoPolicyError as exc:
            raise GeoPolicyError("inbound voice is not permitted") from exc
        if code not in self.allowlist:
            raise GeoPolicyError("inbound voice is not permitted")
        return code


def normalize_iso2(value: object) -> str:
    """Return an uppercase ISO-2 code, or raise."""
    if not isinstance(value, str):
        raise GeoPolicyError("country code must be an ISO-2 code")
    code = value.strip().upper()
    if not _ISO2_RE.fullmatch(code):
        raise GeoPolicyError("country code must be an ISO-2 code")
    return code


def _normalize_many(values: Iterable[str]) -> frozenset[str]:
    return frozenset(normalize_iso2(item) for item in values)


def _country_list(raw: object) -> frozenset[str]:
    if raw is None:
        return frozenset()
    if isinstance(raw, str) or not isinstance(raw, Sequence):
        raise GeoPolicyError("inbound_countries must be a list of ISO-2 codes")
    return _normalize_many(raw)


def _outbound_enabled(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if type(value) is int and value in (0, 1):
        return value == 1
    if isinstance(value, str):
        token = value.strip().lower()
        if token in _FALSE_TOKENS:
            return False
        if token in _TRUE_TOKENS:
            return True
    raise GeoPolicyError("allow_outbound_dialing must be false")
