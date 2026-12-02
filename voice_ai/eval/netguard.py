"""Block every socket this process might open while the suite is running.

The evaluation must not call the network. Submitted domains are refused by
``assert_public_upstream`` before any DNS lookup. This guard is a second
lock: if a library still tries to connect, the attempt is counted and the
socket is not opened.
"""

from __future__ import annotations

import socket
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

from voice_ai.eval.grid import SUBMITTED_DOMAINS


def host_is_submitted(host: str) -> bool:
    """True when ``host`` is one of the submitted domains or a subdomain of one."""
    lowered = host.strip().lower().rstrip(".")
    if not lowered:
        return False
    for domain in SUBMITTED_DOMAINS:
        if lowered == domain or lowered.endswith("." + domain):
            return True
    return False


@dataclass
class NetworkAttempt:
    """One blocked network attempt. The target is a host, never a full URL."""

    kind: str
    target: str

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "target": self.target}


@dataclass
class NetGuard:
    """Installed patches and the attempts they blocked."""

    attempts: list[NetworkAttempt] = field(default_factory=list)

    @property
    def network_calls(self) -> int:
        return len(self.attempts)

    @property
    def forbidden_calls(self) -> int:
        return sum(1 for attempt in self.attempts if host_is_submitted(attempt.target))

    def note(self, kind: str, target: str) -> None:
        host = _host_only(target)
        self.attempts.append(NetworkAttempt(kind=kind, target=host))

    def to_dict(self) -> dict[str, Any]:
        return {
            "attempts": [attempt.to_dict() for attempt in self.attempts],
            "forbidden_calls": self.forbidden_calls,
            "network_calls": self.network_calls,
        }


def _host_only(target: str) -> str:
    text = str(target or "").strip()
    if "://" in text:
        host = urlparse(text).hostname or ""
        return host.lower()
    if text.startswith("[") and "]" in text:
        return text[1 : text.index("]")].lower()
    return text.split(":", 1)[0].strip().lower()


@contextmanager
def install_net_guard() -> Iterator[NetGuard]:
    """Refuse HTTP and TCP connects until the suite returns."""
    guard = NetGuard()
    original_connect = socket.socket.connect
    original_create = socket.create_connection
    original_urlopen = urllib.request.urlopen
    original_send = httpx.Client.send
    original_async_send = httpx.AsyncClient.send

    def _blocked_connect(sock: socket.socket, address: object) -> None:
        del sock
        guard.note("tcp", _address_host(address))
        raise OSError("VA-12 eval blocked a TCP connection")

    def _blocked_create(*args: object, **kwargs: object) -> socket.socket:
        address = args[0] if args else kwargs.get("address", "")
        guard.note("tcp", _address_host(address))
        raise OSError("VA-12 eval blocked a TCP connection")

    def _blocked_urlopen(url: object, *args: object, **kwargs: object) -> object:
        guard.note("http", _url_host(url))
        raise OSError("VA-12 eval blocked an HTTP call")

    def _blocked_send(client: httpx.Client, request: httpx.Request, *args: object, **kwargs: object):
        del client, args, kwargs
        guard.note("http", request.url.host)
        raise OSError("VA-12 eval blocked an HTTP call")

    async def _blocked_async_send(
        client: httpx.AsyncClient,
        request: httpx.Request,
        *args: object,
        **kwargs: object,
    ):
        del client, args, kwargs
        guard.note("http", request.url.host)
        raise OSError("VA-12 eval blocked an HTTP call")

    socket.socket.connect = _blocked_connect  # type: ignore[method-assign]
    socket.create_connection = _blocked_create  # type: ignore[assignment]
    urllib.request.urlopen = _blocked_urlopen  # type: ignore[assignment]
    httpx.Client.send = _blocked_send  # type: ignore[method-assign]
    httpx.AsyncClient.send = _blocked_async_send  # type: ignore[method-assign]
    try:
        yield guard
    finally:
        socket.socket.connect = original_connect  # type: ignore[method-assign]
        socket.create_connection = original_create  # type: ignore[assignment]
        urllib.request.urlopen = original_urlopen  # type: ignore[assignment]
        httpx.Client.send = original_send  # type: ignore[method-assign]
        httpx.AsyncClient.send = original_async_send  # type: ignore[method-assign]


def _address_host(address: object) -> str:
    if isinstance(address, tuple) and address:
        return str(address[0])
    return str(address)


def _url_host(url: object) -> str:
    if isinstance(url, urllib.request.Request):
        return url.full_url
    return str(url)
