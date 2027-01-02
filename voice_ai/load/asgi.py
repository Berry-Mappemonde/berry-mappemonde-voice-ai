"""In-process ASGI client for the Captain app.

WebSocket sends can be paced. After each text frame the server waits until
the harness releases it, so a barge-in or a cursor freeze happens on an
exact sentence instead of racing the event loop. HTTP and WebSocket both
stay inside the process: no port is bound.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any, Self
from urllib.parse import quote

from voice_ai.app.twiml import WELCOME_GREETING
from voice_ai.narration.events import decode_sse

FRAME_TIMEOUT_S = 5.0


def http_scope(path: str, *, query: str = "", port: int = 50000) -> dict[str, Any]:
    """ASGI HTTP scope aimed at the in-process app."""

    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query.encode("ascii"),
        "headers": [(b"host", b"testserver"), (b"accept", b"*/*")],
        "client": ("127.0.0.1", port),
        "server": ("testserver", 80),
        "root_path": "",
        "state": {},
    }


def websocket_scope(query: str, port: int) -> dict[str, Any]:
    """ASGI WebSocket scope for ``/ws``."""

    return {
        "type": "websocket",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "scheme": "ws",
        "path": "/ws",
        "raw_path": b"/ws",
        "query_string": query.encode("ascii"),
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", port),
        "server": ("testserver", 80),
        "root_path": "",
        "subprotocols": [],
        "state": {},
    }


class InProcessSocket:
    """One Conversation Relay socket driven without a listening port."""

    def __init__(self, app: Any, *, pace: bool, port: int) -> None:
        self._app = app
        self._pace = pace
        self._port = port
        self.frames: list[dict[str, Any]] = []
        self.error: BaseException | None = None
        self._incoming: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._outgoing: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._ack = asyncio.Event()
        self._cancels = 0
        self._cancelled = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._closed = False

    async def __aenter__(self) -> Self:
        token = self._app.state.tokens.issue()
        scope = websocket_scope("token=" + quote(token, safe=""), self._port)
        self._task = asyncio.create_task(self._drive(scope), name=f"va18-ws-{self._port}")
        self._incoming.put_nowait({"type": "websocket.connect"})
        message = await self._next_message()
        if message.get("type") != "websocket.accept":
            raise RuntimeError("conversation relay rejected the socket")
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: object,
    ) -> bool:
        del exc_type, exc, traceback
        await self.aclose()
        return False

    def send_json(self, payload: dict[str, object]) -> None:
        """Queue one client frame. The call does not yield."""

        self._incoming.put_nowait(
            {
                "type": "websocket.receive",
                "text": json.dumps(payload, ensure_ascii=False),
            }
        )

    def release(self) -> None:
        """Let a paced server send continue past the frame just read."""

        if self._pace:
            self._ack.set()

    async def next_frame(self, timeout: float = FRAME_TIMEOUT_S) -> dict[str, Any]:
        """Return the next JSON object the Captain sent."""

        message = await self._next_message(timeout)
        kind = message.get("type")
        if kind == "websocket.close":
            raise RuntimeError("voice socket closed by the captain")
        if kind != "websocket.send":
            raise RuntimeError("unexpected voice frame")
        text = message.get("text")
        if not isinstance(text, str):
            raise TypeError("voice frame was not text")
        payload = json.loads(text)
        if not isinstance(payload, dict):
            raise TypeError("voice frame was not an object")
        self.frames.append(payload)
        return payload

    def hear_greeting(self) -> None:
        """Let the welcome greeting finish, then start to talk."""

        self.send_json({"type": "interrupt", "utteranceUntilInterrupt": WELCOME_GREETING})

    async def play_until(self, sentences: int) -> None:
        """Hear the greeting and ``sentences`` film lines, then talk over the film."""

        if sentences < 1:
            raise ValueError("sentences must be positive")
        heard = [WELCOME_GREETING]
        seen = 0
        while seen < sentences:
            frame = await self.next_frame()
            if frame.get("type") == "text":
                heard.append(str(frame.get("token") or ""))
                if frame.get("last") is True:
                    seen += 1
            if seen >= sentences:
                await self.interrupt_held(" ".join(heard))
                return
            self.release()

    async def read_reply(self) -> str:
        """Read one answer, including its closing frame."""

        parts: list[str] = []
        for _ in range(40):
            frame = await self.next_frame()
            # Keep the presentation in the trace but wait for the actual answer.
            if frame.get("preemptible") is False:
                self.release()
                continue
            if frame.get("type") == "text":
                token = frame.get("token")
                if isinstance(token, str):
                    parts.append(token)
                if frame.get("last") is True:
                    self.release()
                    return "".join(parts)
            self.release()
        raise TimeoutError("voice reply exceeded 40 frames")

    async def ask(self, prompt: dict[str, object]) -> str:
        """Send a prompt, read the answer, and stop the resumed film."""

        self.send_json(prompt)
        text = await self.read_reply()
        if self._pace:
            await self.interrupt_held("")
            self.discard_queued()
        return text

    async def interrupt_held(self, utterance: str) -> None:
        """Interrupt while the server is blocked on the frame just delivered."""

        before = self._cancels
        self.send_json({"type": "interrupt", "utteranceUntilInterrupt": utterance})
        await self.wait_cancelled(before)

    async def wait_cancelled(self, before: int) -> None:
        if self._cancels <= before:
            try:
                await asyncio.wait_for(self._cancelled.wait(), timeout=FRAME_TIMEOUT_S)
            except TimeoutError:
                raise TimeoutError("held narration was not cancelled") from None
        self._cancelled.clear()

    def discard_queued(self) -> None:
        """Drop frames already queued by a cancelled send. Do not release them."""

        while True:
            try:
                message = self._outgoing.get_nowait()
            except asyncio.QueueEmpty:
                return
            text = message.get("text")
            if message.get("type") == "websocket.send" and isinstance(text, str):
                payload = json.loads(text)
                if isinstance(payload, dict):
                    self.frames.append(payload)

    async def drain(self, timeout: float = 0.05) -> None:
        """Read frames that are already queued, then stop at the first gap."""

        while True:
            try:
                await self.next_frame(timeout=timeout)
            except TimeoutError:
                return

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._incoming.put_nowait({"type": "websocket.disconnect", "code": 1000})
        task = self._task
        if task is None:
            return
        try:
            await asyncio.wait_for(task, timeout=FRAME_TIMEOUT_S)
        except TimeoutError:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        except Exception as exc:  # noqa: BLE001 - a failed socket must still close
            self.error = exc

    async def _drive(self, scope: dict[str, Any]) -> None:
        await self._app(scope, self._receive, self._send)

    async def _receive(self) -> dict[str, Any]:
        return await self._incoming.get()

    async def _send(self, message: dict[str, Any]) -> None:
        if self._pace and message.get("type") == "websocket.send":
            event = self._ack
            self._outgoing.put_nowait(message)
            try:
                await event.wait()
            except asyncio.CancelledError:
                self._cancels += 1
                self._cancelled.set()
                raise
            finally:
                if self._ack is event:
                    self._ack = asyncio.Event()
            return
        self._outgoing.put_nowait(message)

    async def _next_message(self, timeout: float = FRAME_TIMEOUT_S) -> dict[str, Any]:
        if self._task is None:
            raise RuntimeError("socket is not open")
        getter = asyncio.create_task(self._outgoing.get())
        try:
            done, _pending = await asyncio.wait(
                {getter, self._task},
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
        except asyncio.CancelledError:
            getter.cancel()
            raise
        if getter not in done:
            getter.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await getter
            if self._task.done():
                error = self._task.exception()
                raise RuntimeError("voice socket ended") from error
            raise TimeoutError("timed out waiting for a voice frame")
        message = getter.result()
        if not isinstance(message, dict):
            raise TypeError("voice socket returned a non-object")
        return message


class EventStream:
    """SSE ``/events`` reader. Cancelling it unsubscribes the narration bus.

    ``session_id`` selects one forked call (``/events?session_id=``). Omitting
    it reads the parent captain's bus and nothing from the other sessions.
    """

    def __init__(self, app: Any, *, session_id: str | None = None, port: int = 50001) -> None:
        self._app = app
        self.session_id = session_id
        self._port = port
        self.status = 0
        self.events: list[dict[str, Any]] = []
        self.decode_errors = 0
        self._chunks: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._disconnect = asyncio.Event()
        self._request_sent = False
        self._drive_task: asyncio.Task[None] | None = None
        self._parse_task: asyncio.Task[None] | None = None

    async def __aenter__(self) -> Self:
        self._drive_task = asyncio.create_task(self._drive(), name="va18-sse")
        self._parse_task = asyncio.create_task(self._parse(), name="va18-sse-parse")
        for _ in range(50):
            if self.status:
                break
            await asyncio.sleep(0)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: object,
    ) -> bool:
        del exc_type, exc, traceback
        self._disconnect.set()
        for task in (self._drive_task, self._parse_task):
            if task is None:
                continue
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        return False

    async def _drive(self) -> None:
        query = ""
        if self.session_id is not None:
            query = "session_id=" + quote(self.session_id, safe="")
        await self._app(http_scope("/events", query=query, port=self._port), self._receive, self._send)

    async def _receive(self) -> dict[str, Any]:
        if not self._request_sent:
            self._request_sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await self._disconnect.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message: dict[str, Any]) -> None:
        if message.get("type") == "http.response.start":
            self.status = int(message.get("status") or 0)
            return
        if message.get("type") != "http.response.body":
            return
        body = message.get("body") or b""
        if body:
            self._chunks.put_nowait(body)
        if not message.get("more_body", False):
            self._chunks.put_nowait(None)

    async def _parse(self) -> None:
        buffer = ""
        while True:
            chunk = await self._chunks.get()
            if chunk is None:
                return
            buffer += chunk.decode("utf-8")
            while "\n\n" in buffer:
                frame, buffer = buffer.split("\n\n", 1)
                if not frame.strip():
                    continue
                try:
                    event = decode_sse(frame + "\n\n")
                except (TypeError, ValueError, json.JSONDecodeError):
                    self.decode_errors += 1
                    continue
                self.events.append(
                    {
                        "type": event.type,
                        "chapter_id": event.chapter_id,
                        "sentence_index": event.sentence_index,
                        "lang": event.lang,
                    }
                )


@asynccontextmanager
async def serve(app: Any) -> AsyncIterator[None]:
    """Run the FastAPI lifespan for an in-process load run."""

    started = False
    shutdown = asyncio.Event()
    ready = asyncio.Event()
    failed: list[str] = []

    async def receive() -> dict[str, str]:
        nonlocal started
        if not started:
            started = True
            return {"type": "lifespan.startup"}
        await shutdown.wait()
        return {"type": "lifespan.shutdown"}

    async def send(message: dict[str, Any]) -> None:
        kind = message.get("type")
        if kind == "lifespan.startup.complete":
            ready.set()
        elif kind == "lifespan.startup.failed":
            failed.append(str(message.get("message") or "startup failed"))
            ready.set()
        elif kind == "lifespan.shutdown.failed":
            failed.append(str(message.get("message") or "shutdown failed"))

    scope = {
        "type": "lifespan",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "state": {},
    }
    task = asyncio.create_task(app(scope, receive, send), name="va18-lifespan")
    try:
        await asyncio.wait_for(ready.wait(), timeout=FRAME_TIMEOUT_S)
    except TimeoutError:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        raise RuntimeError("captain app did not start") from None
    if failed:
        shutdown.set()
        await task
        raise RuntimeError("captain app failed to start")
    try:
        yield
    finally:
        shutdown.set()
        try:
            await asyncio.wait_for(task, timeout=FRAME_TIMEOUT_S)
        except TimeoutError:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


async def request_json(app: Any, path: str) -> tuple[int, dict[str, Any]]:
    """GET one JSON path and return ``(status, body)``."""

    status = 0
    body = bytearray()

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status
        if message.get("type") == "http.response.start":
            status = int(message.get("status") or 0)
        elif message.get("type") == "http.response.body":
            chunk = message.get("body") or b""
            body.extend(chunk)

    await app(http_scope(path, port=50002), receive, send)
    if not body:
        return status, {}
    payload = json.loads(body.decode("utf-8"))
    if not isinstance(payload, dict):
        raise TypeError("JSON response was not an object")
    return status, payload


def iter_text(frames: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Yield text frames from a captured socket."""

    for frame in frames:
        if frame.get("type") == "text":
            yield frame
