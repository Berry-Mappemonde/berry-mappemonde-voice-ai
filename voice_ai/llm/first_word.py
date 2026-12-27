"""Time the first spoken word from Azure and Nebius, in English and French.

Run from the repository root with ``AZURE_API_KEY`` and ``NEBIUS_API_KEY``
exported:

    python -m voice_ai.llm.first_word

It makes real, paid requests. It shows the highest likely cost and waits for a
typed ``yes`` first. It uses the live providers and
opens a new connection for each request, as a call with pauses does. The prompt
is the Captain's, without the retrieved passages and history of a real call, so
real calls can be a little slower. It never prints a key or a reply.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import time
from collections.abc import Sequence
from dataclasses import dataclass

from voice_ai.llm.config import (
    LIVE_ENDPOINTS,
    ChainConfigError,
    ChainEntry,
    first_token_timeout,
    live_provider,
    parse_chain,
)
from voice_ai.llm.openai_compat import OpenAICompatProvider
from voice_ai.llm.router import _failure_outcome
from voice_ai.persona.prompts import system_prompt

DEFAULT_CHAIN = "azure:deepseek-v4-flash,nebius:nvidia/Nemotron-3-Ultra-550b-a55b"
# High enough for a normal spoken reply to finish. See ``Sample.cut_off``.
MAX_OUTPUT_TOKENS = 500
REQUEST_TIMEOUT_S = 12.0
# Low on purpose, so the cost shown is not too small.
CHARS_PER_TOKEN = 3

# USD per million input and output tokens, read on 2026-12-27. Check the provider's page.
PRICES: dict[tuple[str, str], tuple[float, float]] = {
    ("azure", "deepseek-v4-flash"): (0.19, 0.51),
    ("nebius", "nvidia/Nemotron-3.5-Super-VL"): (0.30, 0.90),
    # Third-party figure. The model is no longer in the Nebius price list.
    ("nebius", "nvidia/Nemotron-3-Ultra-550b-a55b"): (1.00, 3.00),
}
NOTES: dict[tuple[str, str], str] = {
    ("nebius", "nvidia/Nemotron-3-Ultra-550b-a55b"): (
        "Nebius removed this model from its serverless API on 2026-12-21. Expect http_404 "
        "unless you have a dedicated endpoint. Nebius suggests nvidia/Nemotron-3.5-Super-VL."
    ),
}


@dataclass(frozen=True)
class Language:
    name: str
    code: str
    tag: str
    question: str


LANGUAGES = (
    Language("English", "en", "en-US", "What is life like on board the boat?"),
    Language("French", "fr", "fr-FR", "Comment se passe la vie à bord du bateau ?"),
)


@dataclass(frozen=True)
class Sample:
    outcome: str
    first_word_ms: float | None = None
    reasoning: bool = False
    # The end was not seen, so plain-text reasoning cannot be ruled out.
    cut_off: bool = False


def highest_cost(entry: ChainEntry, runs: int) -> float | None:
    """USD if every request uses all its output tokens, or ``None`` without a price."""
    price = PRICES.get((entry.kind, entry.model or ""))
    if price is None:
        return None
    total = 0.0
    for language in LANGUAGES:
        prompt_tokens = len(system_prompt(language.code) + language.question) / CHARS_PER_TOKEN
        total += runs * (prompt_tokens * price[0] + MAX_OUTPUT_TOKENS * price[1]) / 1_000_000
    return total


async def measure(provider: OpenAICompatProvider, language: Language) -> Sample:
    reasoning = False

    def saw_reasoning() -> None:
        nonlocal reasoning
        reasoning = True

    cut_off = False

    def was_cut_off() -> None:
        nonlocal cut_off
        cut_off = True

    provider.on_reasoning = saw_reasoning
    provider.on_cut_off = was_cut_off
    first_ms: float | None = None
    outcome = "ok"
    started = time.perf_counter()
    try:
        async with asyncio.timeout(REQUEST_TIMEOUT_S):
            async for text in provider.stream(
                system=system_prompt(language.code),
                user=language.question,
                language=language.tag,
            ):
                if first_ms is None and text.strip():
                    first_ms = (time.perf_counter() - started) * 1000
    except TimeoutError:
        outcome = "timeout"
    except Exception as exc:  # noqa: BLE001 - report the kind of failure, never its text
        outcome = _failure_outcome(exc)
    finally:
        await provider.aclose()
    if outcome == "ok" and first_ms is None:
        outcome = "empty"
    return Sample(outcome, first_ms, reasoning, cut_off)


async def measure_entry(entry: ChainEntry, runs: int) -> dict[str, list[Sample]]:
    provider = live_provider(entry, os.environ)
    # Live calls do not send these two. Usage shows reasoning that the host hides.
    provider.extra_body["max_completion_tokens"] = MAX_OUTPUT_TOKENS
    provider.extra_body["stream_options"] = {"include_usage": True}
    samples: dict[str, list[Sample]] = {language.name: [] for language in LANGUAGES}
    for _ in range(runs):
        for language in LANGUAGES:
            samples[language.name].append(await measure(provider, language))
    return samples


async def measure_all(
    entries: Sequence[ChainEntry], runs: int
) -> list[dict[str, list[Sample]]]:
    return await asyncio.gather(*(measure_entry(entry, runs) for entry in entries))


def report_line(
    entry: ChainEntry, language: str, samples: Sequence[Sample], limit_s: float
) -> tuple[str, bool]:
    """One result line, and whether every request was good."""
    times = [s.first_word_ms for s in samples if s.outcome == "ok" and s.first_word_ms is not None]
    failures = sorted({s.outcome for s in samples if s.outcome != "ok"})
    timing = (
        f"median {statistics.median(times):.0f} ms, slowest {max(times):.0f} ms"
        if times
        else "no first word"
    )
    line = f"{entry.kind:7} {language:8} {timing}, {len(times)}/{len(samples)} answered"
    if failures:
        line += f", failures: {', '.join(failures)}"
    if "http_400" in failures:
        line += " (this may come from the extra fields only this script sends)"
    slow = sum(ms > limit_s * 1000 for ms in times)
    if slow:
        line += f", TOO SLOW for calls: {slow} over the {limit_s:g} s limit"
    reasoning = any(s.reasoning for s in samples)
    if reasoning:
        line += ", REASONING IS ON: do not go live"
    cut_off = any(s.cut_off for s in samples)
    if cut_off:
        line += ", CUT OFF: cannot confirm that reasoning is off, do not go live"
    return line, not (failures or slow or reasoning or cut_off)


def _runs(value: str) -> int:
    number = int(value)
    if not 1 <= number <= 20:
        raise argparse.ArgumentTypeError("must be from 1 to 20")
    return number


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Time the first word from Azure and Nebius.")
    parser.add_argument("--chain", default=DEFAULT_CHAIN, help="LLM_CHAIN value to measure")
    parser.add_argument("--runs", type=_runs, default=5, help="requests per model and language")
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
    missing = [
        name
        for name in dict.fromkeys(LIVE_ENDPOINTS[entry.kind].api_key_env for entry in entries)
        if not os.environ.get(name, "").strip()
    ]
    if missing:
        print("\n".join(f"{name} is unset" for name in missing))
        return 2

    requests = args.runs * len(LANGUAGES)
    print(f"This makes real, paid requests: {requests * len(entries)} in total.")
    total = 0.0
    for entry in entries:
        cost = highest_cost(entry, args.runs)
        total += cost or 0.0
        shown = "price unknown, check the provider's page" if cost is None else f"${cost:.4f}"
        print(f"  {entry.kind} {entry.model}: {requests} requests, {shown}")
        note = NOTES.get((entry.kind, entry.model or ""))
        if note:
            print(f"    {note}")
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
        for language, samples in by_language.items():
            line, line_good = report_line(entry, language, samples, limit_s)
            good = good and line_good
            print(line)
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
