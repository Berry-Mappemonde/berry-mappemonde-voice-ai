"""Wave R3: offline BM25 grounding, verified facts, and SpeechBuffer.

No network. The official route stays 38747. The 2026 film and the 39384
approach sum stay the virtual simulation. TTS buffering is SpeechBuffer.
"""

from __future__ import annotations

import asyncio
import socket
import urllib.request
from pathlib import Path

import httpx
import pytest

from voice_ai.app.llm import DEFAULT_GEMINI_MODEL, FakeLLMProvider
from voice_ai.offline_pack import (
    OFFICIAL_ROUTE_NM,
    SIMULATED_APPROACH_NM,
    OfflineKnowledgeRetriever,
)
from voice_ai.orchestrator.app import create_captain_app
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.orchestrator.speech import SpeechBuffer, clean_speech
from voice_ai.persona import system_prompt
from voice_ai.persona.guard import OFFICIAL_LEG_COUNT, guard_spoken_reply, verified_expedition_facts

FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
_TOUCHED = (
    Path("voice_ai/orchestrator/captain.py"),
    Path("voice_ai/orchestrator/app.py"),
    Path("voice_ai/persona/guard.py"),
)


def _refuse_network(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("free reply opened a network connection")


def test_gemini_default_stays_flash_lite() -> None:
    assert DEFAULT_GEMINI_MODEL == "gemini-3.5-flash-lite"


def test_touched_sources_do_not_name_forbidden_hosts_or_payments() -> None:
    root = Path(__file__).resolve().parents[2]
    for relative in _TOUCHED:
        text = (root / relative).read_text(encoding="utf-8").lower()
        for host in FORBIDDEN_HOSTS:
            assert host not in text
        assert "http://" not in text
        assert "https://" not in text
        assert "import stripe" not in text
        assert "import paypal" not in text
        assert "paypalrestsdk" not in text


def test_verified_table_keeps_p0_3_stopovers_and_separates_the_simulation() -> None:
    facts = verified_expedition_facts()
    assert facts["departure_date"] == "2027-05-15"
    assert facts["departure_day"] == 15
    assert facts["departure_year"] == 2027
    assert facts["route_nm"] == OFFICIAL_ROUTE_NM == 38747
    assert facts["route_distance_nm"] == 38747
    assert facts["leg_count"] == OFFICIAL_LEG_COUNT == 20
    assert facts["crew_count"] == 6
    assert facts["crew_members"] == 6
    assert facts["simulated_approach_nm"] == SIMULATED_APPROACH_NM == 39384
    assert facts["route_nm"] != facts["simulated_approach_nm"]
    assert facts["simulated_approach_is_not_official_route"] is True
    assert facts["simulation_year"] == 2026
    assert "virtual simulation" in facts["film_framing_en"]
    assert "simulation virtuelle" in facts["film_framing_fr"]
    assert "not the official route" in facts["film_note_en"]
    assert "n'est pas la route officielle" in facts["film_note_fr"]
    assert facts["payment_by_phone"] is False
    stops = facts["stopovers"]
    assert facts["stopover_count"] == len(stops) == 19
    by_id = {row["stop_id"]: row for row in stops}
    assert by_id["la-rochelle"]["role"] == "departure"
    assert by_id["ajaccio"]["name_en"] == "Ajaccio (Corsica)"
    assert by_id["la-rochelle-return"]["transport"] == "sea"
    blob = repr(facts)
    assert all("approach_nm" not in row for row in stops)
    assert "1819" not in blob


def test_guard_keeps_official_numbers_and_blocks_invented_or_misframed() -> None:
    facts = verified_expedition_facts()
    kept = (
        "Departure is envisaged from 15 May 2027, once the boat is financed.",
        "The official route is 38,747 nautical miles.",
        "The official route is 38747 nautical miles.",
        "The crew is 6.",
        "The expedition has 20 legs.",
        "There are 19 stopovers.",
        "The leg is 19 nautical miles.",
        "The embedded NAVIGUIDE film is the 2026 virtual simulation.",
        (
            "In the 2026 virtual simulation, the approach legs add up to "
            "39384 nautical miles, and that sum is not the official route."
        ),
        (
            "Dans la simulation virtuelle de 2026, les approches totalisent "
            "39384 milles nautiques, et cette somme n'est pas la route officielle."
        ),
    )
    for text in kept:
        result = guard_spoken_reply(text, facts, lang="fr" if text.startswith("Dans") else "en")
        assert result.dropped_count == 0
        assert result.used_fallback is False
        assert result.text == text

    blocked = (
        ("The departure day is 15.", "en"),
        ("The official route is 39384 nautical miles.", "en"),
        ("The official route is 39,384 nautical miles.", "en"),
        ("La route officielle fait 39384 milles nautiques.", "fr"),
        ("The real departure is in 2026.", "en"),
        ("The expedition has 10 legs.", "en"),
        ("We counted 424242 dolphins.", "en"),
        ("It is 99 meters deep.", "en"),
        ("The depth is 15.5 meters.", "en"),
        ("The depth is 19 metres.", "en"),
        ("The depth is 15 meters.", "en"),
        ("It is nineteen meters deep.", "en"),
        ("Le fond est à 19 mètres.", "fr"),
        ("Le fond est à quinze mètres.", "fr"),
    )
    for text, lang in blocked:
        result = guard_spoken_reply(text, facts, lang=lang)
        assert result.used_fallback is True
        assert result.dropped_count >= 1
        assert "39384" not in result.text
        assert "39,384" not in result.text
        assert "424242" not in result.text
        assert "99" not in result.text
        assert "15.5" not in result.text
        assert "2026" not in result.text
        if lang == "fr":
            assert "journal de bord" in result.text
        else:
            assert result.text == "I don't have that figure in my current logbook."
        folded = text.casefold()
        if "metre" in folded or "meter" in folded or "mètre" in folded or "quinze" in folded:
            assert "19" not in result.text
            assert "15" not in result.text
            assert "quinze" not in result.text.casefold()

    mixed = guard_spoken_reply(
        "The crew is 6. We counted 424242 dolphins.",
        facts,
        lang="en",
    )
    assert mixed.used_fallback is False
    assert mixed.text == "The crew is 6."
    assert "424242" not in mixed.text

    found = OfflineKnowledgeRetriever().retrieve("Corsica approach", k=3, language="en")
    assert found.passages[0].id == "stop-ajaccio"
    grounded = verified_expedition_facts(found.facts)
    approach = (
        "In the 2026 virtual simulation, the approach is 1819 nautical miles. "
        "That approach is a simulation leg, not the official route."
    )
    allowed = guard_spoken_reply(approach, grounded, lang="en")
    assert allowed.dropped_count == 0
    assert "1819" in allowed.text
    refused = guard_spoken_reply(approach, facts, lang="en")
    assert "1819" not in refused.text


def _speak(chunks: list[str]) -> list[str]:
    buffer = SpeechBuffer("en")
    spoken = [buffer.feed(chunk) for chunk in chunks]
    spoken.append(buffer.finish())
    return spoken


def test_speech_buffer_keeps_grouped_numbers_and_flushes_the_tail() -> None:
    samples = (
        "The official route is 38,747 nautical miles. The crew is 6.",
        "The reading is 15.5 meters. Next sentence!",
        "Capt. Smith left on 15 May 2027. U.S. waters follow.",
        "The crew is 6.",
    )
    for sample in samples:
        pieces = _speak(list(sample))
        assert "".join(pieces) == clean_speech(sample, "en")
        assert not any(piece.rstrip().endswith(("38,", "38,74", "15.")) for piece in pieces)

    grouped = _speak(["The route is 38,", "747 nautical miles. "])
    assert grouped[0] == "The route is "
    assert "38," not in grouped[0]
    assert "thirty-eight thousand seven hundred forty-seven" in "".join(grouped)
    decimal = _speak(["The depth is 15.", "5 meters. "])
    assert decimal[0] == "The depth is "
    assert "fifteen point five" in "".join(decimal)
    assert _speak(["Hello ", "unfinished"])[0] == "Hello "
    assert _speak(["Noted marker."]) == ["Noted marker.", ""]
    crew = _speak(["The crew is 6."])
    assert crew[0] == "The crew is "
    assert crew[-1] == "six."


class _SplitLLM:
    def __init__(self, tokens: list[str]) -> None:
        self.tokens = tokens
        self.calls: list[dict[str, object]] = []

    async def stream(self, *, system: str, user: str, history=None, language=None):
        self.calls.append(
            {
                "system": system,
                "user": user,
                "history": None if history is None else [dict(turn) for turn in history],
                "language": language,
            }
        )
        for token in self.tokens:
            yield token

    async def aclose(self) -> None:
        return None


class _ParkedLLM:
    def __init__(self) -> None:
        self.started = asyncio.Event()

    async def stream(self, *, system: str, user: str, history=None, language=None):
        del system, user, history, language
        yield "Hello "
        self.started.set()
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            yield "GHOST"
            return

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_captain_grounds_free_replies_with_local_bm25(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(socket, "create_connection", _refuse_network)
    monkeypatch.setattr(socket, "socket", _refuse_network)
    monkeypatch.setattr(urllib.request, "urlopen", _refuse_network)
    monkeypatch.setattr(httpx, "AsyncClient", _refuse_network)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)

    llm = FakeLLMProvider(
        tokens=[
            "Departure is envisaged from 15 May 2027, once the boat is financed. ",
            "The official route is 38,747 nautical miles. ",
            "The crew is 6. ",
            "The expedition has 20 legs.",
        ]
    )
    captain = CaptainOrchestrator(
        llm=llm,
        caller_salt="r3-test-salt",
        load_narration=False,
        ground_prompts=False,
    )
    try:
        question = "What is the official route distance?"
        turn = await captain.handle_utterance(question, caller_id="+15551212009", call_id="CA-r3")
        assert turn.llm_invoked is True
        assert turn.grounding is not None
        assert turn.grounding.passages[0].id == "official-route"
        assert turn.grounding.facts["route_nm"] == 38747
        assert llm.calls[0]["system"] == system_prompt("en")
        assert llm.calls[0]["user"] == question
        assert "38747" in turn.text or "38,747" in turn.text
        assert "2027" in turn.text
        assert "20 legs" in turn.text
        assert turn.guard.dropped_count == 0
        assert "39384" not in turn.text
    finally:
        captain.close()

    invented = FakeLLMProvider(tokens=["It is 99 meters deep."])
    plain = CaptainOrchestrator(
        llm=invented,
        caller_salt="r3-test-salt",
        load_narration=False,
    )
    try:
        blocked = await plain.handle_utterance(
            "How deep is the uncharted trench?",
            caller_id="+15551212009",
            call_id="CA-r3b",
        )
        assert blocked.llm_invoked is True
        assert blocked.guard.used_fallback is True
        assert blocked.guard.text == "I don't have that figure in my current logbook."
        assert "99" not in blocked.text
        assert invented.calls[0]["system"] == system_prompt("en")
        assert invented.calls[0]["user"] == "How deep is the uncharted trench?"
    finally:
        plain.close()


@pytest.mark.asyncio
async def test_streaming_keeps_numbers_whole_and_hello_can_barge_in() -> None:
    llm = _SplitLLM(
        [
            "The official route is 38,",
            "747 nautical miles. ",
            "The crew is 6.",
        ]
    )
    captain = CaptainOrchestrator(
        llm=llm,
        caller_salt="r3-test-salt",
        load_narration=False,
        ground_prompts=True,
    )
    spoken: list[str] = []

    async def sink(delta: str) -> None:
        spoken.append(delta)

    try:
        turn = await captain.handle_utterance(
            "What is the official route distance?",
            caller_id="+15551212009",
            call_id="CA-stream",
            token_sink=sink,
        )
    finally:
        captain.close()

    assert llm.calls[0]["user"] == "What is the official route distance?"
    assert llm.calls[0]["system"] != system_prompt("en")
    assert str(llm.calls[0]["system"]).startswith(system_prompt("en"))
    assert "38747" in str(llm.calls[0]["system"])
    assert "not the official route" in str(llm.calls[0]["system"])
    assert "2026 virtual simulation" in str(llm.calls[0]["system"])
    heard = "".join(spoken)
    assert "38,747" in heard
    assert not any(piece.endswith("38,") or piece == "38," for piece in spoken)
    assert "The crew is 6." in heard
    voiced = "".join(_speak(spoken))
    assert "thirty-eight thousand seven hundred forty-seven" in voiced
    assert "six." in voiced
    assert "38," not in voiced
    assert turn.llm_invoked is True

    parked = _ParkedLLM()
    live = CaptainOrchestrator(
        llm=parked,
        caller_salt="r3-test-salt",
        load_narration=False,
    )
    chunks: list[str] = []

    async def collect(delta: str) -> None:
        chunks.append(delta)

    task = asyncio.create_task(
        live.handle_utterance(
            "Start.",
            caller_id="+15551212009",
            call_id="CA-hello",
            token_sink=collect,
        )
    )
    try:
        await asyncio.wait_for(parked.started.wait(), timeout=2)
        for _ in range(20):
            if chunks:
                break
            await asyncio.sleep(0)
        assert chunks == ["Hello "]
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert "GHOST" not in "".join(chunks)
    finally:
        live.close()


def test_app_wires_the_offline_retriever_into_new_captains(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SNAPSHOT_DIR", raising=False)
    monkeypatch.delenv("VOICE_AI_ENABLE_DEMO_UI", raising=False)
    llm = FakeLLMProvider(tokens=["The crew is 6."])
    application = create_captain_app(llm=llm)
    captain = application.state.orchestrator
    try:
        assert captain.ground_prompts is True
        assert isinstance(captain.retriever, OfflineKnowledgeRetriever)
        forked = captain.fork_call()
        assert forked.ground_prompts is True
        assert forked.retriever is captain.retriever
        turn = asyncio.run(
            captain.handle_utterance(
                "How many people sail on this boat?",
                caller_id="+15551212009",
                call_id="CA-app",
            )
        )
    finally:
        captain.close()
    assert turn.llm_invoked is True
    assert turn.grounding is not None
    assert turn.grounding.passages
    assert llm.calls[0]["user"] == "How many people sail on this boat?"
    system = str(llm.calls[0]["system"])
    assert system.startswith(system_prompt("en"))
    assert "Offline logbook passages follow." in system
    assert "20 legs" in system
    assert "39384" in system
    assert "not the official route" in system
    assert "6" in turn.text
