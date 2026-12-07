"""Text harness: scripted Captain chat, number guard, transparency, money gate."""

from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from voice_ai.app.llm import FakeLLMProvider, GeminiLLMProvider
from voice_ai.harness import (
    build_provider,
    check_money_refusal,
    default_snapshot_dir,
    load_snapshot_facts,
    main,
    run_session,
)
from voice_ai.persona.guard import MONEY_REFUSALS
from voice_ai.worker import SNAPSHOT_NAMES

_FALLBACK_EN = "I don't have that figure in my current logbook."
_FALLBACK_FR = "Je n'ai pas ce chiffre dans mon journal de bord actuel."
_INVENTED = 99
_GROUNDED = 2468


def _envelope(distance: int) -> dict:
    return {
        "source": "embedded:tests.harness",
        "fetched_at": "2026-12-02T06:00:00Z",
        "naviguide_cycle": "2026-12-02T06:00:00Z",
        "cycle": "2026-12-02T06:00:00Z",
        "stale": False,
        "payload": {
            "toName": "Fort-de-France",
            "distanceNm": distance,
            "text": f"The leg is {distance} nm.",
        },
    }


def _write_snapshots(directory: Path, *, distance: int = _GROUNDED) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    document = json.dumps(_envelope(distance))
    for name in SNAPSHOT_NAMES:
        (directory / name).write_text(document, encoding="utf-8")


def _run(
    lines: list[str],
    llm: FakeLLMProvider | GeminiLLMProvider,
    *,
    lang: str = "en",
    snapshot_dir: Path | None = None,
    env_dir: Path | None = None,
    monkeypatch: pytest.MonkeyPatch | None = None,
) -> tuple[list[dict], str]:
    if monkeypatch is not None:
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        if env_dir is not None:
            monkeypatch.setenv("SNAPSHOT_DIR", str(env_dir))
    output = io.StringIO()
    turns = asyncio.run(
        run_session(
            lines,
            llm=llm,
            lang=lang,
            snapshot_dir=snapshot_dir,
            output_stream=output,
        )
    )
    return turns, output.getvalue()


def test_packaged_fixtures_are_the_default_snapshot_dir(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)
    facts = load_snapshot_facts()
    assert set(facts) == set(SNAPSHOT_NAMES)
    blob = json.dumps(facts)
    assert "5153" in blob
    assert "99" not in blob
    assert default_snapshot_dir().is_dir()


def test_scripted_multiturn_reads_snapshot_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _write_snapshots(tmp_path, distance=_GROUNDED)
    other = tmp_path / "ignored-default"
    _write_snapshots(other, distance=5153)
    monkeypatch.setenv("SNAPSHOT_DIR", str(other))
    llm = FakeLLMProvider(tokens=[f"The leg is {_GROUNDED} nm. I counted {_INVENTED} dolphins."])
    turns, output = _run(
        ["Where is the boat?", "And the distance?"],
        llm,
        snapshot_dir=tmp_path,
        monkeypatch=monkeypatch,
    )

    assert len(llm.calls) == 2
    assert len(turns) == 2
    first, second = llm.calls
    assert first["history"] is None
    assert first["language"] == "en-US"
    assert "You are the Captain" in str(first["system"])
    assert str(_GROUNDED) in str(first["system"])
    assert "5153" not in str(first["system"])
    assert second["history"] == [
        {"role": "user", "content": "Where is the boat?"},
        {
            "role": "assistant",
            "content": f"The leg is {_GROUNDED} nautical miles.",
        },
    ]
    assert second["user"] == "And the distance?"
    assert "Captain:" in output
    assert output.count("Captain:") == 3


