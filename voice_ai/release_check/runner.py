"""Run every offline release gate."""

from __future__ import annotations

from pathlib import Path

from voice_ai.release_check.domains import check_domains
from voice_ai.release_check.expedition import check_expedition
from voice_ai.release_check.model import Report
from voice_ai.release_check.money import check_money
from voice_ai.release_check.packaging import check_packaging
from voice_ai.release_check.provenance import check_provenance


def default_root(start: Path | None = None) -> Path:
    """Repository root: a directory that holds ``pyproject.toml`` and ``voice_ai/``.

    The working directory wins when it is inside the tree. Otherwise the search
    starts at this file, so ``python -m voice_ai.release_check`` finds the
    checkout that contains the package.
    """

    seeds: list[Path] = []
    if start is not None:
        seeds.append(start)
    seeds.append(Path.cwd())
    seeds.append(Path(__file__).resolve())
    for seed in seeds:
        current = seed.resolve()
        points = [current] if current.is_dir() else []
        points.extend(current.parents)
        for candidate in points:
            if (candidate / "pyproject.toml").is_file() and (candidate / "voice_ai").is_dir():
                return candidate
    return Path.cwd().resolve()


def run_release_check(root: Path | None = None, *, exclude_self: bool = True) -> Report:
    """Run the five gates. ``network_calls`` is 0 because no socket is opened."""

    resolved = (root if root is not None else default_root()).resolve()
    gates = (
        check_domains(resolved),
        check_money(resolved),
        check_expedition(resolved),
        check_packaging(resolved, exclude_self=exclude_self),
        check_provenance(resolved),
    )
    return Report(root=str(resolved), gates=gates, network_calls=0)
