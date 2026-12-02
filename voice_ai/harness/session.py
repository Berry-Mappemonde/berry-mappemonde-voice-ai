"""Interactive text session with the Captain.

A turn is refused locally when it asks for money. Otherwise the shared
``LLMProvider`` answers, the spoken-number guard drops any figure that is not
in the snapshot facts, and the turn log records AI-transparency flags.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections.abc import Iterable, Mapping
from typing import Any, TextIO

from voice_ai.app.language import canonical_language, language_intent
from voice_ai.app.llm import (
    DEFAULT_GEMINI_MODEL,
    FakeLLMProvider,
    GeminiLLMProvider,
    LLMConfigurationError,
    LLMProvider,
    LLMResponseError,
)
from voice_ai.app.twiml import PRIMARY_LANGUAGE, SECONDARY_LANGUAGE
from voice_ai.harness.snapshots import load_snapshot_facts, resolve_snapshot_dir
from voice_ai.naviguide_ext import attach_ai_transparency, guard_spoken_reply
from voice_ai.persona import normalize_language, refuse_money, system_prompt

# Same caller phrases as ``voice_ai.app.language``. A line that is only one
# of these switches language and does not call the model.
_SWITCH_PHRASES: tuple[str, ...] = (
    "speak in french",
    "speak french",
    "switch to french",
    "reply in french",
    "answer in french",
    "en français",
    "en francais",
    "parle français",
    "parle francais",
    "parler français",
    "parler francais",
    "parlez français",
    "parlez francais",
    "passe en français",
    "passe en francais",
    "passe au français",
    "passe au francais",
    "speak in english",
    "speak english",
    "switch to english",
    "reply in english",
    "answer in english",
    "en anglais",
    "parle anglais",
    "parler anglais",
    "parlez anglais",
    "passe en anglais",
    "passe à l'anglais",
    "passe a l'anglais",
)

_QUIT = {"/quit", "/exit", "/q"}
_LANG_COMMANDS = {"/lang", "/language"}

_GREETING = {
    "en": (
        "Captain speaking. Ask about the boat, the sea, or the film. "
        "Commands: /lang en, /lang fr, /quit."
    ),
    "fr": (
        "Le capitaine à l'appareil. Posez une question sur le bateau, la mer ou le film. "
        "Commandes : /lang en, /lang fr, /quit."
    ),
}
_SWITCH_ACK = {
    "en": "I will speak English.",
    "fr": "Je parle français.",
}
_LANG_USAGE = {
    "en": "I can speak English or French. Use /lang en or /lang fr.",
    "fr": "Je parle anglais ou français. Utilisez /lang en ou /lang fr.",
}
_LLM_ERROR = {
    "en": "I cannot reach the logbook just now.",
    "fr": "Je n'atteins pas le journal de bord pour le moment.",
}

_BCP47 = {"en": PRIMARY_LANGUAGE, "fr": SECONDARY_LANGUAGE}


def check_money_refusal(text: str, *, language: str) -> str | None:
    """Return the Captain's refusal, or None when the turn is not about money.

    Payment, pledge, card, PayPal, donation, and DTMF prompts are refused
    here, before any language model is called.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return refuse_money(text, language=language)


def build_provider(name: str | None = None) -> LLMProvider:
    """Fake provider by default. Gemini only when requested and configured.

    ``name`` is ``fake`` or ``gemini``. When ``name`` is omitted, ``HARNESS_PROVIDER``
    is read, and the default remains ``fake``. Gemini is constructed only when
    ``GEMINI_API_KEY`` is set; the key is never logged.
    """
    raw = name if name is not None else os.environ.get("HARNESS_PROVIDER", "")
    choice = raw.strip().lower() or "fake"
    if choice == "fake":
        return FakeLLMProvider()
    if choice == "gemini":
        if not os.environ.get("GEMINI_API_KEY", "").strip():
            raise LLMConfigurationError("GEMINI_API_KEY is unset")
        return GeminiLLMProvider()
    raise LLMConfigurationError(f"unknown harness provider: {choice}")


def _short_language(code: str) -> str:
    if code == SECONDARY_LANGUAGE:
        return "fr"
    if code == PRIMARY_LANGUAGE:
        return "en"
    return normalize_language(code)


def _lang_command(text: str) -> str | None:
    """``en`` or ``fr`` for a language command, ``""`` if it is malformed.

    Return None when ``text`` is not a ``/lang`` command.
    """
    parts = text.split()
    if not parts or parts[0].casefold() not in _LANG_COMMANDS:
        return None
    if len(parts) != 2:
        return ""
    code = canonical_language(parts[1])
    if code is not None:
        return _short_language(code)
    try:
        return normalize_language(parts[1])
    except ValueError:
        return ""


