"""Count and refuse network attempts during the persona harness.

The guard patches connect and HTTP entry points for the duration of a check.
A blocked attempt is counted and raised before any packet is sent. Hosts that
must never be contacted are listed only in ``FORBIDDEN_HOSTS``.
"""

from __future__ import annotations

import http.client
import socket
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from urllib.parse import urlparse

# Spoken code and docs must not repeat these names outside this tuple.
FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
    "twilio.com",
    "elevenlabs.io",
)


def host_is_forbidden(host: str) -> bool:
    """True when ``host`` is a forbidden host or a subdomain of one."""
    lowered = str(host or "").strip().lower().rstrip(".")
    if not lowered:
        return False
    for name in FORBIDDEN_HOSTS:
        if lowered == name or lowered.endswith("." + name):
            return True
    return False


@dataclass
class NetGuard:
    """Attempts blocked while the guard is installed."""

    attempts: list[tuple[str, str]] = field(default_factory=list)

    @property
    def network_calls(self) -> int:
        return len(self.attempts)

    @property
    def forbidden_calls(self) -> int:
        return sum(1 for _kind, host in self.attempts if host_is_forbidden(host))

    def note(self, kind: str, target: object) -> None:
        self.attempts.append((kind, _host_only(target)))


def _host_only(target: object) -> str:
    if isinstance(target, tuple) and target:
        return _host_only(target[0])
    text = str(target or "").strip()
    if "://" in text:
        return (urlparse(text).hostname or "").lower()
    if text.startswith("[") and "]" in text:
        return text[1 : text.index("]")].lower()
    return text.split(":", 1)[0].strip().lower()


@contextmanager
def install_persona_net_guard() -> Iterator[NetGuard]:
    """Refuse TCP and HTTP connects until the check returns."""
    guard = NetGuard()
    original_connect = socket.socket.connect
    original_create = socket.create_connection
    original_urlopen = urllib.request.urlopen
    original_http = http.client.HTTPConnection.connect
    original_https = http.client.HTTPSConnection.connect

    def _blocked_connect(sock: socket.socket, address: object) -> None:
        del sock
        guard.note("tcp", address)
        raise OSError("persona harness blocked a TCP connection")

    def _blocked_create(*args: object, **kwargs: object) -> socket.socket:
        address = args[0] if args else kwargs.get("address", "")
        guard.note("tcp", address)
        raise OSError("persona harness blocked a TCP connection")

    def _blocked_urlopen(url: object, *args: object, **kwargs: object) -> object:
        del args, kwargs
        target: object = url.full_url if isinstance(url, urllib.request.Request) else url
        guard.note("http", target)
        raise OSError("persona harness blocked an HTTP call")

    def _blocked_client_connect(client: http.client.HTTPConnection) -> None:
        guard.note("http", getattr(client, "host", ""))
        raise OSError("persona harness blocked an HTTP call")

    socket.socket.connect = _blocked_connect  # type: ignore[method-assign]
    socket.create_connection = _blocked_create  # type: ignore[assignment]
    urllib.request.urlopen = _blocked_urlopen  # type: ignore[assignment]
    http.client.HTTPConnection.connect = _blocked_client_connect  # type: ignore[method-assign]
    http.client.HTTPSConnection.connect = _blocked_client_connect  # type: ignore[method-assign]
    try:
        yield guard
    finally:
        socket.socket.connect = original_connect  # type: ignore[method-assign]
        socket.create_connection = original_create  # type: ignore[assignment]
        urllib.request.urlopen = original_urlopen  # type: ignore[assignment]
        http.client.HTTPConnection.connect = original_http  # type: ignore[method-assign]
        http.client.HTTPSConnection.connect = original_https  # type: ignore[method-assign]
