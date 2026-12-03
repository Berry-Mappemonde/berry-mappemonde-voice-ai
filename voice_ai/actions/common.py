"""Shared checks for call actions.

Call identifiers and language tags are validated here so a pasted phone
number or card fragment cannot be echoed back in an error.
"""

from __future__ import annotations

import re

from voice_ai.persona.prompts import normalize_language

_CALL_ID = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:-]{0,63}\Z")
_LANGUAGE = re.compile(r"\A[A-Za-z][A-Za-z_-]{0,15}\Z")


def require_call_id(call_id: object) -> str:
    """Return ``call_id`` when it is a short token with no spaces."""
    if not isinstance(call_id, str) or _CALL_ID.fullmatch(call_id) is None:
        raise ValueError("call_id must be a short token without spaces")
    return call_id


def require_language(language: object) -> str:
    """Return ``en`` or ``fr``. The error text does not echo ``language``."""
    if not isinstance(language, str) or _LANGUAGE.fullmatch(language) is None:
        raise ValueError("unsupported language")
    try:
        return normalize_language(language)
    except ValueError:
        raise ValueError("unsupported language") from None
