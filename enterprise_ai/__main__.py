"""Local CLI for the pinned public corpus. All results are JSON."""

from __future__ import annotations

import argparse
import json
import platform
import sqlite3
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from .evaluation import CASES, failures
from .index import Search, build, open_index
from .knowledge import STATUSES
from .public import head, read_corpus


def _benchmark(index: Search) -> dict:
    """Run only in this short-lived CLI process. Audit the measured loop."""
    events = []

    def observe(event: str, _args: tuple) -> None:
        if event.startswith("socket.") or event in {"subprocess.Popen", "os.system"}:
            events.append(event)

    sys.addaudithook(observe)
    samples = []
    returned = 0
    for i in range(1000):
        query = CASES[i % len(CASES)].question
        start = perf_counter_ns()
        hits = index.find(query)
        samples.append(perf_counter_ns() - start)
        returned += len(hits)
    if events:
        raise RuntimeError("external activity during benchmark, cost unknown")
    samples.sort()
    return {
        "queries": len(samples),
        "returned_passages": returned,
        "p50_ms": median(samples) / 1_000_000,
        "p95_ms": samples[949] / 1_000_000,
        "socket_or_process_events": len(events),
        "external_usd_per_1000_queries": 0,
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "platform": f"{sys.platform} {platform.machine()}",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path("build/enterprise-ai"))
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("build", help="build public.sqlite3 in a fresh directory")
    search = commands.add_parser("search", help="return exact cited passages")
    search.add_argument("query")
    search.add_argument("--status", choices=STATUSES)
    search.add_argument("--path")
    search.add_argument("--limit", type=int, default=5)
    commands.add_parser("evaluate", help="check the first citation for each fixed question")
    commands.add_parser("benchmark", help="measure 1,000 searches on a temporary index")
    args = parser.parse_args(argv)
    directory = args.directory
    try:
        commit = head()
        if args.action == "benchmark":
            corpus = read_corpus(commit)
            directory.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=directory) as tmp:
                path = build(Path(tmp), corpus)
                with open_index(Path(tmp), commit) as index:
                    result = index.summary() | {"index_bytes": path.stat().st_size}
                    result.update(_benchmark(index))
        else:
            if args.action == "build":
                build(directory, read_corpus(commit))
            with open_index(directory, commit) as index:
                result = index.summary()
                if args.action == "search":
                    hits = index.find(
                        args.query, status=args.status, path=args.path, limit=args.limit
                    )
                    result["passages"] = [asdict(p) | {"citation": p.citation} for p in hits]
                elif args.action == "evaluate":
                    result.update(questions=len(CASES), failures=failures(index))
    except (OSError, RuntimeError, ValueError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result.get("failures") else 0


if __name__ == "__main__":
    raise SystemExit(main())
