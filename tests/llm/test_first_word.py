"""The first-word timing script. No network and no real key."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from voice_ai.llm import first_word

AZURE_KEY = "test-azure-key"
NEBIUS_KEY = "test-nebius-key"


@pytest.fixture(autouse=True)
def _keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AZURE_API_KEY", AZURE_KEY)
    monkeypatch.setenv("NEBIUS_API_KEY", NEBIUS_KEY)


class Upstream:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, *deltas: dict, status: int = 200) -> None:
        self.requests: list[httpx.Request] = []
        self.deltas, self.status = deltas, status
        self.usage: dict | None = None
        self.finish_reason: str | None = "stop"
        real_client = httpx.AsyncClient
        monkeypatch.setattr(
            "voice_ai.llm.openai_compat.httpx.AsyncClient",
            lambda **kw: real_client(transport=httpx.MockTransport(self.handler), **kw),
        )

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        lines = [f"data: {json.dumps({'choices': [{'delta': d}]})}\n\n" for d in self.deltas]
        last = {"choices": [{"delta": {}, "finish_reason": self.finish_reason}]}
        lines.append(f"data: {json.dumps(last)}\n\n")
        if self.usage is not None:
            lines.append(f"data: {json.dumps({'choices': [], 'usage': self.usage})}\n\n")
        return httpx.Response(self.status, text="".join(lines) + "data: [DONE]\n\n")


def answer(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt="": text)


def test_cost_is_shown_and_nothing_is_sent_without_a_yes(monkeypatch, capsys):
    upstream = Upstream(monkeypatch, {"content": "Aye."})
    answer(monkeypatch, "no")
    assert first_word.main(["--runs", "2"]) == 1
    out = capsys.readouterr().out
    assert "At most $" in out
    assert "deepseek-v4-flash" in out and "DeepSeek-V4.1-Flash-1017-fast" in out
    assert "openai/gpt-oss-120b" in out
    assert upstream.requests == []


def test_measures_every_model_in_both_languages(monkeypatch, capsys):
    upstream = Upstream(monkeypatch, {"content": "Aye, "}, {"content": "sailor words."})
    answer(monkeypatch, "yes")
    assert first_word.main(["--runs", "2"]) == 0
    out = capsys.readouterr().out
    assert len(upstream.requests) == 2 * 3 * 2 * 4  # runs, models, languages, questions
    for model in ("deepseek-v4-flash", "DeepSeek-V4.1-Flash-1017-fast", "gpt-oss-120b"):
        section = out.split(f"{model}: PASS")[1]
        for language in ("English", "French"):
            [line] = [x for x in section.splitlines() if language in x][:1]
            assert "first word" in line and "full answer" in line
    bodies = [json.loads(request.content) for request in upstream.requests]
    assert {body["max_completion_tokens"] for body in bodies} == {first_word.MAX_OUTPUT_TOKENS}
    for forbidden in (AZURE_KEY, NEBIUS_KEY, "sailor words"):
        assert forbidden not in out


def test_reasoning_is_reported_as_a_problem(monkeypatch, capsys):
    Upstream(monkeypatch, {"reasoning_content": "secret plan"}, {"content": "Aye."})
    assert first_word.main(["--runs", "1", "--yes"]) == 1
    out = capsys.readouterr().out
    assert "REASONING IS ON" in out
    assert "secret plan" not in out


@pytest.mark.parametrize("text", ["plan</think>Aye.", "<think>secret plan</think>Aye."])
def test_think_tags_are_reported_as_a_problem(text, monkeypatch, capsys):
    Upstream(monkeypatch, {"content": text})
    assert first_word.main(["--runs", "1", "--yes"]) == 1
    assert "REASONING IS ON" in capsys.readouterr().out


def test_http_failures_are_reported_by_status(monkeypatch, capsys):
    Upstream(monkeypatch, status=404)
    assert first_word.main(["--runs", "1", "--yes"]) == 1
    assert "http_404" in capsys.readouterr().out


def test_captain_questions_are_asked_in_both_languages(monkeypatch):
    upstream = Upstream(monkeypatch, {"content": "Aye."})
    first_word.main(["--runs", "1", "--yes", "--chain", "azure:deepseek-v4-flash"])
    asked = " ".join(json.loads(r.content)["messages"][-1]["content"] for r in upstream.requests)
    for words in ("next stop", "donation", "leave", "member",
                  "prochaine escale", "un don", "partez", "membre"):
        assert words in asked


def test_the_real_cost_comes_from_the_reported_usage(monkeypatch, capsys):
    upstream = Upstream(monkeypatch, {"content": "Aye."})
    upstream.usage = {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}
    first_word.main(["--runs", "1", "--yes", "--chain", "azure:deepseek-v4-flash"])
    assert "cost at most $15.4880" in capsys.readouterr().out  # 8 requests at $0.484 + $1.452


def test_the_highest_cost_grows_with_runs_and_uses_the_dearest_azure_version():
    [entry] = first_word.parse_chain("azure:deepseek-v4-flash")
    once = first_word.highest_cost(entry, 1)
    assert once > 8 * first_word.MAX_OUTPUT_TOKENS * 1.452 / 1_000_000
    assert first_word.highest_cost(entry, 3) == pytest.approx(3 * once)


def _sample(**fields) -> first_word.Sample:
    return first_word.Sample(finish_reason="stop", **fields)


def test_the_first_word_the_full_answer_and_the_reasoning_wait_are_separate():
    samples = [_sample(first_word_ms=1500, full_answer_ms=4000, reasoning_ms=400)]
    line = first_word.language_line("English", samples)
    assert "first word 1.50 s" in line and "full answer 4.00 s" in line
    assert "first word by 1.10 s" in first_word.reasoning_line(samples)


@pytest.mark.asyncio
async def test_the_clock_separates_the_first_word_from_the_full_answer():
    class Slow:
        async def stream(self, **_):
            self.on_reasoning()
            await asyncio.sleep(0.05)
            yield "Aye, "
            await asyncio.sleep(0.05)
            yield "sailor."

        async def aclose(self):
            pass

    sample = await first_word.measure(Slow(), first_word.LANGUAGES[0], "Hello?")
    assert sample.reasoning_ms < 40 < sample.first_word_ms < sample.full_answer_ms - 40


def test_the_cost_of_the_answers_that_reported_it_is_still_shown():
    [entry] = first_word.parse_chain("nebius:openai/gpt-oss-120b")
    usage = {"prompt_tokens": 1_000_000, "completion_tokens": 0}
    line = first_word.cost_line(entry, [_sample(usage=usage), _sample(outcome="http_503")])
    assert "$0.1500" in line and "1 of 2" in line


def test_reasoning_tokens_are_shown_even_when_the_reasoning_is_not_streamed():
    usage = {"completion_tokens_details": {"reasoning_tokens": 30}}
    assert "30 tokens" in first_word.reasoning_line([_sample(first_word_ms=900, usage=usage)])


def test_missing_usage_is_not_shown_as_free(monkeypatch, capsys):
    Upstream(monkeypatch, {"content": "Aye."})
    first_word.main(["--runs", "1", "--yes", "--chain", "azure:deepseek-v4-flash"])
    assert "cost not reported" in capsys.readouterr().out


GPT_OSS = "nebius:openai/gpt-oss-120b"


def test_gpt_oss_hidden_reasoning_is_measured_but_allowed(monkeypatch, capsys):
    upstream = Upstream(monkeypatch, {"reasoning": "secret plan"}, {"content": "Aye."})
    upstream.usage = {"completion_tokens_details": {"reasoning_tokens": 60}}
    assert first_word.main(["--runs", "1", "--yes", "--chain", GPT_OSS]) == 0
    out = capsys.readouterr().out
    assert "hidden reasoning held back the first word by" in out
    assert "60 tokens" in out
    assert "secret plan" not in out


def test_gpt_oss_reasoning_in_the_spoken_text_fails(monkeypatch, capsys):
    Upstream(monkeypatch, {"content": "analysisWe need a secret plan."})
    assert first_word.main(["--runs", "1", "--yes", "--chain", GPT_OSS]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out
    assert "secret plan" not in out


def test_missing_key_stops_before_any_request(monkeypatch, capsys):
    upstream = Upstream(monkeypatch, {"content": "Aye."})
    monkeypatch.delenv("NEBIUS_API_KEY")
    assert first_word.main(["--yes"]) == 2
    assert "NEBIUS_API_KEY is unset" in capsys.readouterr().out
    assert upstream.requests == []


def test_a_model_outside_europe_is_refused(monkeypatch, capsys):
    upstream = Upstream(monkeypatch, {"content": "Aye."})
    assert first_word.main(["--yes", "--chain", "nebius:nvidia/Nemotron-3.5-Super-VL"]) == 2
    assert "nebius" in capsys.readouterr().out
    assert upstream.requests == []


def test_development_providers_are_refused(monkeypatch, capsys):
    upstream = Upstream(monkeypatch, {"content": "Aye."})
    assert first_word.main(["--yes", "--chain", "gemini"]) == 2
    assert upstream.requests == []


def test_reasoning_tokens_in_usage_are_reported_as_a_problem(monkeypatch, capsys):
    upstream = Upstream(monkeypatch, {"content": "Aye."})
    upstream.usage = {"completion_tokens_details": {"reasoning_tokens": 60}}
    assert first_word.main(["--runs", "1", "--yes"]) == 1
    assert "REASONING IS ON" in capsys.readouterr().out
    assert json.loads(upstream.requests[0].content)["stream_options"] == {"include_usage": True}


def test_a_first_word_slower_than_the_live_limit_is_a_problem(monkeypatch, capsys):
    Upstream(monkeypatch, {"content": "Aye."})
    monkeypatch.setenv("LLM_FIRST_TOKEN_TIMEOUT_S", "0.000001")
    assert first_word.main(["--runs", "1", "--yes"]) == 1
    assert "TOO SLOW" in capsys.readouterr().out


@pytest.mark.parametrize("reason", ["length", "content_filter", None])
def test_a_cut_off_reply_does_not_pass(reason, monkeypatch, capsys):
    upstream = Upstream(monkeypatch, {"content": "The user asks about boat life. I should"})
    upstream.finish_reason = reason
    assert first_word.main(["--runs", "1", "--yes"]) == 1
    out = capsys.readouterr().out
    assert "CUT OFF" in out
    assert "boat life" not in out
