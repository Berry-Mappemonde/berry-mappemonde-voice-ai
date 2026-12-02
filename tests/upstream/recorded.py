"""Recorded Open-Meteo payloads. Tests load these files and do not fetch them."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = datetime(2026, 12, 2, 7, 30, tzinfo=UTC)
STAMP = "2026-12-02T07:30:00Z"
CYCLE = "2026-12-02T06:00:00Z"
LATITUDE = 14.625
LONGITUDE = -170.0


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))
