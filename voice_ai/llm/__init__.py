"""Tiered LLM routing: Azure then Nebius for callers, Gemini and NVIDIA NIM for development.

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
    UnavailableProvider,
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
    "UnavailableProvider",
    "build_llm_from_env",
    "outer_timeout_seconds",
    "parse_chain",
]
