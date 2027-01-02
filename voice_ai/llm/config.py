"""Build the live LLM provider from the environment.

``LLM_CHAIN`` is a comma-separated, ordered list of ``kind:model`` entries,
for example ``azure:<deployment>,nebius:<model-id>``. ``azure`` and ``nebius``
serve real callers; ``gemini`` (model optional; ``GEMINI_MODEL`` when omitted)
and ``nim`` are for development. A model is required for every other kind. When ``LLM_CHAIN`` is unset, or nothing beyond one Gemini entry
survives validation, the result is a plain ``GeminiLLMProvider``: the same
behaviour as before the router existed.

Configuration problems never raise. They are collected into one warning. A
development chain then falls back to Gemini only. A chain that names a live
provider never does: development entries in it are skipped, and with no usable
live provider every answer is the Captain's safe reply. Nebius models must be in
``NEBIUS_MODELS``.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from voice_ai.app.llm import (
    DEFAULT_GEMINI_MODEL,
    GeminiLLMProvider,
    LLMConfigurationError,
    LLMProvider,
)
from voice_ai.app.signatures import install_secret_redaction
from voice_ai.llm.openai_compat import (
    DEFAULT_NIM_BASE_URL,
    NIM_BASE_URL_ENV,
    NVIDIA_API_KEY_ENV,
    OpenAICompatProvider,
)
from voice_ai.llm.router import (
    DEFAULT_FIRST_TOKEN_TIMEOUT_S,
    RouteSlot,
    TieredRouter,
    UnavailableProvider,
)

logger = logging.getLogger(__name__)
install_secret_redaction(logger)

LLM_CHAIN_ENV = "LLM_CHAIN"
AZURE_BASE_URL_ENV = "AZURE_BASE_URL"
FIRST_TOKEN_TIMEOUT_ENV = "LLM_FIRST_TOKEN_TIMEOUT_S"
NIM_EXTRA_BODY_ENV = "NIM_EXTRA_BODY"

MAX_FIRST_TOKEN_TIMEOUT_S = 30.0
# The outer FallbackLLMProvider keeps today's 5 s when there is no router.
BASE_OUTER_TIMEOUT_S = 5.0
OUTER_TIMEOUT_MARGIN_S = 1.0
# During the spoken introduction the entire short answer can be checked before
# any of it is queued. Leave room for both live providers inside the relay deadline.
LIVE_REPLY_TIMEOUT_S = 7.5


@dataclass(frozen=True)
class LiveModel:
    """Where a live model answers, and how its hidden reasoning is kept down."""

    base_url: str
    # Reasoning delays the first word and is billed.
    reasoning_effort: str = "none"

    @property
    def always_reasons(self) -> bool:
        return self.reasoning_effort != "none"


# Resource v1 route and ``api-key`` header:
# learn.microsoft.com/azure/foundry/openai/api-version-lifecycle
# Microsoft does not document how to turn DeepSeek's reasoning off.
# ``reasoning_effort`` "none" comes from github.com/anomalyco/models.dev/pull/11392.
# Never send ``thinking``: github.com/openclaw/openclaw/issues/87737 reports a 400.
AZURE_DEFAULT = LiveModel("https://berry-mappemonde-ai-fr.services.ai.azure.com/openai/v1")

# Only models that Nebius lists in an EU region. Any other model is refused, so a
# chain cannot send callers' words to a US region by mistake. Regions, read on
# 2026-12-27: tokenfactory.nebius.com/api/public/models_info. URL per region:
# docs.tokenfactory.nebius.com/public-serverless. Nebius can move a public model
# without notice and does not guarantee the region, even with a regional URL.
NEBIUS_MODELS: Mapping[str, LiveModel] = {
    # Spain. "none" is in Nebius's API schema and in DeepSeek's own request mapping.
    "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast": LiveModel(
        "https://api.tokenfactory.eu-south1.nebius.com/v1"
    ),
    # Finland. The model has no "off": low, medium and high are its only levels.
    "openai/gpt-oss-120b": LiveModel(
        "https://api.tokenfactory.eu-north1.nebius.com/v1", reasoning_effort="low"
    ),
}


@dataclass(frozen=True)
class LiveEndpoint:
    """The key of one provider that real callers use."""

    api_key_env: str
    api_key_header: str = "authorization"


LIVE_ENDPOINTS: Mapping[str, LiveEndpoint] = {
    "azure": LiveEndpoint("AZURE_API_KEY", api_key_header="api-key"),
    "nebius": LiveEndpoint("NEBIUS_API_KEY"),
}
KINDS = frozenset({"gemini", "nim", *LIVE_ENDPOINTS})
_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,159}$")


class ChainConfigError(ValueError):
    """``LLM_CHAIN`` cannot be parsed. The message never echoes the raw value."""


@dataclass(frozen=True)
class ChainEntry:
    kind: str
    model: str | None


def parse_chain(raw: str) -> list[ChainEntry]:
    """Parse ``LLM_CHAIN``. Raises ``ChainConfigError`` on any malformed entry."""
    entries: list[ChainEntry] = []
    seen: set[tuple[str, str | None]] = set()
    for position, item in enumerate(raw.split(","), start=1):
        text = item.strip()
        if not text:
            raise ChainConfigError(f"entry {position} is empty")
        kind, _, model = text.partition(":")
        kind = kind.strip().lower()
        model_id = model.strip() or None
        if kind not in KINDS:
            raise ChainConfigError(f"entry {position} has an unknown provider kind")
        if model_id is None and kind != "gemini":
            raise ChainConfigError(f"entry {position} needs a model id")
        if model_id is not None and (
            _MODEL_ID.fullmatch(model_id) is None or ".." in model_id or "//" in model_id
        ):
            raise ChainConfigError(f"entry {position} has an invalid model id")
        key = (kind, model_id)
        if key in seen:
            raise ChainConfigError(f"entry {position} is a duplicate")
        seen.add(key)
        entries.append(ChainEntry(kind=kind, model=model_id))
    return entries


def first_token_timeout(env: Mapping[str, str], problems: list[str]) -> float:
    raw = env.get(FIRST_TOKEN_TIMEOUT_ENV, "").strip()
    if not raw:
        return DEFAULT_FIRST_TOKEN_TIMEOUT_S
    try:
        value = float(raw)
    except ValueError:
        value = -1.0
    if not 0 < value <= MAX_FIRST_TOKEN_TIMEOUT_S:
        problems.append(
            f"{FIRST_TOKEN_TIMEOUT_ENV} must be in (0, {MAX_FIRST_TOKEN_TIMEOUT_S:g}]; "
            f"using {DEFAULT_FIRST_TOKEN_TIMEOUT_S:g}"
        )
        return DEFAULT_FIRST_TOKEN_TIMEOUT_S
    return value


def nim_extra_bodies(env: Mapping[str, str], problems: list[str]) -> dict[str, dict[str, Any]]:
    """``NIM_EXTRA_BODY``: JSON object mapping a model id to extra request fields."""
    raw = env.get(NIM_EXTRA_BODY_ENV, "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = None
    if not isinstance(parsed, dict) or not all(
        isinstance(key, str) and isinstance(value, dict) for key, value in parsed.items()
    ):
        problems.append(f"{NIM_EXTRA_BODY_ENV} is not a JSON object of objects; ignoring it")
        return {}
    return parsed


def _names_live_provider(raw: str) -> bool:
    """Whether the text names a live kind anywhere, even if the chain is malformed."""
    lowered = raw.lower()
    return any(kind in lowered for kind in LIVE_ENDPOINTS)


def live_model(entry: ChainEntry, env: Mapping[str, str]) -> LiveModel:
    """Settings of an ``azure`` or ``nebius`` entry."""
    if entry.kind == "azure":
        override = env.get(AZURE_BASE_URL_ENV, "").strip()
        return replace(AZURE_DEFAULT, base_url=override) if override else AZURE_DEFAULT
    model = NEBIUS_MODELS.get(entry.model or "")
    if model is None:
        raise LLMConfigurationError("the model is not in the list of models served from the EU")
    return model


def live_provider(entry: ChainEntry, env: Mapping[str, str]) -> OpenAICompatProvider:
    """Provider for an ``azure`` or ``nebius`` entry. The key is read on each call."""
    assert entry.model is not None  # parse_chain requires a model for live kinds
    endpoint = LIVE_ENDPOINTS[entry.kind]
    model = live_model(entry, env)
    return OpenAICompatProvider(
        entry.model,
        source=entry.kind,
        base_url=model.base_url,
        base_url_env=AZURE_BASE_URL_ENV,
        api_key_env=endpoint.api_key_env,
        api_key_header=endpoint.api_key_header,
        extra_body={"reasoning_effort": model.reasoning_effort},
    )


def build_llm_from_env(env: Mapping[str, str] | None = None) -> LLMProvider:
    """The live provider: a ``TieredRouter`` when the chain has two or more providers."""
    env = os.environ if env is None else env
    problems: list[str] = []
    provider = _build(env, problems)
    if problems:
        logger.warning("llm chain config: %s", "; ".join(problems))
    return provider


def _build(env: Mapping[str, str], problems: list[str]) -> LLMProvider:
    raw = env.get(LLM_CHAIN_ENV, "").strip()
    if not raw:
        return GeminiLLMProvider()
    if _names_live_provider(raw):
        return _build_live(raw, env, problems)
    try:
        entries = parse_chain(raw)
    except ChainConfigError as exc:
        problems.append(f"{LLM_CHAIN_ENV} is invalid ({exc}); using Gemini only")
        return GeminiLLMProvider()

    timeout_s = first_token_timeout(env, problems)
    has_nvidia_key = bool(env.get(NVIDIA_API_KEY_ENV, "").strip())
    extra_bodies = nim_extra_bodies(env, problems) if has_nvidia_key else {}
    slots: list[RouteSlot] = []
    dropped_nim = False
    for entry in entries:
        try:
            slot = _slot(entry, env, has_nvidia_key=has_nvidia_key, extra_bodies=extra_bodies)
        except LLMConfigurationError as exc:
            problems.append(f"{entry.kind} entry skipped ({exc})")
            continue
        if slot is None:
            dropped_nim = True
            continue
        slots.append(slot)
    if dropped_nim:
        problems.append(f"{NVIDIA_API_KEY_ENV} is unset; nim entries skipped")

    if not slots:
        problems.append("no usable provider in the chain; using Gemini only")
        return GeminiLLMProvider()
    if len(slots) == 1 and isinstance(slots[0].provider, GeminiLLMProvider):
        return slots[0].provider
    return TieredRouter(slots, first_token_timeout_s=timeout_s)


def _build_live(raw: str, env: Mapping[str, str], problems: list[str]) -> LLMProvider:
    slots: list[RouteSlot] = []
    try:
        entries = parse_chain(raw)
    except ChainConfigError as exc:
        problems.append(f"{LLM_CHAIN_ENV} is invalid ({exc})")
        entries = []
    if any(entry.kind not in LIVE_ENDPOINTS for entry in entries):
        problems.append("gemini and nim entries skipped; they are for development only")
    for entry in entries:
        endpoint = LIVE_ENDPOINTS.get(entry.kind)
        if endpoint is None:
            continue
        if not env.get(endpoint.api_key_env, "").strip():
            problems.append(f"{endpoint.api_key_env} is unset; {entry.kind} entry skipped")
            continue
        try:
            provider = live_provider(entry, env)
        except LLMConfigurationError as exc:
            problems.append(f"{entry.kind} entry skipped ({exc})")
            continue
        slots.append(RouteSlot(provider=provider, source=entry.kind, model=provider.model))
    if not slots:
        problems.append("no usable live provider; every answer will be the safe reply")
        return UnavailableProvider()
    return TieredRouter(
        slots, first_token_timeout_s=first_token_timeout(env, problems),
        reply_timeout_s=LIVE_REPLY_TIMEOUT_S,
    )


def _slot(
    entry: ChainEntry,
    env: Mapping[str, str],
    *,
    has_nvidia_key: bool,
    extra_bodies: Mapping[str, Mapping[str, Any]],
) -> RouteSlot | None:
    if entry.kind == "gemini":
        provider = GeminiLLMProvider(model=entry.model)
        model = entry.model or env.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
        return RouteSlot(provider=provider, source="gemini", model=model)
    if not has_nvidia_key:
        return None
    assert entry.model is not None  # parse_chain requires a model for nim
    nim = OpenAICompatProvider(
        entry.model,
        source="nim",
        base_url=env.get(NIM_BASE_URL_ENV, "").strip() or DEFAULT_NIM_BASE_URL,
        extra_body=extra_bodies.get(entry.model),
    )
    return RouteSlot(provider=nim, source="nim", model=entry.model)


def outer_timeout_seconds(provider: object) -> float:
    """First-token budget for ``FallbackLLMProvider`` around ``provider``.

    Cover each provider's first token, or its whole reply on the live chain.
    """
    if isinstance(provider, TieredRouter):
        attempt = provider.reply_timeout_s or provider.first_token_timeout_s
        budget = len(provider.slots) * attempt + OUTER_TIMEOUT_MARGIN_S
        return max(BASE_OUTER_TIMEOUT_S, budget)
    return BASE_OUTER_TIMEOUT_S
