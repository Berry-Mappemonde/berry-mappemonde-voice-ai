"""LLM_CHAIN parsing and the live provider build. No network."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from voice_ai.app.llm import FakeLLMProvider, GeminiLLMProvider
from voice_ai.llm import (
    ChainConfigError,
    ChainEntry,
    OpenAICompatProvider,
    TieredRouter,
    build_llm_from_env,
    parse_chain,
)

NIM_MODEL = "nvidia/test-nemotron-model"
KEY = "nvapi-test-secret-0003"
CHAIN = f"gemini:gemini-3.5-flash-lite,nim:{NIM_MODEL}"
FRESH = Path(__file__).resolve().parents[1] / "tools" / "fixtures" / "fresh"


def warnings_from(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == "voice_ai.llm.config" and record.levelno == logging.WARNING
    ]


@pytest.fixture(autouse=True)
def _capture(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="voice_ai.llm.config")


def test_parse_chain_reads_ordered_entries():
    assert parse_chain(f" gemini , NIM:{NIM_MODEL} ") == [
        ChainEntry("gemini", None),
        ChainEntry("nim", NIM_MODEL),
    ]


@pytest.mark.parametrize(
    "raw",
    [
        "gemini,,nim:x",
        "openai:gpt",
        "nim",
        "nim:",
        "gemini:a b",
        "nim:../etc",
        "nim:a//b",
        f"nim:{NIM_MODEL},nim:{NIM_MODEL}",
        "gemini:" + "x" * 200,
    ],
)
def test_parse_chain_rejects_malformed_entries(raw: str):
    with pytest.raises(ChainConfigError):
        parse_chain(raw)


def test_unset_chain_is_todays_gemini_only(caplog: pytest.LogCaptureFixture):
    provider = build_llm_from_env({"NVIDIA_API_KEY": KEY})
    assert type(provider) is GeminiLLMProvider
    assert provider.model is None
    assert warnings_from(caplog) == []


def test_chain_with_key_builds_the_router():
    env = {"LLM_CHAIN": CHAIN, "NVIDIA_API_KEY": KEY, "LLM_FIRST_TOKEN_TIMEOUT_S": "2.5",
           "NIM_EXTRA_BODY": f'{{"{NIM_MODEL}": {{"max_tokens": 120}}, "other": {{"x": 1}}}}'}
    router = build_llm_from_env(env)
    assert isinstance(router, TieredRouter)
    assert router.first_token_timeout_s == 2.5
    assert [(s.source, s.model) for s in router.slots] == [
        ("gemini", "gemini-3.5-flash-lite"),
        ("nim", NIM_MODEL),
    ]
    gemini, nim = (slot.provider for slot in router.slots)
    assert isinstance(gemini, GeminiLLMProvider) and gemini.model == "gemini-3.5-flash-lite"
    assert isinstance(nim, OpenAICompatProvider)
    assert nim.extra_body == {"max_tokens": 120}
    assert nim.base_url == "https://integrate.api.nvidia.com/v1"
    assert (router.source, router.model) == ("gemini", "gemini-3.5-flash-lite")


def test_bare_gemini_entry_uses_gemini_model_for_its_label():
    env = {"LLM_CHAIN": f"gemini,nim:{NIM_MODEL}", "NVIDIA_API_KEY": KEY,
           "GEMINI_MODEL": "gemini-env-model"}
    router = build_llm_from_env(env)
    assert isinstance(router, TieredRouter)
    assert router.slots[0].model == "gemini-env-model"
    assert router.slots[0].provider.model is None


def test_nim_without_key_is_gemini_only_with_one_warning(caplog: pytest.LogCaptureFixture):
    provider = build_llm_from_env({"LLM_CHAIN": CHAIN})
    assert type(provider) is GeminiLLMProvider
    assert provider.model == "gemini-3.5-flash-lite"
    [warning] = warnings_from(caplog)
    assert "NVIDIA_API_KEY is unset" in warning


@pytest.mark.parametrize("raw", ["gemini,,nim:x", "openai:gpt-secretish", "nim:", "garbage!!"])
def test_bad_chain_falls_back_to_gemini_with_one_warning(
    raw: str, caplog: pytest.LogCaptureFixture
):
    provider = build_llm_from_env({"LLM_CHAIN": raw, "NVIDIA_API_KEY": KEY})
    assert type(provider) is GeminiLLMProvider
    assert provider.model is None
    [warning] = warnings_from(caplog)
    assert "using Gemini only" in warning
    assert raw not in warning


def test_problems_collapse_into_one_warning(caplog: pytest.LogCaptureFixture):
    env = {"LLM_CHAIN": CHAIN, "NVIDIA_API_KEY": KEY,
           "LLM_FIRST_TOKEN_TIMEOUT_S": "abc", "NIM_EXTRA_BODY": "[1, 2]"}
    router = build_llm_from_env(env)
    assert isinstance(router, TieredRouter)
    assert router.first_token_timeout_s == 3.0
    assert router.slots[1].provider.extra_body == {}
    [warning] = warnings_from(caplog)
    assert "LLM_FIRST_TOKEN_TIMEOUT_S" in warning and "NIM_EXTRA_BODY" in warning


@pytest.mark.parametrize("raw", ["0", "-1", "31", "nan", "inf"])
def test_out_of_range_timeout_uses_the_default(raw: str):
    router = build_llm_from_env(
        {"LLM_CHAIN": CHAIN, "NVIDIA_API_KEY": KEY, "LLM_FIRST_TOKEN_TIMEOUT_S": raw}
    )
    assert isinstance(router, TieredRouter)
    assert router.first_token_timeout_s == 3.0


def test_insecure_nim_base_url_drops_nim(caplog: pytest.LogCaptureFixture):
    env = {"LLM_CHAIN": CHAIN, "NVIDIA_API_KEY": KEY, "NIM_BASE_URL": "http://nim.example.com"}
    provider = build_llm_from_env(env)
    assert type(provider) is GeminiLLMProvider
    [warning] = warnings_from(caplog)
    assert "nim entry skipped" in warning


def test_nim_only_chain_is_allowed():
    router = build_llm_from_env({"LLM_CHAIN": f"nim:{NIM_MODEL}", "NVIDIA_API_KEY": KEY})
    assert isinstance(router, TieredRouter)
    assert [slot.source for slot in router.slots] == ["nim"]


def test_captain_default_llm_comes_from_the_env(monkeypatch: pytest.MonkeyPatch):
    from voice_ai.orchestrator import CaptainOrchestrator

    monkeypatch.setenv("LLM_CHAIN", CHAIN)
    monkeypatch.setenv("NVIDIA_API_KEY", KEY)
    monkeypatch.delenv("LLM_FIRST_TOKEN_TIMEOUT_S", raising=False)
    captain = CaptainOrchestrator(snapshot_dir=FRESH)
    try:
        assert isinstance(captain._llm, TieredRouter)
        assert captain.fallback.timeout_seconds == 7.0
    finally:
        captain.close()

    monkeypatch.delenv("LLM_CHAIN")
    captain = CaptainOrchestrator(snapshot_dir=FRESH, llm=FakeLLMProvider())
    try:
        assert captain.fallback.timeout_seconds == 5.0
    finally:
        captain.close()