def test_module_cli_reads_stdin_and_snapshot_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _write_snapshots(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    env = os.environ.copy()
    env.pop("GEMINI_API_KEY", None)
    env.pop("HARNESS_PROVIDER", None)
    env["SNAPSHOT_DIR"] = str(tmp_path)
    env["PYTHONIOENCODING"] = "utf-8"
    env["LC_ALL"] = "C.UTF-8"
    completed = subprocess.run(
        [sys.executable, "-m", "voice_ai.harness", "--lang", "en"],
        input=(
            "Where is the boat?\n"
            "I would like to make a donation by phone.\n"
            "/lang fr\n"
            "/quit\n"
            "STILL_HERE\n"
        ),
        text=True,
        capture_output=True,
        env=env,
        cwd=Path(__file__).resolve().parents[2],
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    stdout = completed.stdout
    assert stdout.count("Captain:") == 4
    assert "Captain speaking." in stdout
    assert MONEY_REFUSALS["en"] in stdout
    assert "Je parle français." in stdout
    assert "STILL_HERE" not in stdout


def test_invented_number_is_dropped_and_snapshot_number_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _write_snapshots(tmp_path, distance=_GROUNDED)
    llm = FakeLLMProvider(
        tokens=[f"The leg is {_GROUNDED} nm. I counted {_INVENTED} dolphins."]
    )
    turns, _output = _run(
        ["How far is the leg?"],
        llm,
        env_dir=tmp_path,
        monkeypatch=monkeypatch,
    )
    assert len(turns) == 1
    spoken = turns[0]["text"]
    assert spoken == f"The leg is {_GROUNDED} nautical miles."
    assert str(_INVENTED) not in spoken
    assert turns[0]["dropped_count"] == 1
    assert turns[0]["used_fallback"] is False


def test_spelled_invented_number_is_dropped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _write_snapshots(tmp_path, distance=_GROUNDED)
    llm = FakeLLMProvider(
        tokens=[
            "We sailed two thousand four hundred sixty-eight nm. Then forty-two birds."
        ]
    )
    turns, _output = _run(
        ["How far?"],
        llm,
        env_dir=tmp_path,
        monkeypatch=monkeypatch,
    )
    assert turns[0]["text"] == (
        "We sailed two thousand four hundred sixty-eight nautical miles."
    )
    assert "forty-two" not in turns[0]["text"]
    assert turns[0]["dropped_count"] == 1


def test_reply_of_only_invented_numbers_uses_language_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _write_snapshots(tmp_path, distance=_GROUNDED)
    english = FakeLLMProvider(tokens=[f"I counted {_INVENTED} dolphins."])
    french = FakeLLMProvider(tokens=["Nous avons vu quarante-deux dauphins."])
    en_turns, _en_out = _run(
        ["Any wildlife?"],
        english,
        env_dir=tmp_path,
        monkeypatch=monkeypatch,
    )
    fr_turns, _fr_out = _run(
        ["Des animaux ?"],
        french,
        lang="fr",
        env_dir=tmp_path,
        monkeypatch=monkeypatch,
    )
    assert en_turns[0]["text"] == _FALLBACK_EN
    assert en_turns[0]["used_fallback"] is True
    assert fr_turns[0]["text"] == _FALLBACK_FR
    assert fr_turns[0]["used_fallback"] is True
    assert str(_INVENTED) not in en_turns[0]["text"]


def test_turn_log_carries_ai_transparency_for_fake_and_gemini(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _write_snapshots(tmp_path, distance=_GROUNDED)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    fake = FakeLLMProvider(tokens=["The sea is calm."])
    fake_turns, _fake_out = _run(
        ["How is the sea?"],
        fake,
        env_dir=tmp_path,
        monkeypatch=monkeypatch,
    )
    _assert_transparency(
        fake_turns[0],
        generated=True,
        source="fake",
        model="fake",
    )

    class LocalGemini(GeminiLLMProvider):
        def __init__(self) -> None:
            super().__init__()
            self.calls: list[dict[str, object]] = []

        async def stream(self, *, system: str, user: str, history=None, language=None):
            self.calls.append({"system": system, "user": user, "language": language})
            yield "The sea is calm."

    gemini = LocalGemini()
    gemini_turns, _gemini_out = _run(
        ["How is the sea?"],
        gemini,
        env_dir=tmp_path,
        monkeypatch=monkeypatch,
    )
    assert gemini.calls and gemini.calls[0]["language"] == "en-US"
    _assert_transparency(
        gemini_turns[0],
        generated=True,
        source="gemini",
        model="gemini-2.5-flash",
    )


def test_money_prompt_is_refused_without_calling_the_llm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _write_snapshots(tmp_path)
    llm = FakeLLMProvider(tokens=["This reply must not be spoken."])
    turns, output = _run(
        ["I would like to make a donation by phone."],
        llm,
        env_dir=tmp_path,
        monkeypatch=monkeypatch,
    )
    assert llm.calls == []
    assert len(llm.calls) == 0
    assert len(turns) == 1
    assert turns[0]["text"] == MONEY_REFUSALS["en"]
    assert turns[0]["llm_invoked"] is False
    assert "must not be spoken" not in output
    _assert_transparency(turns[0], generated=False, source="rules", model=None)

    french = FakeLLMProvider(tokens=["Cette réponse ne doit pas être dite."])
    french_turns, _french_out = _run(
        ["Je voudrais faire un don par téléphone."],
        french,
        lang="fr",
        env_dir=tmp_path,
        monkeypatch=monkeypatch,
    )
    assert french.calls == []
    assert french_turns[0]["text"] == MONEY_REFUSALS["fr"]
    _assert_transparency(french_turns[0], generated=False, source="rules", model=None)
    assert check_money_refusal("Where is the boat?", language="en") is None
    assert check_money_refusal("I pledge fifty dollars.", language="fr") == MONEY_REFUSALS["fr"]


def test_language_switches_by_command_and_by_phrase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _write_snapshots(tmp_path)
    llm = FakeLLMProvider(tokens=["The sea is calm."])
    turns, _output = _run(
        ["/lang fr", "parlez anglais", "Please speak French. What is the wind?"],
        llm,
        env_dir=tmp_path,
        monkeypatch=monkeypatch,
    )
    assert [turn["language"] for turn in turns] == ["fr", "en", "fr"]
    assert turns[0]["text"] == "Je parle français."
    assert turns[1]["text"] == "I will speak English."
    assert turns[0]["llm_invoked"] is False
    assert turns[1]["llm_invoked"] is False
    assert len(llm.calls) == 1
    assert llm.calls[0]["language"] == "fr-FR"
    assert str(llm.calls[0]["system"]).startswith("Tu es le capitaine")
    assert turns[2]["llm_invoked"] is True
    assert turns[2]["text"] == "The sea is calm."
    _assert_transparency(turns[2], generated=True, source="fake", model="fake")


def test_unreadable_snapshot_files_are_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    film = tmp_path / "film_chapters.en.json"
    film.write_text(json.dumps(_envelope(_GROUNDED)), encoding="utf-8")
    (tmp_path / "sea_state.json").write_text("not json", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("99", encoding="utf-8")
    llm = FakeLLMProvider(tokens=[f"The leg is {_GROUNDED} nm. I counted {_INVENTED} dolphins."])
    turns, _output = _run(
        ["How far?"],
        llm,
        env_dir=tmp_path,
        monkeypatch=monkeypatch,
    )
    assert str(_GROUNDED) in turns[0]["text"]
    assert str(_INVENTED) not in turns[0]["text"]


def test_missing_snapshot_dir_still_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    missing = tmp_path / "absent"
    llm = FakeLLMProvider(tokens=[f"I counted {_INVENTED} dolphins."])
    turns, _output = _run(
        ["Hello"],
        llm,
        snapshot_dir=missing,
        monkeypatch=monkeypatch,
    )
    assert turns[0]["text"] == _FALLBACK_EN
    assert llm.calls and "You are the Captain" in str(llm.calls[0]["system"])


def test_fake_session_does_not_open_http(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _write_snapshots(tmp_path)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("HTTP client created")

    monkeypatch.setattr(httpx.Client, "__init__", boom)
    monkeypatch.setattr(httpx.AsyncClient, "__init__", boom)
    llm = FakeLLMProvider(tokens=["The sea is calm."])
    turns, _output = _run(["Hello"], llm, env_dir=tmp_path, monkeypatch=monkeypatch)
    assert turns[0]["text"] == "The sea is calm."


def test_gemini_provider_requires_a_configured_key(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(Exception, match="GEMINI_API_KEY"):
        build_provider("gemini")
    assert main(["--provider", "gemini"]) == 2
    monkeypatch.delenv("HARNESS_PROVIDER", raising=False)
    provider = build_provider(None)
    assert isinstance(provider, FakeLLMProvider)


def _assert_transparency(
    turn: dict,
    *,
    generated: bool,
    source: str,
    model: str | None,
) -> None:
    assert turn["ai_generated"] is generated
    assert turn["ai_source"] == source
    assert turn["ai_model"] == model
    block = turn["ai_transparency"]
    assert block == {
        "ai_generated": generated,
        "ai_source": source,
        "ai_model": model,
    }