def _intent_language(text: str) -> str | None:
    code = language_intent(text)
    if code is None:
        return None
    return _short_language(code)


def _is_pure_language_switch(text: str) -> bool:
    if _intent_language(text) is None:
        return False
    folded = text.casefold().replace("’", "'").replace("`", "'")
    for phrase in sorted(_SWITCH_PHRASES, key=len, reverse=True):
        folded = folded.replace(phrase.casefold(), " ")
    folded = re.sub(r"[^\w']+", " ", folded, flags=re.UNICODE)
    return not folded.split()


def _provider_labels(llm: object) -> tuple[str, str]:
    """Source and model id for a provider that was actually called."""
    if isinstance(llm, GeminiLLMProvider):
        model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
        return "gemini", model
    return "fake", "fake"


def _with_transparency(base: dict[str, Any], *, llm_invoked: bool) -> dict[str, Any]:
    """Copy ``base`` and attach ``ai_generated``, ``ai_source``, and ``ai_model``.

    Money refusals and other local lines are not model output. Gemini labels
    are recognized by ``attach_ai_transparency``. The deterministic fake
    provider is not in that source list, so a reply it actually produced is
    marked generated with source and model ``fake``.
    """
    logged = attach_ai_transparency(base)
    spoken = str(logged.get("text") or "").strip()
    if not llm_invoked:
        logged["ai_generated"] = False
        logged["ai_model"] = None
        if not logged.get("ai_source"):
            logged["ai_source"] = base.get("source")
    elif spoken and logged.get("ai_generated") is not True:
        logged["ai_generated"] = True
        if not logged.get("ai_source"):
            logged["ai_source"] = base.get("source")
        logged["ai_model"] = base.get("model") or logged.get("ai_source")
    logged["ai_transparency"] = {
        "ai_generated": logged["ai_generated"],
        "ai_source": logged["ai_source"],
        "ai_model": logged["ai_model"],
    }
    return logged


def _system_instruction(language: str, facts: Mapping[str, Any]) -> str:
    blob = json.dumps(facts, ensure_ascii=False, sort_keys=True)
    return (
        f"{system_prompt(language)}\n\n"
        "Snapshot facts (the only figures you may speak):\n"
        f"{blob}"
    )


def _write_line(stream: TextIO, text: str) -> bool:
    try:
        stream.write(text)
        stream.flush()
    except BrokenPipeError:
        return False
    return True


async def _collect(
    llm: LLMProvider,
    *,
    system: str,
    user: str,
    history: list[dict[str, str]] | None,
    language: str,
) -> str:
    chunks: list[str] = []
    stream = llm.stream(system=system, user=user, history=history, language=language)
    async for piece in stream:
        if piece:
            chunks.append(str(piece))
    return "".join(chunks)


class TextSession:
    """One terminal conversation. ``turns`` is the structured session log."""

    def __init__(
        self,
        *,
        llm: LLMProvider,
        lang: str,
        snapshot_dir: str | os.PathLike[str] | None,
        output_stream: TextIO,
        status_stream: TextIO | None,
    ) -> None:
        self.llm = llm
        self.language = normalize_language(lang)
        self.snapshot_dir = resolve_snapshot_dir(snapshot_dir)
        self.facts = load_snapshot_facts(self.snapshot_dir)
        self.output = output_stream
        self.status = status_stream
        self.turns: list[dict[str, Any]] = []
        self.history: list[dict[str, str]] = []
        self.llm_calls = 0
        self._closed = False

    def _say(self, text: str) -> None:
        if not _write_line(self.output, f"Captain: {text}\n"):
            self._closed = True

    def _note_snapshots(self) -> None:
        if self.facts or self.status is None:
            return
        _write_line(
            self.status,
            f"No readable snapshots in {self.snapshot_dir}. Figures will be withheld.\n",
        )

    def _remember(self, user: str, spoken: str) -> None:
        self.history.append({"role": "user", "content": user})
        self.history.append({"role": "assistant", "content": spoken})

    def _record(
        self,
        user: str,
        spoken: str,
        *,
        llm_invoked: bool,
        source: str,
        model: str | None,
        dropped_count: int,
        used_fallback: bool,
    ) -> None:
        base: dict[str, Any] = {
            "role": "captain",
            "user": user,
            "text": spoken,
            "language": self.language,
            "source": source,
            "model": model,
            "engine": source if model is None else model,
            "llm_invoked": llm_invoked,
            "dropped_count": dropped_count,
            "used_fallback": used_fallback,
        }
        self.turns.append(_with_transparency(base, llm_invoked=llm_invoked))

    def _local_reply(self, user: str, spoken: str) -> None:
        result = guard_spoken_reply(spoken, self.facts, lang=self.language)
        text = result.text
        self._say(text)
        self._record(
            user,
            text,
            llm_invoked=False,
            source="rules",
            model=None,
            dropped_count=result.dropped_count,
            used_fallback=result.used_fallback,
        )
        self._remember(user, text)

    async def _model_reply(self, user: str) -> None:
        source, model = _provider_labels(self.llm)
        history = [dict(turn) for turn in self.history] or None
        self.llm_calls += 1
        try:
            raw = await _collect(
                self.llm,
                system=_system_instruction(self.language, self.facts),
                user=user,
                history=history,
                language=_BCP47[self.language],
            )
        except (LLMConfigurationError, LLMResponseError):
            self._local_reply(user, _LLM_ERROR[self.language])
            return
        result = guard_spoken_reply(raw, self.facts, lang=self.language)
        text = result.text
        self._say(text)
        self._record(
            user,
            text,
            llm_invoked=True,
            source=source,
            model=model,
            dropped_count=result.dropped_count,
            used_fallback=result.used_fallback,
        )
        self._remember(user, text)

    async def handle(self, line: str) -> bool:
        """Handle one input line. Return False when the session should stop."""
        if self._closed:
            return False
        text = line.strip()
        if not text:
            return True
        if text.casefold() in _QUIT:
            return False
        command = _lang_command(text)
        if command is not None:
            if command == "":
                self._local_reply(text, _LANG_USAGE[self.language])
            else:
                self.language = command
                self._local_reply(text, _SWITCH_ACK[self.language])
            return not self._closed
        requested = _intent_language(text)
        if requested is not None:
            self.language = requested
            if _is_pure_language_switch(text):
                self._local_reply(text, _SWITCH_ACK[self.language])
                return not self._closed
        refusal = check_money_refusal(text, language=self.language)
        if refusal is not None:
            self._local_reply(text, refusal)
            return not self._closed
        await self._model_reply(text)
        return not self._closed


