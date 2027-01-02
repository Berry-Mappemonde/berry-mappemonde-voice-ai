"""Every question the /call page suggests reaches the answer it was written for.

The suggestions are read from the page itself, in both languages, so changing
one on the page without checking its answer fails here. Each is spoken on a
browser call in its own language, through the relay, with a model that must
never be asked.
"""

from __future__ import annotations

import re

import pytest
from starlette.testclient import TestClient

from tests.orchestrator.conftest import AUTH_TOKEN, CALLER_ID, PUBLIC_BASE_URL
from tests.orchestrator.test_call_page_french import _french_table, _page, _script
from voice_ai.app.signatures import compute_signature
from voice_ai.orchestrator import create_captain_app
from voice_ai.orchestrator.captain import CaptainOrchestrator

# What the Captain says for each suggestion, in English and in French.
ANSWERS = {
    "Where’s the boat now?": (
        "The boat is near Fort-de-France.",
        "Le bateau est près de Fort-de-France.",
    ),
    # Not just "Ajaccio", which the answer about that stop says too.
    "What’s the next stop?": ("stop is Ajaccio", "est Ajaccio"),
    "Tell me the story in 3 minutes": ("I will tell the voyage.", "Je raconte le voyage."),
    "Can you speak French?": ("Je continue en français.", "I will continue in English."),
}


def _suggestions() -> list[tuple[str, str, str]]:
    """(language, suggestion as shown, its English text)."""

    page = _page()
    chips = re.search(r'<ul class="chips"[^>]*>(.*?)</ul>', page, re.DOTALL)
    assert chips is not None
    english = re.findall(r"<li\b[^>]*>([^<]+)</li>", chips[1])
    assert len(english) == chips[1].count("<li"), "a suggestion was not read"
    french = _french_table(_script(page))
    return [("en", text, text) for text in english] + [
        ("fr", french[text], text) for text in english
    ]


def test_every_suggestion_has_an_expected_answer() -> None:
    suggested = [english for lang, _, english in _suggestions() if lang == "en"]
    assert sorted(suggested) == sorted(ANSWERS)


@pytest.mark.parametrize(("lang", "shown", "english"), _suggestions())
def test_a_suggestion_reaches_its_answer_without_the_model(
    monkeypatch: pytest.MonkeyPatch,
    orchestrator: CaptainOrchestrator,
    fake_llm,
    lang: str,
    shown: str,
    english: str,
) -> None:
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setenv("PUBLIC_BASE_URL", PUBLIC_BASE_URL)
    monkeypatch.setenv("VOICE_AI_COST_CAP_USD", "20")
    form = {"CallSid": "CA999", "From": CALLER_ID, "To": "+15550002222"}
    signature = compute_signature(AUTH_TOKEN, "https://voice.example.com/twiml", form)
    expected = ANSWERS[english][0 if lang == "en" else 1]
    with TestClient(create_captain_app(orchestrator=orchestrator)) as client:
        twiml = client.post("/twiml", data=form, headers={"X-Twilio-Signature": signature}).text
        url = twiml.split('url="', 1)[1].split('"', 1)[0].removeprefix("wss://voice.example.com")
        with client.websocket_connect(url) as websocket:
            websocket.send_json(
                {
                    "type": "setup",
                    "callSid": "CA999",
                    "from": "client:browser",
                    "customParameters": {"lang": lang, "mode": "chat"},
                }
            )
            websocket.send_json(
                {
                    "type": "prompt",
                    "voicePrompt": shown,
                    "lang": {"en": "en-US", "fr": "fr-FR"}[lang],
                    "last": True,
                }
            )
            spoken = ""
            for _ in range(40):
                message = websocket.receive_json()
                spoken += message.get("token", "")
                if expected in spoken or message.get("last") is True:
                    break
            call = client.app.state._calls_by_session["CA999"]
            length = call._story_minutes
    assert expected in spoken
    assert fake_llm.calls == []
    assert length == (3 if english.startswith("Tell me the story") else None)
