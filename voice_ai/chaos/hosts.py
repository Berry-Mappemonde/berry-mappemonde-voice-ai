"""Submitted domains the chaos suite must never contact.

The host strings live on the evaluation grid. This module only aliases them,
so the rest of the package can refuse those hosts without repeating them.
"""

from __future__ import annotations

from voice_ai.eval.grid import SUBMITTED_DOMAINS

FORBIDDEN_HOSTS: tuple[str, ...] = tuple(SUBMITTED_DOMAINS)
