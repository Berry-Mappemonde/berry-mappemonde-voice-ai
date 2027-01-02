"""AI-transparency flags for Captain turns.

Wraps ``voice_ai.naviguide.ai_transparency`` so Gemini model sources are
recognized alongside the vendored ones. ``vendor/naviguide/ai_transparency.py``
is not modified. Nothing here performs network I/O.
"""
from __future__ import annotations

import re
from typing import Any

from voice_ai.naviguide.ai_transparency import (
    is_ai_generated_source as _vendor_is_ai_generated_source,
)

# Playback of the prewritten expedition film is narration, not a live model call.
_FROZEN_FILM_SOURCES = frozenset({
    "film",
    "narration",
    "film-narration",
    "frozen-film",
    "frozen-film-narration",
})
_FILM_WORD = re.compile(r"\bfilm\b", re.IGNORECASE)


def _is_frozen_film_narration(source: str | None) -> bool:
    """True for a frozen-film label or a film-provenance blurb.

    The integral-film fixture ``_source`` names the offline model that drafted
    the text. Replaying that snapshot on a call is not a new generation, so
    the blurb stays ``ai_generated=False`` even though it contains "Nemotron".
    """
    lowered = str(source or "").strip().lower()
    if not lowered or lowered.endswith("+local"):
        return False
    if lowered in _FROZEN_FILM_SOURCES:
        return True
    mentions_film = _FILM_WORD.search(lowered) is not None
    descriptive = " " in lowered or "narrat" in lowered or "frozen" in lowered
    return mentions_film and descriptive


_LIVE_SOURCES = frozenset({"azure", "nebius"})


def _is_gemini_source(source: str | None) -> bool:
    lowered = str(source or "").strip().lower()
    return lowered == "gemini" or lowered.startswith("gemini-")


def is_ai_generated_source(source: str | None) -> bool:
    """Vendored source check, plus ``gemini``, ``gemini-*``, ``azure`` and ``nebius``.

    Comparison is case-insensitive. A ``+local`` suffix and frozen film
    narration stay non-AI, matching the vendored rules for local fallbacks.
    """
    if _is_frozen_film_narration(source):
        return False
    lowered = str(source or "").strip().lower()
    if not lowered or lowered.endswith("+local"):
        return False
    if _is_gemini_source(lowered) or lowered in _LIVE_SOURCES:
        return True
    return _vendor_is_ai_generated_source(source)


def _spoken_text(payload: dict[str, Any]) -> str:
    if "text" in payload:
        raw = payload.get("text")
    else:
        raw = payload.get("answer")
    return raw.strip() if isinstance(raw, str) else ""


def _unwrap_engine(engine: str | None) -> str:
    eng = str(engine or "").strip()
    if eng.lower().startswith("cache:"):
        return eng.split(":", 1)[1].strip()
    return eng


def text_is_ai_generated(payload: dict[str, Any]) -> bool:
    """Whether a payload's spoken text came from a model, including Gemini.

    Same gates as the vendored helper: empty text and ``+local`` engines are
    not generated. Frozen film narration is not generated. Gemini is.
    """
    if not isinstance(payload, dict) or not _spoken_text(payload):
        return False
    engine = str(payload.get("engine") or "")
    source = str(payload.get("source") or "")
    if engine.endswith("+local") or source.endswith("+local"):
        return False
    if _is_frozen_film_narration(source) or _is_frozen_film_narration(engine):
        return False
    inner = _unwrap_engine(engine)
    if inner and inner != engine:
        return is_ai_generated_source(inner)
    if is_ai_generated_source(source or engine):
        return True
    if not source.strip() and not engine.strip():
        return is_ai_generated_source(payload.get("model"))
    return False


def _model_name(payload: dict[str, Any]) -> str:
    explicit = str(payload.get("model") or "").strip()
    source = str(payload.get("source") or "").strip()
    inner = _unwrap_engine(payload.get("engine"))
    if explicit and (is_ai_generated_source(explicit) or source.lower() in _LIVE_SOURCES):
        return explicit
    # OpenRouter keeps its own id (gpt-4o-mini), the same way NIM keeps gpt-oss.
    if explicit and (
        source.lower() == "openrouter" or inner.lower() == "openrouter"
    ):
        return explicit
    if inner and is_ai_generated_source(inner):
        return inner
    if source:
        return source
    return inner or source


def transparency_fields(source: str | None, engine: str | None = None) -> dict[str, Any]:
    """Vendored transparency fields, with Gemini recognized as a model source."""
    payload = {"source": source, "engine": engine, "text": "x"}
    if not text_is_ai_generated(payload):
        return {"ai_generated": False}
    model = _model_name(payload)
    return {"ai_generated": True, "ai_model": model, "model": model}


def _source_label(turn: dict[str, Any]) -> str | None:
    source = str(turn.get("source") or "").strip()
    if source:
        return source
    engine = str(turn.get("engine") or "").strip()
    if engine.lower().startswith("cache:"):
        inner = engine.split(":", 1)[1].strip()
        return inner or engine or None
    if engine:
        return engine
    model = str(turn.get("model") or "").strip()
    return model or None


def _classification_payload(turn: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "source": turn.get("source"),
        "engine": turn.get("engine"),
        "model": turn.get("model"),
    }
    if "text" in turn:
        payload["text"] = turn.get("text")
    elif "answer" in turn:
        payload["answer"] = turn.get("answer")
    elif "content" in turn:
        payload["text"] = turn.get("content")
    else:
        payload["text"] = "x"
    return payload


def attach_ai_transparency(turn: dict[str, Any] | None) -> dict[str, Any]:
    """Return a copy of a Captain turn with standard AI-transparency log fields.

    Sets ``ai_generated``, ``ai_source``, and ``ai_model``. The input dict is
    not modified. ``ai_model`` is ``None`` when the turn is not model output
    (rules, budget, or frozen film narration).
    """
    if not isinstance(turn, dict):
        return {}
    out = dict(turn)
    payload = _classification_payload(turn)
    generated = text_is_ai_generated(payload)
    out["ai_generated"] = generated
    out["ai_source"] = _source_label(turn)
    out["ai_model"] = _model_name(payload) if generated else None
    return out