async def run_session(
    lines: Iterable[str] | None = None,
    *,
    llm: LLMProvider | None = None,
    lang: str = "en",
    snapshot_dir: str | os.PathLike[str] | None = None,
    input_stream: TextIO | None = None,
    output_stream: TextIO | None = None,
    prompt_stream: TextIO | None = None,
    status_stream: TextIO | None = None,
) -> list[dict[str, Any]]:
    """Run a Captain chat and return one log record per Captain turn.

    ``lines`` scripts the session. When it is omitted, lines are read from
    ``input_stream`` (stdin by default) until EOF or ``/quit``. The fake
    provider is used when ``llm`` is omitted, so a test never opens the network.
    """
    provider = llm if llm is not None else build_provider("fake")
    output = output_stream if output_stream is not None else sys.stdout
    session = TextSession(
        llm=provider,
        lang=lang,
        snapshot_dir=snapshot_dir,
        output_stream=output,
        status_stream=status_stream,
    )
    session._note_snapshots()
    if not _write_line(output, f"Captain: {_GREETING[session.language]}\n"):
        return session.turns
    for line in _incoming(lines, input_stream, prompt_stream):
        if not await session.handle(line):
            break
    return session.turns


def _incoming(
    lines: Iterable[str] | None,
    input_stream: TextIO | None,
    prompt_stream: TextIO | None,
) -> Iterable[str]:
    if lines is not None:
        yield from lines
        return
    stream = input_stream if input_stream is not None else sys.stdin
    while True:
        if prompt_stream is not None and not _write_line(prompt_stream, "You: "):
            return
        line = stream.readline()
        if line == "":
            return
        yield line.rstrip("\r\n")


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.harness",
        description=(
            "Text-only Captain chat. The fake deterministic LLM is the default. "
            "Gemini is used only with --provider gemini (or HARNESS_PROVIDER=gemini) "
            "when GEMINI_API_KEY is set."
        ),
    )
    parser.add_argument("--lang", choices=("en", "fr"), default="en")
    parser.add_argument("--provider", choices=("fake", "gemini"), default=None)
    parser.add_argument(
        "--snapshot-dir",
        default=None,
        help="Snapshot JSON directory. Defaults to $SNAPSHOT_DIR, then packaged fixtures.",
    )
    return parser.parse_args(argv)


async def _cli(args: argparse.Namespace) -> None:
    llm = build_provider(args.provider)
    try:
        await run_session(
            llm=llm,
            lang=args.lang,
            snapshot_dir=args.snapshot_dir,
            input_stream=sys.stdin,
            output_stream=sys.stdout,
            prompt_stream=sys.stderr,
            status_stream=sys.stderr,
        )
    finally:
        closer = getattr(llm, "aclose", None)
        if closer is not None:
            await closer()


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for ``python -m voice_ai.harness``."""
    args = _parse_args(argv)
    try:
        asyncio.run(_cli(args))
    except KeyboardInterrupt:
        return 130
    except LLMConfigurationError as exc:
        print(exc, file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0
    return 0
