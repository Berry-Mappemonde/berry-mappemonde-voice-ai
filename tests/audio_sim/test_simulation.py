"""ConversationRelay replay, subtitles, and the VA-21 trace."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from voice_ai.audio_sim.cli import main
from voice_ai.audio_sim.replay import (
    LOCAL_SALT,
    LOCAL_TICKET,
    SYNTHETIC_CALLED,
    SYNTHETIC_CALLER,
)
from voice_ai.harness.snapshots import default_snapshot_dir
from voice_ai.orchestrator.captain import MONEY_HISTORY_PLACEHOLDER
from voice_ai.persona import MONEY_REFUSALS
from voice_ai.tools.route import get_expedition_facts, get_next_stops
from voice_ai.tools.weather import get_boat_position_and_weather

ROOT = Path(__file__).resolve().parents[2]
_SRT_STAMP = re.compile(
    r"(\d{2}):(\d{2}):(\d{2}),(\d{3}) --> (\d{2}):(\d{2}):(\d{2}),(\d{3})\Z"
)
_VTT_STAMP = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})\.(\d{3}) --> (\d{2}):(\d{2}):(\d{2})\.(\d{3})\Z"
)
_SECRET = (LOCAL_TICKET, LOCAL_SALT, SYNTHETIC_CALLER, SYNTHETIC_CALLED)


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("va21")
    assert main(["--out-dir", str(out)]) == 0
    return out


def _load(demo: Path, name: str) -> str:
    return (demo / name).read_text(encoding="utf-8")


def _millis(hours: str, minutes: str, seconds: str, millis: str) -> int:
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(millis)


def _parse_srt(text: str) -> list[tuple[int, int, str]]:
    blocks = [block for block in text.strip().split("\n\n") if block.strip()]
    cues: list[tuple[int, int, str]] = []
    for index, block in enumerate(blocks, start=1):
        lines = block.splitlines()
        assert lines[0] == str(index)
        match = _SRT_STAMP.fullmatch(lines[1])
        assert match is not None
        start = _millis(*match.groups()[:4])
        end = _millis(*match.groups()[4:])
        cues.append((start, end, "\n".join(lines[2:])))
    return cues


def _parse_vtt(text: str) -> list[tuple[int, int, str]]:
    assert text.startswith("WEBVTT\n")
    body = text.split("\n\n", 1)[1]
    blocks = [block for block in body.strip().split("\n\n") if block.strip()]
    cues: list[tuple[int, int, str]] = []
    for block in blocks:
        lines = block.splitlines()
        match = _VTT_STAMP.fullmatch(lines[0])
        assert match is not None
        start = _millis(*match.groups()[:4])
        end = _millis(*match.groups()[4:])
        cues.append((start, end, "\n".join(lines[1:])))
    return cues


def _monotonic(cues: list[tuple[int, int, str]]) -> None:
    previous = 0
    for start, end, _text in cues:
        assert end > start
        assert start >= previous
        previous = end


def _trace(demo: Path) -> dict[str, object]:
    return json.loads(_load(demo, "trace.json"))


def test_replay_matches_captain_tools(demo: Path) -> None:
    trace = _trace(demo)
    frames = trace["frames"]
    assert isinstance(frames, list)
    inbound = {frame["type"] for frame in frames if frame["direction"] == "inbound"}
    outbound = {frame["type"] for frame in frames if frame["direction"] == "outbound"}
    assert {"setup", "prompt", "interrupt", "dtmf", "end"} <= inbound
    assert {"text", "language"} <= outbound
    language = [
        frame["payload"]
        for frame in frames
        if frame["direction"] == "outbound" and frame["type"] == "language"
    ]
    assert language == [
        {"transcriptionLanguage": "fr-FR", "ttsLanguage": "fr-FR", "type": "language"}
    ]
    spoken = " ".join(cue[2] for cue in _parse_srt(_load(demo, "captain.en.srt")))
    french = " ".join(cue[2] for cue in _parse_srt(_load(demo, "captain.fr.srt")))
    weather = get_boat_position_and_weather(
        snapshot_dir=default_snapshot_dir(), now="2026-12-02T12:00:00Z"
    )
    stops = get_next_stops(now="2026-12-02T12:00:00Z")
    facts = get_expedition_facts()
    assert weather.spoken["en"] in spoken
    assert weather.spoken["fr"] in french
    assert stops.spoken["en"] in spoken
    assert stops.spoken["fr"] in french
    assert facts.spoken["en"] in spoken
    assert facts.spoken["fr"] in french
    assert "15 May 2027" in spoken
    assert "15 mai 2027" in french
    assert "38747" in spoken
    assert "The crew is 6." in spoken
    assert "not the official route" in spoken
    assert "2026" in spoken


def test_replay_pairs_display_sentences_without_using_tts_text(demo: Path) -> None:
    en = _parse_srt(_load(demo, "captain.en.srt"))
    fr = _parse_srt(_load(demo, "captain.fr.srt"))
    departure_en, departure_fr = next(
        (en_cue, fr_cue)
        for en_cue, fr_cue in zip(en, fr, strict=True)
        if "15 May 2027" in en_cue[2]
    )
    assert departure_en[:2] == departure_fr[:2]
    assert "15 mai 2027" in departure_fr[2]

    tokens = "".join(
        frame["payload"]["token"]
        for frame in _trace(demo)["frames"]
        if frame["direction"] == "outbound" and frame["beat"] == "next_stop"
    )
    assert "fifteen May twenty twenty-seven" in tokens


def test_barge_in_truncates_film_and_tokens(demo: Path) -> None:
    trace = _trace(demo)
    barges = trace["barge_in"]
    assert isinstance(barges, list) and len(barges) == 2
    film, sea = barges
    withheld_distance = "five thousand one hundred fifty-three nautical miles"
    assert withheld_distance in film["withheld_token"]
    assert sea["heard"] == "The sea"
    assert sea["utterance_until_interrupt"] == "The sea"
    assert "calm." in sea["ghost_tokens_dropped"]
    assert sea["withheld_token"] in sea["ghost_tokens_dropped"]
    delivered = []
    for frame in trace["frames"]:
        if frame["direction"] != "outbound" or frame["type"] != "text":
            continue
        delivered.append(frame["payload"].get("token", ""))
    blob = "".join(delivered)
    spoken = [token for token in delivered if token]
    cue = next(index for index, token in enumerate(spoken) if token.startswith("Resuming from"))
    before_resume = "".join(spoken[:cue])
    assert film["withheld_token"] not in before_resume
    assert withheld_distance not in before_resume
    assert spoken[cue + 1] == film["withheld_token"]
    assert blob.count(withheld_distance) == 1
    assert "calm." not in blob
    assert "99" not in blob
    for name, resumed in (
        ("captain.en.srt", "Resuming from"),
        ("captain.fr.srt", "Reprise depuis"),
        ("captain.en.vtt", "Resuming from"),
        ("captain.fr.vtt", "Reprise depuis"),
    ):
        text = _load(demo, name)
        assert text.count("5153") == 1
        assert text.index(resumed) < text.index("5153")
        assert withheld_distance not in text
        assert "calm." not in text
        assert "99" not in text
        assert "The sea" in text
    history = "\n".join(item["content"] for item in trace["history"])
    assert "The sea" in history
    assert "99" not in history
    assert "calm." not in history


def test_payment_refusal_and_dtmf_take_no_money(demo: Path) -> None:
    trace = _trace(demo)
    guarantees = trace["guarantees"]
    assert guarantees["money_taken"] is False
    assert guarantees["live_twilio"] is False
    assert guarantees["live_elevenlabs"] is False
    assert guarantees["external_http"] is False
    assert guarantees["llm_calls"] == 3
    assert guarantees["persona_completions"] == 0
    assert guarantees["final_language"] == "fr-FR"
    payment = [
        frame
        for frame in trace["frames"]
        if frame["beat"] == "payment" and frame["type"] == "text"
    ]
    assert payment
    assert all(frame["payload"]["interruptible"] is False for frame in payment)
    for frame in trace["frames"]:
        if frame["beat"] != "payment":
            assert frame["payload"].get("interruptible") is not False
    digits = [
        frame["payload"]["digit"]
        for frame in trace["frames"]
        if frame["direction"] == "inbound" and frame["type"] == "dtmf"
    ]
    assert digits == ["5", "1"]
    for beat in ("dtmf_probe", "dtmf_payment", "end"):
        assert not any(
            frame["beat"] == beat and frame["direction"] == "outbound" for frame in trace["frames"]
        )
    english = " ".join(cue[2] for cue in _parse_srt(_load(demo, "captain.en.srt")))
    french = " ".join(cue[2] for cue in _parse_srt(_load(demo, "captain.fr.srt")))
    assert MONEY_REFUSALS["en"] in english
    assert MONEY_REFUSALS["fr"] in french
    history = "\n".join(item["content"] for item in trace["history"])
    assert MONEY_HISTORY_PLACEHOLDER in history
    assert "Je veux effectuer un paiement maintenant." not in history
    assert [item["page"] for item in trace["sms"]] == ["info", "project"]
    assert all(item["allowlisted"] is True for item in trace["sms"])
    assert all("to" not in item for item in trace["sms"])


def test_subtitles_are_monotonic_and_share_a_clock(demo: Path) -> None:
    en_srt = _parse_srt(_load(demo, "captain.en.srt"))
    fr_srt = _parse_srt(_load(demo, "captain.fr.srt"))
    en_vtt = _parse_vtt(_load(demo, "captain.en.vtt"))
    fr_vtt = _parse_vtt(_load(demo, "captain.fr.vtt"))
    _monotonic(en_srt)
    _monotonic(fr_srt)
    assert [(start, end) for start, end, _text in en_srt] == [
        (start, end) for start, end, _text in fr_srt
    ]
    assert [(start, end) for start, end, _text in en_srt] == [
        (start, end) for start, end, _text in en_vtt
    ]
    assert [(start, end) for start, end, _text in en_srt] == [
        (start, end) for start, end, _text in fr_vtt
    ]
    assert en_srt[0][0] == 0
    assert en_srt[0][2] == "Captain speaking."
    assert fr_srt[0][2] == "Le capitaine à l'appareil."
    # The opening cues say that the Captain is an AI and that the call is transcribed.
    assert "I am an AI, and this call is transcribed." in [text for _s, _e, text in en_srt[:3]]
    assert "Je suis une IA, et cet appel est transcrit." in [text for _s, _e, text in fr_srt[:3]]
    assert en_srt[-1][1] <= 180_000
    starts = {text: start for start, _end, text in en_srt}
    assert starts["The boat is on passage from Ajaccio to Fort-de-France."] == 15_000
    assert starts["The sea"] == 105_500
    assert any(text.startswith("Captain speaking.") and start == 110_000 for start, _end, text in en_srt)
    assert any(start == 135_000 for start, _end, text in en_srt)


def test_trace_schema_and_official_facts(demo: Path) -> None:
    raw = _load(demo, "trace.json")
    trace = json.loads(raw)
    assert raw == json.dumps(trace, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    assert trace["schema"] == "va21.conversation_relay_trace.v1"
    assert trace["duration_budget_ms"] == 180_000
    assert trace["timeline_end_ms"] == 178_000
    assert trace["virtual_now"] == "2026-12-02T12:00:00Z"
    assert trace["latency"] == "virtual"
    expedition = trace["expedition"]
    assert expedition["departure_date"] == "2027-05-15"
    assert expedition["departure_utc"] == "2027-05-15T08:00:00Z"
    assert expedition["route_nm"] == 38747
    assert expedition["route_nm_grouped"] == "38,747"
    assert expedition["crew"] == 6
    assert expedition["simulation_year"] == 2026
    assert expedition["simulated_approach_nm"] == 39384
    assert expedition["simulated_approach_nm"] != expedition["route_nm"]
    assert "virtual simulation" in expedition["film_role"]
    turns = trace["turns"]
    assert [turn["beat"] for turn in turns] == [
        "welcome",
        "film",
        "weather",
        "next_stop",
        "facts",
        "dolphin",
        "sea_story",
        "language",
        "payment",
        "sms",
        "thanks",
    ]
    previous = -1
    for frame in trace["frames"]:
        assert frame["virtual_ms"] >= previous
        previous = frame["virtual_ms"]
        assert frame["seq"] >= 0
    facts = next(turn for turn in turns if turn["beat"] == "facts")
    assert facts["number_guard"]["passed"] is True
    assert facts["number_guard"]["dropped_count"] == 0
    assert facts["ai_transparency"]["ai_generated"] is False
    assert facts["llm_invoked"] is False
    dolphin = next(turn for turn in turns if turn["beat"] == "dolphin")
    assert dolphin["number_guard"]["used_fallback"] is True
    assert dolphin["number_guard"]["blocked_figure"] == "99"
    assert dolphin["llm_invoked"] is True
    assert dolphin["ai_transparency"]["ai_generated"] is False
    sea = next(turn for turn in turns if turn["beat"] == "sea_story")
    assert sea["spoken"] == "The sea"
    assert sea["llm_invoked"] is True
    assert sea["ai_transparency"]["ai_source"] == "fake"
    assert sea["ai_transparency"]["ai_generated"] is False
    language = next(turn for turn in turns if turn["beat"] == "language")
    assert language["language_switch"] is True
    assert language["virtual_start_ms"] == 110_000
    payment = next(turn for turn in turns if turn["beat"] == "payment")
    assert payment["payment_refusal"] is True
    assert payment["money_refused"] is True
    assert payment["llm_invoked"] is False
    assert payment["virtual_start_ms"] == 135_000
    assert payment["virtual_start_ms"] > language["virtual_start_ms"]
    thanks = next(turn for turn in turns if turn["beat"] == "thanks")
    assert thanks["spoken"] == "Bon vent."
    assert thanks["llm_invoked"] is True
    assert thanks["ai_transparency"]["ai_generated"] is False
    welcome = next(turn for turn in turns if turn["beat"] == "welcome")
    assert welcome["ai_transparency"]["ai_source"] == "twiml"
    storyboard = _load(demo, "storyboard.md")
    assert "38,747" in storyboard
    assert "15 May 2027" in storyboard
    assert "virtual simulation" in storyboard
    assert "Three-minute" in storyboard
    combined = "\n".join(_load(demo, name) for name in (
        "captain.en.srt",
        "captain.fr.srt",
        "captain.en.vtt",
        "captain.fr.vtt",
        "trace.json",
        "storyboard.md",
    ))
    for secret in _SECRET:
        assert secret not in combined
    assert str(ROOT / "voice_ai" / "harness" / "fixtures") not in combined


def test_two_runs_are_byte_identical(tmp_path: Path) -> None:
    first = tmp_path / "one"
    second = tmp_path / "two"
    assert main(["--out-dir", str(first)]) == 0
    assert main(["--out-dir", str(second)]) == 0
    names = sorted(path.name for path in first.iterdir())
    assert names == sorted(path.name for path in second.iterdir())
    for name in names:
        assert (first / name).read_bytes() == (second / name).read_bytes()


def test_cli_exit_codes(tmp_path: Path) -> None:
    assert main(["--help"]) == 0
    assert main(["--now", "tomorrow"]) == 2
    assert main(["--call-sid", "not-a-sid"]) == 2
    missing = tmp_path / "missing-snapshots"
    out = tmp_path / "unused"
    assert main(["--snapshot-dir", str(missing), "--out-dir", str(out)]) == 1
    assert not out.exists()


def test_subprocess_cli_exits_zero(tmp_path: Path) -> None:
    env = os.environ.copy()
    for key in (
        "GEMINI_API_KEY",
        "TWILIO_AUTH_TOKEN",
        "ELEVENLABS_API_KEY",
        "ELEVENLABS_VOICE_ID",
        "VOICE_AI_CALLER_SALT",
    ):
        env.pop(key, None)
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.audio_sim", "--out-dir", str(tmp_path / "demo")],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "va-21 conversation relay simulation complete"
    assert (tmp_path / "demo" / "trace.json").is_file()
