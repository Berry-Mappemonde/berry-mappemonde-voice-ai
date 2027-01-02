"""Compare Azure and the two Nebius reserve models on the Captain's questions.

Run from the repository root with ``AZURE_API_KEY`` and ``NEBIUS_API_KEY``
exported:

    python -m voice_ai.llm.first_word

It asks the same questions in English and French and shows the time to the first
word, the time to the full answer and the cost. It makes real, paid requests: it
shows the highest likely cost and waits for a typed ``yes`` first. Each request
uses a new connection, as a call with pauses does. The prompt is the Captain's,
without the retrieved passages and history of a real call, so real calls can be a
little slower. It never prints a key or a reply.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from voice_ai.app.llm import LLMConfigurationError
from voice_ai.llm.config import (
    LIVE_ENDPOINTS,
    ChainConfigError,
    ChainEntry,
    first_token_timeout,
    live_model,
    live_provider,
    parse_chain,
)
from voice_ai.llm.openai_compat import OpenAICompatProvider
from voice_ai.llm.router import _failure_outcome
from voice_ai.persona.prompts import system_prompt

DEFAULT_CHAIN = (
    "azure:deepseek-v4-flash,"
    "nebius:deepseek-ai/DeepSeek-V4.1-Flash-1017-fast,"
    "nebius:openai/gpt-oss-120b"
)
# High enough for hidden reasoning and a spoken reply to finish. See ``Sample.finish_reason``.
MAX_OUTPUT_TOKENS = 800
REQUEST_TIMEOUT_S = 30.0
# Low on purpose, so the cost shown is not too small.
CHARS_PER_TOKEN = 3

# USD per million input and output tokens, read on 2026-12-27. Check the provider's page.
PRICES: dict[tuple[str, str], tuple[float, float]] = {
    # The dearest V4 Flash version on Azure's public price list for France and Sweden
    # (prices.azure.com/api/retail/prices). Another version is 0.19 and 0.51. The
    # deployment name does not say which version it runs.
    ("azure", "deepseek-v4-flash"): (0.484, 1.452),
    ("nebius", "deepseek-ai/DeepSeek-V4.1-Flash-1017-fast"): (0.60, 2.40),
    ("nebius", "openai/gpt-oss-120b"): (0.15, 0.60),
}


@dataclass(frozen=True)
class Language:
    name: str
    code: str
    tag: str
    questions: tuple[str, ...]


LANGUAGES = (
    Language(
        "English",
        "en",
        "en-US",
        (
            "Where is the next stop?",
            "Can I make a donation right now?",
            "When do you leave?",
            "How do I become a member of the association?",
        ),
    ),
    Language(
        "French",
        "fr",
        "fr-FR",
        (
            "Quelle est la prochaine escale ?",
            "Est-ce que je peux faire un don maintenant ?",
            "Quand partez-vous ?",
            "Comment devenir membre de l'association ?",
        ),
    ),
)


@dataclass
class Sample:
    outcome: str = "ok"
    first_word_ms: float | None = None
    full_answer_ms: float | None = None
    # When hidden reasoning first arrived, if it came before the first word.
    reasoning_ms: float | None = None
    reasoning: bool = False
    # Without "stop" the end was not seen, so spoken reasoning cannot be ruled out.
    finish_reason: str | None = None
    usage: Mapping[str, Any] | None = None

    @property
    def reasoning_tokens(self) -> int | None:
        details = (self.usage or {}).get("completion_tokens_details")
        count = details.get("reasoning_tokens") if isinstance(details, dict) else None
        return count if isinstance(count, int) else None


def highest_cost(entry: ChainEntry, runs: int) -> float | None:
    """USD if every request uses all its output tokens, or ``None`` without a price."""
    price = PRICES.get((entry.kind, entry.model or ""))
    if price is None:
        return None
    total = 0.0
    for language in LANGUAGES:
        for question in language.questions:
            prompt_tokens = len(system_prompt(language.code) + question) / CHARS_PER_TOKEN
            total += runs * (prompt_tokens * price[0] + MAX_OUTPUT_TOKENS * price[1]) / 1_000_000
    return total


def real_cost(entry: ChainEntry, sample: Sample) -> float | None:
    """USD for the tokens the host reported, at full price, or ``None`` without them."""
    price = PRICES.get((entry.kind, entry.model or ""))
    usage = sample.usage or {}
    tokens = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
    if price is None or not all(isinstance(count, int) for count in tokens):
        return None
    return (tokens[0] * price[0] + tokens[1] * price[1]) / 1_000_000


def cost_line(entry: ChainEntry, samples: Sequence[Sample]) -> str:
    costs = [cost for s in samples if (cost := real_cost(entry, s)) is not None]
    if not costs:
        return "  cost not reported by the host"
    return f"  cost at most ${sum(costs):.4f}, reported for {len(costs)} of {len(samples)} requests"


async def measure(
    provider: OpenAICompatProvider, language: Language, question: str
) -> Sample:
    sample = Sample()
    started = time.perf_counter()

    def elapsed_ms() -> float:
        return (time.perf_counter() - started) * 1000

    def saw_reasoning() -> None:
        sample.reasoning = True
        if sample.reasoning_ms is None and sample.first_word_ms is None:
            sample.reasoning_ms = elapsed_ms()

    def saw_finish(reason: str) -> None:
        sample.finish_reason = reason

    def saw_usage(usage: Mapping[str, Any]) -> None:
        sample.usage = usage

    provider.on_reasoning = saw_reasoning
    provider.on_finish = saw_finish
    provider.on_usage = saw_usage
    try:
        async with asyncio.timeout(REQUEST_TIMEOUT_S):
            async for text in provider.stream(
                system=system_prompt(language.code), user=question, language=language.tag
            ):
                if text.strip():
                    sample.full_answer_ms = elapsed_ms()
                    if sample.first_word_ms is None:
                        sample.first_word_ms = sample.full_answer_ms
    except TimeoutError:
        sample.outcome = "timeout"
    except Exception as exc:  # noqa: BLE001 - report the kind of failure, never its text
        sample.outcome = _failure_outcome(exc)
    finally:
        await provider.aclose()
    if sample.outcome == "ok" and sample.first_word_ms is None:
        sample.outcome = "empty"
    return sample


async def measure_entry(entry: ChainEntry, runs: int) -> dict[str, list[Sample]]:
    provider = live_provider(entry, os.environ)
    # Live calls do not send these two. Usage gives the cost and shows hidden reasoning.
    provider.extra_body["max_completion_tokens"] = MAX_OUTPUT_TOKENS
    provider.extra_body["stream_options"] = {"include_usage": True}
    samples: dict[str, list[Sample]] = {language.name: [] for language in LANGUAGES}
    for _ in range(runs):
        for language in LANGUAGES:
            for question in language.questions:
                samples[language.name].append(await measure(provider, language, question))
    return samples


async def measure_all(
    entries: Sequence[ChainEntry], runs: int
) -> list[dict[str, list[Sample]]]:
    return await asyncio.gather(*(measure_entry(entry, runs) for entry in entries))


def _seconds(times: Sequence[float]) -> str:
    return f"{statistics.median(times) / 1000:.2f} s (slowest {max(times) / 1000:.2f})"


def language_line(name: str, samples: Sequence[Sample]) -> str:
    good = [s for s in samples if s.outcome == "ok"]
    line = f"  {name:8} {len(good)}/{len(samples)} answered"
    if good:
        line += (
            f", first word {_seconds([s.first_word_ms or 0.0 for s in good])}"
            f", full answer {_seconds([s.full_answer_ms or 0.0 for s in good])}"
        )
    return line


def reasoning_line(samples: Sequence[Sample]) -> str | None:
    """What unavoidable hidden reasoning did to the first word."""
    waits = [
        s.first_word_ms - s.reasoning_ms
        for s in samples
        if s.outcome == "ok" and s.first_word_ms is not None and s.reasoning_ms is not None
    ]
    tokens = [s.reasoning_tokens for s in samples if s.reasoning_tokens is not None]
    parts = []
    if waits:
        parts.append(f"held back the first word by {_seconds(waits)}")
    if tokens:
        parts.append(f"median {statistics.median(tokens):.0f} tokens")
    return f"  hidden reasoning {', '.join(parts)}" if parts else None


def find_problems(
    samples: Sequence[Sample], limit_s: float, *, always_reasons: bool
) -> list[str]:
    """Every reason not to use this model for calls."""
    problems: list[str] = []
    failures = sorted({s.outcome for s in samples if s.outcome != "ok"})
    if failures:
        problems.append(f"failures: {', '.join(failures)}")
    if "http_400" in failures:
        problems.append("http_400 may come from the extra fields only this script sends")
    slow = sum((s.first_word_ms or 0.0) > limit_s * 1000 for s in samples)
    if slow:
        problems.append(f"TOO SLOW for calls: {slow} over the {limit_s:g} s limit")
    if not always_reasons and any(s.reasoning for s in samples):
        problems.append("REASONING IS ON")
    if any(s.outcome == "ok" and s.finish_reason != "stop" for s in samples):
        problems.append("CUT OFF: cannot confirm that no reasoning is spoken")
    return problems


def report(
    entry: ChainEntry, by_language: Mapping[str, Sequence[Sample]], limit_s: float
) -> bool:
    """Print one model's results. Whether it is fit for calls."""
    samples = [sample for group in by_language.values() for sample in group]
    always_reasons = live_model(entry, os.environ).always_reasons
    problems = find_problems(samples, limit_s, always_reasons=always_reasons)
    print(f"{entry.kind} {entry.model}: {'FAIL' if problems else 'PASS'}")
    for name, group in by_language.items():
        print(language_line(name, group))
    if always_reasons and (line := reasoning_line(samples)):
        print(line)
    print(cost_line(entry, samples))
    if any(s.outcome == "ok" and s.usage is None for s in samples):
        print("  note: some token counts are missing, so reasoning the host hides may not show")
    for problem in problems:
        print(f"  {problem}")
    return not problems


