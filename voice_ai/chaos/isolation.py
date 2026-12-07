"""Three callers, and Caller A's memory across three sequential calls.

Caller B and Caller C are interleaved so a recall can only succeed when the
store is keyed by the salted caller hash. Summaries, languages, and film
cursors are deterministic. Raw caller ids are not written.
"""

from __future__ import annotations

import json
from itertools import pairwise
from pathlib import Path
from typing import Any

from voice_ai.app.llm import FakeLLMProvider
from voice_ai.chaos.identity import CALLER_IDS, CHAOS_SALT, PROBE_CALLER_ID, raw_caller_ids
from voice_ai.chaos.pii import finding_codes, scan_tree
from voice_ai.chaos.report import IsolationResult
from voice_ai.harness.snapshots import default_snapshot_dir
from voice_ai.orchestrator.captain import CaptainOrchestrator
from voice_ai.resilience import JsonMemoryStore, SessionReconnectManager, hash_caller_id

MEMORY_NAME = "callers.json"
REPLAY_NAME = "replay.json"
CALL_ORDER: tuple[str, ...] = ("A", "B", "A", "C", "B", "A", "C")
ORDINALS: tuple[str, ...] = ("first", "second", "third")
TOPICS: dict[str, str] = {
    "A": "departure",
    "B": "azores",
    "C": "cape",
}
LANGUAGES: dict[str, str] = {
    "A": "en-US",
    "B": "fr-FR",
    "C": "en-US",
}
_CLOCK_START = 1_700_000_000.0
_PHONE_FINDINGS = frozenset({"raw-caller-id", "caller-digits", "plus-prefix"})


class _Clock:
    """Deterministic timestamp. Tests and the suite move ``now`` themselves."""

    def __init__(self, now: float = _CLOCK_START) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def _piece(label: str, ordinal: str) -> str:
    return f"Caller {label} {ordinal} contact remembers the {TOPICS[label]} chapter."


def _drive(store: JsonMemoryStore, clock: _Clock) -> tuple[list[dict[str, Any]], list[str], int]:
    counts = {label: 0 for label in CALLER_IDS}
    last: dict[str, dict[str, Any]] = {}
    steps: list[dict[str, Any]] = []
    problems: list[str] = []
    leaks = 0
    for label in CALL_ORDER:
        call_number = counts[label] + 1
        digest = hash_caller_id(CALLER_IDS[label], salt=CHAOS_SALT)
        prior = store.load(digest)
        expected = last.get(label)
        if call_number == 1:
            recalled = False
            if prior is not None:
                problems.append(f"{label}-first-not-empty")
        else:
            recalled = (
                prior is not None
                and expected is not None
                and prior.summary == expected["summary"]
                and prior.language == expected["language"]
                and list(prior.film) == expected["film"]
            )
            if not recalled:
                problems.append(f"{label}-recall-{call_number}")
        ordinal = ORDINALS[call_number - 1]
        piece = _piece(label, ordinal)
        if prior is None:
            summary = piece
        else:
            summary = f"{prior.summary} Then {piece}"
        language = LANGUAGES[label]
        film = (TOPICS[label], call_number - 1)
        store.save(digest, language=language, film=film, summary=summary)
        clock.now += 1.0
        stored = store.load(digest)
        if stored is None:
            problems.append(f"{label}-save-missing")
            stored_summary = summary
            stored_language = language
            stored_film = [film[0], film[1]]
        else:
            stored_summary = stored.summary
            stored_language = stored.language
            stored_film = [stored.chapter_id, stored.sentence_index]
        if stored_summary != summary or stored_language != language or stored_film != list(film):
            problems.append(f"{label}-stored-differs")
        for other, topic in TOPICS.items():
            if other == label:
                continue
            if topic in stored_summary.casefold():
                leaks += 1
                problems.append(f"leak-{label}-from-{other}")
            if prior is not None and topic in prior.summary.casefold():
                leaks += 1
                problems.append(f"leak-prior-{label}-from-{other}")
        last[label] = {
            "film": stored_film,
            "language": stored_language,
            "summary": stored_summary,
        }
        steps.append(
            {
                "call": call_number,
                "film": stored_film,
                "label": label,
                "language": stored_language,
                "prior_summary": None if prior is None else prior.summary,
                "recalled": recalled,
                "summary": stored_summary,
            }
        )
        counts[label] = call_number
    return steps, problems, leaks


