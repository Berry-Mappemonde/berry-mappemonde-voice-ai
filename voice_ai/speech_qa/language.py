"""Language tags for the speech-quality tools.

Only English and French are spoken by the Captain. Tags such as ``en-US``
and ``fr_FR`` collapse to ``en`` and ``fr``.
"""

from __future__ import annotations


def normalize_lang(language: object) -> str:
    """Return ``en`` or ``fr``.

    Raises ``TypeError`` when ``language`` is not a string and ``ValueError``
    when the tag is neither English nor French.
    """

    if not isinstance(language, str):
        raise TypeError("language must be a str")
    token = language.strip().lower().replace("_", "-")
    if token.startswith("en"):
        return "en"
    if token.startswith("fr"):
        return "fr"
    raise ValueError(f"unsupported language: {language!r}")


def soft_lang(language: object) -> str | None:
    """Return ``en`` or ``fr`` when ``language`` is one of those tags, else ``None``."""

    try:
        return normalize_lang(language)
    except (TypeError, ValueError):
        return None
