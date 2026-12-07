"""Let the combined suite import two ``test_guard.py`` modules.

``tests/persona/test_guard.py`` and ``tests/naviguide_ext/test_guard.py`` share a
basename. Pytest's default import mode loads both as ``test_guard`` and stops.
This directory is collected before those two, so the rest of the session
imports each file under its own module name.
"""

from __future__ import annotations

import pytest


def pytest_configure(config: pytest.Config) -> None:
    config.option.importmode = "importlib"
