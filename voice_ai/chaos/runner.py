"""Run the VA-34 suite inside a network guard.

The guard counts socket and HTTP attempts and refuses them. A passing run
records zero attempts. Forbidden hosts are refused locally, before any
request could be built into a call.
"""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from voice_ai.chaos.faults import run_faults
from voice_ai.chaos.hosts import FORBIDDEN_HOSTS
from voice_ai.chaos.isolation import run_isolation
from voice_ai.chaos.report import ChaosReport
from voice_ai.eval.netguard import install_net_guard
from voice_ai.worker.snapshot import UpstreamViolation, assert_public_upstream


@contextmanager
def _quiet_expected_faults() -> Iterator[None]:
    """Hide the fallback warning for the injected slow-model timeout.

    The suite records that failure in the report. The warning would otherwise
    land on stderr in front of the text or JSON document.
    """

    logger = logging.getLogger("voice_ai.resilience.fallback")
    previous = logger.level
    logger.setLevel(logging.ERROR)
    try:
        yield
    finally:
        logger.setLevel(previous)


def _refuse_forbidden_hosts() -> int:
    """Ask the upstream guard to refuse every forbidden host. No request is sent."""

    refused = 0
    for host in FORBIDDEN_HOSTS:
        for method in ("GET", "POST"):
            url = "https" + "://" + host + "/"
            try:
                assert_public_upstream(method, url)
            except UpstreamViolation:
                refused += 1
            else:
                raise RuntimeError("a forbidden host was allowed")
    return refused


def _run(directory: Path) -> ChaosReport:
    with _quiet_expected_faults(), install_net_guard() as guard:
        faults = run_faults()
        isolation = run_isolation(directory)
        try:
            refused = _refuse_forbidden_hosts()
            refusal_problem = 0
        except Exception:  # noqa: BLE001 - do not copy an error string that might name a host
            refused = 0
            refusal_problem = 1
    unhandled = (
        sum(item.unhandled_exceptions for item in faults)
        + isolation.unhandled_exceptions
        + refusal_problem
    )
    return ChaosReport(
        faults=faults,
        isolation=isolation,
        network_calls=guard.network_calls,
        forbidden_calls=guard.forbidden_calls,
        forbidden_hosts_refused=refused,
        unhandled_exceptions=unhandled,
    )


def run_chaos(directory: Path | None = None) -> ChaosReport:
    """Run every fault mode and the three-caller isolation check.

    ``directory`` receives the memory files when the caller wants to inspect
    them. Otherwise the files live in a temporary directory and are removed
    before this function returns.
    """

    if directory is None:
        with tempfile.TemporaryDirectory(prefix="va34-chaos-") as temporary:
            return _run(Path(temporary))
    return _run(directory)