def _caller_chain(steps: list[dict[str, Any]], label: str) -> bool:
    rows = [step for step in steps if step["label"] == label]
    if not rows or rows[0]["recalled"] is not False:
        return False
    if any(step["recalled"] is not True for step in rows[1:]):
        return False
    for previous, current in pairwise(rows):
        if current["prior_summary"] != previous["summary"]:
            return False
        if current["language"] != previous["language"]:
            return False
    return True


def _open_probe(store: JsonMemoryStore) -> CaptainOrchestrator:
    return CaptainOrchestrator(
        snapshot_dir=default_snapshot_dir(),
        llm=FakeLLMProvider(tokens=("Captain speaking. The log is open.",)),
        caller_salt=CHAOS_SALT,
        memory=store,
        filler_elapsed_s=0.0,
        owns_memory=False,
        load_narration=True,
        llm_source="chaos",
        llm_model="deterministic",
    )


def _reject_raw_session_ids(sessions: SessionReconnectManager) -> bool:
    samples = (
        PROBE_CALLER_ID,
        "".join(character for character in PROBE_CALLER_ID if character.isdigit()),
    )
    for raw in samples:
        try:
            sessions.save(raw, language="en-US")
        except ValueError as exc:
            if raw in str(exc):
                return False
        else:
            return False
    return True


def _probe_redaction(
    store: JsonMemoryStore,
    clock: _Clock,
    directory: Path,
) -> tuple[bool, bool, str]:
    """Write a caller id through the Captain, then through the reconnect store.

    Returns ``(summary_redacted, session_redacted, snapshot_text)``.
    """

    captain = _open_probe(store)
    snapshot_text = ""
    try:
        if captain.narration is None or captain.narration.cursor is None:
            return False, False, ""
        captain.persist_caller(PROBE_CALLER_ID, f"Please call {PROBE_CALLER_ID} tonight.")
        clock.now += 1.0
        digest = hash_caller_id(PROBE_CALLER_ID, salt=CHAOS_SALT)
        record = store.load(digest)
        on_disk = (directory / MEMORY_NAME).read_text(encoding="utf-8")
        summary_redacted = (
            record is not None
            and PROBE_CALLER_ID not in record.summary
            and "[redacted]" in record.summary
            and PROBE_CALLER_ID not in on_disk
        )
        sessions = SessionReconnectManager(window_seconds=120, now=clock)
        if not _reject_raw_session_ids(sessions):
            return summary_redacted, False, ""
        sessions.save(
            "CA-pii-probe",
            language="en-US",
            history=[{"role": "user", "content": f"My number is {PROBE_CALLER_ID}."}],
        )
        snapshot = sessions.restore("CA-pii-probe")
        if snapshot is None:
            return summary_redacted, False, ""
        snapshot_text = " ".join(turn.content for turn in snapshot.history)
        session_redacted = PROBE_CALLER_ID not in snapshot_text and "[redacted]" in snapshot_text
        store.forget(digest)
        return summary_redacted, session_redacted, snapshot_text
    finally:
        captain.close()


def _record_count(path: Path) -> int:
    if not path.is_file():
        return -1
    payload = json.loads(path.read_text(encoding="utf-8"))
    records = payload.get("records")
    if not isinstance(records, dict):
        return -1
    return len(records)


def _failed_isolation(exc: Exception) -> IsolationResult:
    return IsolationResult(
        passed=False,
        caller_a_recall=False,
        cross_caller_isolated=False,
        zero_pii=False,
        caller_a_calls=0,
        cross_caller_leaks=0,
        raw_phone_numbers_stored=0,
        pii_stored=True,
        deterministic=False,
        record_count=0,
        unhandled_exceptions=1,
        call_order=CALL_ORDER,
        steps=(),
        problems=(type(exc).__name__,),
    )


