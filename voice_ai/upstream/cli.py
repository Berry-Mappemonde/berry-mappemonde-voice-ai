"""CLI for ``python -m voice_ai.upstream``.

``--check-dir`` only reads local JSON. ``--fetch-live`` is the only path that
constructs an HTTP client, and nothing in the test suite passes that flag.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from voice_ai.upstream.adapter import TIMEOUT, FetchResult, OfflineModeError
from voice_ai.upstream.allowlist import UpstreamViolation
from voice_ai.upstream.geo import PositionError
from voice_ai.upstream.integrity import SnapshotIntegrityChecker
from voice_ai.upstream.units import resolve_now


def main(argv: list[str] | None = None) -> int:
    """Check a snapshot directory. Exit 0 when both weather files are fresh."""

    parser = argparse.ArgumentParser(
        prog="python -m voice_ai.upstream",
        description=(
            "Check local sea_state.json and grib_summary.json for freshness, "
            "numeric bounds, and public Open-Meteo provenance. "
            "No network call is made unless --fetch-live is set."
        ),
    )
    parser.add_argument(
        "--check-dir",
        required=True,
        help="Snapshot directory. Pass $SNAPSHOT_DIR. This flag is not read from the environment.",
    )
    parser.add_argument(
        "--now",
        default=None,
        help="UTC ISO-8601 clock for the freshness check. Defaults to the current UTC time.",
    )
    parser.add_argument(
        "--max-age-hours",
        type=float,
        default=6.0,
        help="Freshness budget in hours. Default is one 6-hour GFS cycle.",
    )
    parser.add_argument(
        "--fetch-live",
        action="store_true",
        help=(
            "Opt in to one public Open-Meteo GET for the current GFS cycle, "
            "then run the offline check. Omitted by default."
        ),
    )
    parser.add_argument("--latitude", type=float, default=None)
    parser.add_argument("--longitude", type=float, default=None)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        if code in (None, 0):
            return 0
        return int(code)

    if args.max_age_hours <= 0:
        sys.stderr.write("max-age-hours must be positive\n")
        return 2
    try:
        moment: datetime | None = resolve_now(args.now) if args.now else None
    except (TypeError, ValueError):
        sys.stderr.write("now is not a UTC timestamp\n")
        return 2

    fetch_result: FetchResult | None = None
    network = "offline"
    if args.fetch_live:
        if args.latitude is None or args.longitude is None:
            sys.stderr.write("latitude and longitude are required for a live fetch\n")
            return 2
        try:
            fetch_result = _run_live(
                args.check_dir,
                latitude=args.latitude,
                longitude=args.longitude,
                now=moment,
            )
        except (OfflineModeError, PositionError, UpstreamViolation, OSError) as exc:
            sys.stderr.write(f"{exc.__class__.__name__}: snapshot check failed\n")
            return 2
        network = "live"

    try:
        report = SnapshotIntegrityChecker(
            max_age_hours=args.max_age_hours,
            now=moment,
        ).check_dir(args.check_dir)
    except ValueError:
        sys.stderr.write("snapshot check failed\n")
        return 2

    payload = report.to_dict()
    payload["network"] = network
    if fetch_result is None:
        payload["fetch"] = None
    else:
        payload["fetch"] = {
            "network_calls": fetch_result.network_calls,
            "reason": fetch_result.reason,
            "status": fetch_result.status,
        }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
    if fetch_result is not None and fetch_result.status in {"blocked", "failed"}:
        return 1
    return 0 if report.ok else 1


def _run_live(
    directory: str,
    *,
    latitude: float,
    longitude: float,
    now: datetime | None,
) -> FetchResult:
    """Opt-in HTTP client. Not called unless ``--fetch-live`` was set."""

    import httpx

    from voice_ai.upstream.adapter import OpenMeteoMarineAdapter

    timeout = httpx.Timeout(
        connect=TIMEOUT.connect,
        read=TIMEOUT.read,
        write=TIMEOUT.write,
        pool=TIMEOUT.pool,
    )
    adapter = OpenMeteoMarineAdapter()
    with httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        return adapter.fetch_live(
            directory,
            latitude=latitude,
            longitude=longitude,
            now=now,
            client=client,
            allow_network=True,
        )
