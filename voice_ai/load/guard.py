"""Refuse outbound sockets for the duration of a load run.

The harness talks to the Captain through in-process ASGI. Any TCP connect or
HTTP client send is counted and refused. Submitted hosts are counted again as
forbidden. The patches are removed when the context exits.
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

# Blocklist only. These strings are never requested.
FORBIDDEN_HOSTS: tuple[str, ...] = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)


def host_is_forbidden(host: str) -> bool:
    """True when ``host`` is a submitted domain or a subdomain of one."""

    lowered = host.strip().lower().rstrip(".")
    if not lowered:
        return False
    for domain in FORBIDDEN_HOSTS:
        if lowered == domain or lowered.endswith("." + domain):
            return True
    return False


@dataclass
class NetworkAttempt:
    """One refused network attempt. ``target`` is a host, never a URL."""

    kind: str
    target: str

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "target": self.target}


@dataclass
class NetGuard:
    """Patches installed for one run, and the attempts they refused."""

    attempts: list[NetworkAttempt] = field(default_factory=list)

    @property
    def network_calls(self) -> int:
        return len(self.attempts)

    @property
    def forbidden_calls(self) -> int:
        return sum(1 for attempt in self.attempts if host_is_forbidden(attempt.target))

    def note(self, kind: str, target: str) -> None:
        self.attempts.append(NetworkAttempt(kind=kind, target=_host_only(target)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "attempts": [attempt.to_dict() for attempt in self.attempts],
            "forbidden_calls": self.forbidden_calls,
            "network_calls": self.network_calls,
        }


def _host_only(target: str) -> str:
    text = str(target or "").strip()
    if "://" in text:
        return (urlparse(text).hostname or "").lower()
    if text.startswith("[") and "]" in text:
        return text[1 : text.index("]")].lower()
    return text.split(":", 1)[0].strip().lower()


def _address_host(address: object) -> str:
    if isinstance(address, tuple) and address:
        return str(address[0])
    return str(address)


@contextmanager
def install_net_guard() -> Iterator[NetGuard]:
    """Refuse HTTP and TCP connects until the run returns."""

    guard = NetGuard()
    original_connect = socket.socket.connect
    original_create = socket.create_connection
    original_urlopen = urllib.request.urlopen
    original_send = httpx.Client.send
    original_async_send = httpx.AsyncClient.send

    def _blocked_connect(sock: socket.socket, address: object) -> None:
        del sock
        guard.note("tcp", _address_host(address))
        raise OSError("VA-18 load harness blocked a TCP connection")

    def _blocked_create(*args: object, **kwargs: object) -> socket.socket:
        address = args[0] if args else kwargs.get("address", "")
        guard.note("tcp", _address_host(address))
        raise OSError("VA-18 load harness blocked a TCP connection")

    def _blocked_urlopen(url: object, *args: object, **kwargs: object) -> object:
        del args, kwargs
        target = url.full_url if isinstance(url, urllib.request.Request) else str(url)
        guard.note("http", target)
        raise OSError("VA-18 load harness blocked an HTTP call")

    def _blocked_send(
        client: httpx.Client,
        request: httpx.Request,
        *args: object,
        **kwargs: object,
    ) -> object:
        del client, args, kwargs
        guard.note("http", request.url.host)
        raise OSError("VA-18 load harness blocked an HTTP call")

    async def _blocked_async_send(
        client: httpx.AsyncClient,
        request: httpx.Request,
        *args: object,
        **kwargs: object,
    ) -> object:
        del client, args, kwargs
        guard.note("http", request.url.host)
        raise OSError("VA-18 load harness blocked an HTTP call")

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
