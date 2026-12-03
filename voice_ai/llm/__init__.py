"""Tiered LLM routing: Gemini first, OpenAI-compatible (NVIDIA NIM) fallback.

``build_llm_from_env`` is the entry point for the live app. See
``docs/DEPLOYMENT.md`` for ``LLM_CHAIN`` and the related settings.
"""

from voice_ai.llm.config import (
    ChainConfigError,
    ChainEntry,
    build_llm_from_env,
    outer_timeout_seconds,
    parse_chain,
)
from voice_ai.llm.openai_compat import OpenAICompatProvider
from voice_ai.llm.router import (
    CircuitBreaker,
    ProviderUnavailable,
    RoutedStream,
    RouteSlot,
    TieredRouter,
)

__all__ = [
    "ChainConfigError",
    "ChainEntry",
    "CircuitBreaker",
    "OpenAICompatProvider",
    "ProviderUnavailable",
    "RouteSlot",
    "RoutedStream",
    "TieredRouter",
    "build_llm_from_env",
    "outer_timeout_seconds",
    "parse_chain",
]
