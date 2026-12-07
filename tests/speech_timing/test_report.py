"""Judging the real speaking rate against the rates the story code assumes."""

from __future__ import annotations

import io
import json

import pytest

from voice_ai.narration.pacing import DEFAULT_WORDS_PER_MINUTE
from voice_ai.narrative.budget import FILM_ESTIMATE_CPS
from voice_ai.speech_timing import measure, parse_samples
from voice_ai.speech_timing.report import main


def _line(lang: str, chars: int, words: int, ms: int, *, narrating: bool = True) -> str:
    return (
        "2026-12-08 INFO voice_ai.orchestrator.relay speech timing "
        f"lang={lang} narrating={int(narrating)} chars={chars} words={words} ms={ms}"
    )


def _at_rate(lang: str, cps: float, wpm: float, *, n: int = 6, ms: int = 10_000, narrating=True):
    seconds = ms / 1000
    return [
        _line(lang, round(cps * seconds), round(wpm * seconds / 60), ms, narrating=narrating)
        for _ in range(n)
    ]


def test_parse_skips_other_lines_and_reads_counts():
    lines = ["unrelated", _line("fr", 120, 20, 8000, narrating=False), "speech timing lang=en"]
    [sample] = parse_samples(lines)
    assert (sample.language, sample.narrating, sample.chars, sample.words, sample.ms) == (
        "fr", False, 120, 20, 8000,
    )


def test_rates_at_the_assumed_values_pass():
    [result] = measure(parse_samples(_at_rate("en", FILM_ESTIMATE_CPS, DEFAULT_WORDS_PER_MINUTE)))
    assert result.verdict == "pass"
    assert result.chars_per_second == pytest.approx(FILM_ESTIMATE_CPS)
    assert result.words_per_minute == pytest.approx(DEFAULT_WORDS_PER_MINUTE)


@pytest.mark.parametrize(
    ("cps_factor", "wpm_factor", "verdict"),
    [
        (1.09, 1.0, "pass"),
        (0.91, 1.09, "pass"),
        (1.12, 1.0, "fail"),
        (1.0, 0.88, "fail"),
    ],
)
def test_ten_per_cent_tolerance_on_both_rates(cps_factor, wpm_factor, verdict):
    lines = _at_rate("fr", FILM_ESTIMATE_CPS * cps_factor, DEFAULT_WORDS_PER_MINUTE * wpm_factor)
    [result] = measure(parse_samples(lines))
    assert result.verdict == verdict


def test_story_samples_win_when_there_are_enough_of_them():
    story = _at_rate("en", FILM_ESTIMATE_CPS, DEFAULT_WORDS_PER_MINUTE)
    replies = _at_rate("en", FILM_ESTIMATE_CPS * 2, DEFAULT_WORDS_PER_MINUTE * 2, narrating=False)
    [result] = measure(parse_samples(story + replies))
    assert (result.source, result.verdict, result.samples) == ("story", "pass", 6)


def test_all_speech_is_used_when_the_story_alone_is_too_little():
    story = _at_rate("en", FILM_ESTIMATE_CPS, DEFAULT_WORDS_PER_MINUTE, n=2)
    replies = _at_rate("en", FILM_ESTIMATE_CPS, DEFAULT_WORDS_PER_MINUTE, n=4, narrating=False)
    [result] = measure(parse_samples(story + replies))
    assert (result.source, result.samples, result.verdict) == ("all speech", 6, "pass")


def test_short_samples_are_ignored_and_too_little_data_is_reported():
    short = [_line("en", 15, 2, 1000) for _ in range(40)]
    [result] = measure(parse_samples(short))
    assert result.verdict == "not enough data"
    assert result.samples == 0
    few = _at_rate("en", FILM_ESTIMATE_CPS, DEFAULT_WORDS_PER_MINUTE, n=4)
    assert measure(parse_samples(few))[0].verdict == "not enough data"


def test_each_language_is_judged_on_its_own():
    lines = _at_rate("en", FILM_ESTIMATE_CPS, DEFAULT_WORDS_PER_MINUTE) + _at_rate(
        "fr", FILM_ESTIMATE_CPS * 1.3, DEFAULT_WORDS_PER_MINUTE
    )
    verdicts = {r.language: r.verdict for r in measure(parse_samples(lines))}
    assert verdicts == {"en": "pass", "fr": "fail"}


@pytest.mark.parametrize(
    ("lines", "code"),
    [
        (_at_rate("en", FILM_ESTIMATE_CPS, DEFAULT_WORDS_PER_MINUTE), 0),
        (_at_rate("en", FILM_ESTIMATE_CPS * 1.5, DEFAULT_WORDS_PER_MINUTE), 1),
        (_at_rate("en", FILM_ESTIMATE_CPS, DEFAULT_WORDS_PER_MINUTE, n=2), 2),
        ([], 2),
        (
            _at_rate("en", FILM_ESTIMATE_CPS * 1.5, DEFAULT_WORDS_PER_MINUTE)
            + _at_rate("fr", FILM_ESTIMATE_CPS, DEFAULT_WORDS_PER_MINUTE, n=1),
            1,
        ),
    ],
)
def test_cli_exit_codes_from_a_log_file(tmp_path, capsys, lines, code):
    log = tmp_path / "render.log"
    log.write_text("\n".join(lines), encoding="utf-8")
    assert main([str(log)]) == code
    out = capsys.readouterr().out
    assert ("No speech timing lines" in out) is (not lines)


def test_cli_reads_standard_input_and_prints_json(monkeypatch, capsys):
    text = "\n".join(_at_rate("fr", FILM_ESTIMATE_CPS * 0.8, DEFAULT_WORDS_PER_MINUTE * 0.8))
    monkeypatch.setattr("sys.stdin", io.StringIO(text))
    assert main(["--json"]) == 1
    [result] = json.loads(capsys.readouterr().out)
    assert result["language"] == "fr"
    assert result["cps_deviation"] == pytest.approx(-0.2, abs=0.01)


def test_report_says_how_long_a_five_minute_edition_really_plays(tmp_path, capsys):
    log = tmp_path / "render.log"
    log.write_text("\n".join(_at_rate("en", 12, 120)), encoding="utf-8")
    main([str(log)])
    # The edition holds 300 s x 15 cps x 0.95 margin = 4275 spoken characters.
    assert "plays for about 5.9 minutes" in capsys.readouterr().out


def test_spread_of_per_barge_in_rates_is_reported():
    lines = [_line("en", 140, 25, 10_000), _line("en", 150, 25, 10_000), _line("en", 170, 25, 10_000)]
    lines += [_line("en", 150, 25, 10_000)] * 3
    [result] = measure(parse_samples(lines))
    assert (result.cps_low, result.cps_median, result.cps_high) == (14.0, 15.0, 17.0)


@pytest.mark.parametrize("tolerance", ["nan", "inf", "0", "-0.1"])
def test_tolerance_must_be_a_positive_finite_number(tolerance):
    with pytest.raises(SystemExit) as raised:
        main(["--tolerance", tolerance])
    assert raised.value.code == 2