def _runs(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 20:
        raise argparse.ArgumentTypeError("must be from 1 to 20")
    return number


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare Azure and the Nebius reserve models.")
    parser.add_argument("--chain", default=DEFAULT_CHAIN, help="models to measure, as in LLM_CHAIN")
    parser.add_argument("--runs", type=_runs, default=2, help="times each question is asked")
    parser.add_argument("--yes", action="store_true", help="accept the cost without a question")
    args = parser.parse_args(argv)

    try:
        entries = parse_chain(args.chain)
    except ChainConfigError as exc:
        print(f"--chain is invalid: {exc}")
        return 2
    if any(entry.kind not in LIVE_ENDPOINTS for entry in entries):
        print("--chain may only hold azure and nebius entries")
        return 2
    try:
        for entry in entries:
            live_provider(entry, os.environ)
    except LLMConfigurationError as exc:
        print(f"{entry.kind} {entry.model} cannot be measured: {exc}")
        return 2
    missing = [
        name
        for name in dict.fromkeys(LIVE_ENDPOINTS[entry.kind].api_key_env for entry in entries)
        if not os.environ.get(name, "").strip()
    ]
    if missing:
        print("\n".join(f"{name} is unset" for name in missing))
        return 2

    requests = args.runs * sum(len(language.questions) for language in LANGUAGES)
    print(f"This makes real, paid requests: {requests * len(entries)} in total.")
    total = 0.0
    for entry in entries:
        cost = highest_cost(entry, args.runs)
        total += cost or 0.0
        shown = "price unknown, check the provider's page" if cost is None else f"${cost:.4f}"
        print(f"  {entry.kind} {entry.model}: {requests} requests, {shown}")
    print(f"At most ${total:.4f} at the listed prices. Models without a price are not counted.")
    if not args.yes and input("Type yes to start: ").strip().lower() != "yes":
        print("Stopped. Nothing was sent.")
        return 1

    problems: list[str] = []
    limit_s = first_token_timeout(os.environ, problems)
    print("\n".join([*problems, f"Limit for the first word on a call: {limit_s:g} s"]))
    good = True
    for entry, by_language in zip(
        entries, asyncio.run(measure_all(entries, args.runs)), strict=True
    ):
        good = report(entry, by_language, limit_s) and good
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
