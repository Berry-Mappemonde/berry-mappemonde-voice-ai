"""Smoke test: the package imports with no sys.path modification."""

from importlib.resources import files

import voice_ai
import voice_ai.app
import voice_ai.harness
import voice_ai.naviguide
import voice_ai.naviguide_ext
import voice_ai.persona
import voice_ai.worker
from voice_ai.naviguide import filter_numbers, transparency_fields, wrap_lon


def test_package_imports():
    assert voice_ai.__version__ == "0.0.0"
    for module in (
        voice_ai.app,
        voice_ai.worker,
        voice_ai.harness,
        voice_ai.persona,
        voice_ai.naviguide_ext,
        voice_ai.naviguide,
    ):
        assert module.__name__.startswith("voice_ai.")
    assert voice_ai.naviguide.__file__.endswith("vendor/naviguide/__init__.py")
    assert callable(wrap_lon)
    assert callable(filter_numbers)
    assert callable(transparency_fields)


def test_naviguide_mit_license_is_packaged():
    license_file = files("voice_ai.naviguide").joinpath("LICENSE-NAVIGUIDE-MIT")
    text = license_file.read_text(encoding="utf-8")
    assert text.startswith("MIT License")
    assert "Copyright (c) 2026 Berry-Mappemonde" in text
