"""English and French tags for keypad prompts.

Normalization accepts ``en-US`` and ``fr_FR``. The error text never echoes
the caller's original tag, so a digit sequence passed as a language cannot
land in a traceback.
"""

from __future__ import annotations


def normalize_language(language: str) -> str:
    """Return ``en`` or ``fr``."""
    if not isinstance(language, str):
        raise TypeError("language must be a string")
    token = language.strip().lower().replace("_", "-")
    if token.startswith("en"):
        return "en"
    if token.startswith("fr"):
        return "fr"
    raise ValueError("unsupported language")