def _run_isolation(directory: Path) -> IsolationResult:
    directory.mkdir(parents=True, exist_ok=True)
    raw_ids = raw_caller_ids()
    primary_clock = _Clock()
    replay_clock = _Clock()
    primary = JsonMemoryStore(
        directory / MEMORY_NAME,
        ttl_seconds=86_400,
        now=primary_clock,
    )
    replay = JsonMemoryStore(
        directory / REPLAY_NAME,
        ttl_seconds=86_400,
        now=replay_clock,
    )
    try:
        steps, problems, leaks = _drive(primary, primary_clock)
        replay_steps, replay_problems, replay_leaks = _drive(replay, replay_clock)
        deterministic = steps == replay_steps and not replay_problems and replay_leaks == leaks
        if not deterministic:
            problems.append("replay-differs")
        digests = {
            label: hash_caller_id(phone, salt=CHAOS_SALT) for label, phone in CALLER_IDS.items()
        }
        if len(set(digests.values())) != len(CALLER_IDS):
            problems.append("hashes-not-distinct")
        for digest, phone in zip(digests.values(), CALLER_IDS.values(), strict=True):
            if len(digest) != 64 or phone in digest:
                problems.append("hash-shape")
        summary_redacted, session_redacted, snapshot_text = _probe_redaction(
            primary,
            primary_clock,
            directory,
        )
        if not summary_redacted:
            problems.append("summary-not-redacted")
        if not session_redacted:
            problems.append("session-not-redacted")
        findings = list(scan_tree(directory, raw_ids))
        findings.extend(finding_codes(snapshot_text, raw_ids))
        unique_findings = tuple(dict.fromkeys(findings))
        record_count = _record_count(directory / MEMORY_NAME)
        if record_count != len(CALLER_IDS):
            problems.append("record-count")
        caller_a_calls = sum(1 for step in steps if step["label"] == "A")
        chain = _caller_chain(steps, "A") and caller_a_calls == 3
        if chain:
            final = [step for step in steps if step["label"] == "A"][-1]["summary"]
            if "first contact" not in final or "third contact" not in final:
                chain = False
                problems.append("A-chain-text")
            if "azores" in final.casefold() or "cape" in final.casefold():
                chain = False
                problems.append("A-chain-leak")
        others = _caller_chain(steps, "B") and _caller_chain(steps, "C")
        caller_a_recall = chain and deterministic and not any(
            item.startswith("A-") for item in problems
        )
        cross_caller_isolated = leaks == 0 and others and deterministic and not any(
            item.startswith(("B-", "C-", "leak", "hash")) for item in problems
        )
        phone_findings = [item for item in unique_findings if item in _PHONE_FINDINGS]
        zero_pii = (
            not unique_findings
            and summary_redacted
            and session_redacted
            and record_count == len(CALLER_IDS)
        )
        passed = (
            caller_a_recall
            and cross_caller_isolated
            and zero_pii
            and not problems
            and leaks == 0
        )
        return IsolationResult(
            passed=passed,
            caller_a_recall=caller_a_recall,
            cross_caller_isolated=cross_caller_isolated,
            zero_pii=zero_pii,
            caller_a_calls=caller_a_calls,
            cross_caller_leaks=leaks,
            raw_phone_numbers_stored=len(phone_findings),
            pii_stored=not zero_pii,
            deterministic=deterministic,
            record_count=record_count,
            unhandled_exceptions=0,
            call_order=CALL_ORDER,
            steps=tuple(steps),
            problems=tuple(problems),
        )
    finally:
        primary.close()
        replay.close()


def run_isolation(directory: Path) -> IsolationResult:
    """Run Caller A three times, interleaved with Caller B and Caller C."""

    try:
        return _run_isolation(directory)
    except Exception as exc:  # noqa: BLE001 - the suite records the fault instead of crashing
        return _failed_isolation(exc)
