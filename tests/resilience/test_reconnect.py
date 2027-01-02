"""Session reconnect restores the narration cursor inside the window only."""

from __future__ import annotations

from voice_ai.persona.film import NarrationCursor
from voice_ai.resilience import SessionReconnectManager


def test_restore_returns_language_history_and_cursor(clock):
    manager = SessionReconnectManager(window_seconds=15, now=clock)
    history = [
        {"role": "user", "content": "Reprend le film."},
        {"role": "assistant", "content": "Je reprends au chapitre deux."},
    ]
    saved = manager.save(
        "CA-call-1",
        language="fr",
        history=history,
        cursor=NarrationCursor("chapter-2", 4),
    )
    history.append({"role": "user", "content": "This edit must not leak into the snapshot."})
    restored = manager.restore("CA-call-1")
    assert restored is not None
    assert restored == saved
    assert restored.language == "fr-FR"
    assert restored.cursor == NarrationCursor("chapter-2", 4)
    assert restored.cursor == ("chapter-2", 4)
    assert [turn.role for turn in restored.history] == ["user", "assistant"]
    assert restored.history[0].content == "Reprend le film."
    assert len(restored.history) == 2
    assert manager.active_sessions() == ("CA-call-1",)


def test_tuple_cursor_and_exact_window_boundary(clock):
    manager = SessionReconnectManager(window_seconds=15, now=clock)
    manager.save(
        "CA-call-1",
        language="en-US",
        history=[{"role": "user", "content": "Resume the film."}],
        cursor=("departure", 0),
    )
    clock.now += 15
    restored = manager.restore("CA-call-1")
    assert restored is not None
    assert restored.cursor == NarrationCursor("departure", 0)
    clock.now += 0.01
    assert manager.restore("CA-call-1") is None
    assert manager.restore("CA-call-1") is None
    assert manager.active_sessions() == ()
    assert manager.expire() == 0


def test_expire_drops_only_stale_sessions(clock):
    manager = SessionReconnectManager(window_seconds=10, now=clock)
    manager.save("CA-old", language="en", history=[], cursor=("chapter-1", 1))
    clock.now += 3
    manager.save("CA-new", language="en", history=[], cursor=("chapter-1", 2))
    clock.now += 8
    assert manager.expire() == 1
    assert manager.restore("CA-old") is None
    restored = manager.restore("CA-new")
    assert restored is not None
    assert restored.cursor == NarrationCursor("chapter-1", 2)


def test_history_phone_numbers_are_redacted(clock, phone: str):
    manager = SessionReconnectManager(window_seconds=30, now=clock)
    manager.save(
        "CA-call-1",
        language="en-US",
        history=[{"role": "user", "content": f"Call me at {phone} please."}],
        cursor=("departure", 2),
    )
    restored = manager.restore("CA-call-1")
    assert restored is not None
    assert phone not in restored.history[0].content
    assert "[redacted]" in restored.history[0].content
    assert phone not in repr(restored)


def test_phone_number_is_rejected_as_a_session_id(clock, phone: str):
    manager = SessionReconnectManager(window_seconds=30, now=clock)
    try:
        manager.save(phone, language="en-US", history=[], cursor=("departure", 0))
    except ValueError as exc:
        assert phone not in str(exc)
    else:
        raise AssertionError("a raw phone number was accepted as a session id")
    assert manager.active_sessions() == ()


def test_forget_deletes_this_call_and_the_callers_earlier_calls_only(clock):
    manager = SessionReconnectManager(window_seconds=60, now=clock)
    caller, other = "a" * 64, "b" * 64
    manager.save("CA-now", language="en", history=[], cursor=None)
    manager.save("CA-earlier", language="en", history=[], cursor=None, caller_hash=caller)
    manager.save("CA-other", language="en", history=[], cursor=None, caller_hash=other)
    manager.save("CA-unknown", language="en", history=[], cursor=None)
    manager.forget("CA-now", caller_hash=caller)
    assert manager.active_sessions() == ("CA-other", "CA-unknown")


def test_forget_without_a_caller_hash_deletes_this_call_only(clock):
    manager = SessionReconnectManager(window_seconds=60, now=clock)
    manager.save("CA-now", language="en", history=[], cursor=None)
    manager.save("CA-unknown", language="en", history=[], cursor=None)
    manager.forget("CA-now")
    manager.forget("CA-now")
    assert manager.active_sessions() == ("CA-unknown",)
