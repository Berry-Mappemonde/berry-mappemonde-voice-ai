"""Upstream tests never open a socket."""

from __future__ import annotations

import socket
import urllib.request
from collections.abc import Iterator

import httpx
import pytest


@pytest.fixture(autouse=True)
def block_network() -> Iterator[None]:
    """Refuse TCP, urllib, and httpx sends for every test in this package."""

    original_connect = socket.socket.connect
    original_create = socket.create_connection
    original_urlopen = urllib.request.urlopen
    original_send = httpx.Client.send

    def refuse(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise AssertionError("upstream tests must not open a socket")

    socket.socket.connect = refuse  # type: ignore[method-assign]
    socket.create_connection = refuse  # type: ignore[assignment]
    urllib.request.urlopen = refuse  # type: ignore[assignment]
    httpx.Client.send = refuse  # type: ignore[method-assign]
    try:
        yield
    finally:
        socket.socket.connect = original_connect  # type: ignore[method-assign]
        socket.create_connection = original_create  # type: ignore[assignment]
        urllib.request.urlopen = original_urlopen  # type: ignore[assignment]
        httpx.Client.send = original_send  # type: ignore[method-assign]
