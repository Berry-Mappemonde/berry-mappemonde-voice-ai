"""VA-22 submission pack: the three docs stay factual, local, and link-clean."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
DOCS = (
    ROOT / "docs" / "DEVPOST-SUBMISSION-DRAFT.md",
    ROOT / "docs" / "JUDGE-PLAYBOOK.md",
    ROOT / "docs" / "MERGE-AND-RELEASE-RUNBOOK.md",
)
DEVPOST = DOCS[0]
JUDGE_TEXTS = (
    DEVPOST,
    ROOT / "docs" / "JUDGE-PLAYBOOK.md",
    ROOT / "docs" / "DEMO-SCRIPT.md",
    ROOT / "docs" / "VA-35-DEVPOST-SUBMISSION-PACK.md",
)
_CONDITIONAL_DATE = re.compile(
    r"[Ee]nvisaged from 15 May 2027(?: \(`?2027-05-15`?\))?, once the boat is financed"
)

# Same shapes as tests/test_deploy_config.py. Names of environment variables are
# allowed. A value pasted after one of these labels is not.
_SECRET_RES = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bsk_live_[0-9A-Za-z]+\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAC[0-9a-fA-F]{32}\b"),
    re.compile(
        r"(?i)(?:api[_-]?key|auth[_-]?token|secret|password)\s*[=:]\s*['\"]?[A-Za-z0-9_\-]{12,}"
    ),
    re.compile(r"(?i)\b(?:auth[_-]?token|api[_-]?key)\b.{0,40}\b[0-9a-f]{32}\b"),
)

# Affirmative claims that a phone payment already happened. Refusal copy
# ("cannot take a payment") does not match.
_PAYMENT_CLAIM = re.compile(
    r"(?i)\b("
    r"payment\s+(succeeded|was\s+taken|was\s+accepted|was\s+processed)|"
    r"took\s+a\s+payment|"
    r"accepted\s+(a\s+)?(payment|donation|card)|"
    r"processed\s+(a\s+)?payment|"
    r"charged\s+(the\s+)?(card|caller)|"
    r"live\s+production\s+payment|"
    r"paid\s+by\s+(phone|voice)|"
    r"payment\s+by\s+phone\s+(works|succeeded|completed)"
    r")\b"
)
_NEGATION = re.compile(
    r"(?i)\b("
    r"never|not|no|zero|without|cannot|can't|refuse|refuses|refused|refusal|"
    r"pending|does\s+not|do\s+not|is\s+not|are\s+not"
    r")\b"
)

_INLINE_LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(([^)]+)\)")
_IMAGE_LINK = re.compile(r"!\[[^\]\n]*\]\(([^)]+)\)")
_REF_LINK = re.compile(r"(?m)^[ ]{0,3}\[[^\]\n]+\]:[ \t]+(\S+)")
_FENCE = re.compile(r"```.*?```", re.DOTALL)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_submission_docs_exist_and_are_non_empty():
    for path in DOCS:
        assert path.is_file(), path.name
        text = _read(path).strip()
        assert text, path.name
        assert len(text) > 400, path.name


def test_submission_docs_state_p0_3_expedition_facts():
    for path in DOCS:
        text = _read(path)
        assert "38,747" in text, path.name
        assert ("2027-05-15" in text) or ("15 May 2027" in text), path.name
        assert "2026 virtual simulation" in text, path.name
        assert "crew of 6" in text, path.name


def test_judge_texts_never_give_the_departure_date_without_its_condition():
    for path in JUDGE_TEXTS:
        text, conditional = _CONDITIONAL_DATE.subn("", _read(path))
        assert conditional, path.name
        assert "15 May 2027" not in text and "2027-05-15" not in text, path.name


def test_submission_docs_have_no_secret_like_tokens():
    for path in DOCS:
        text = _read(path)
        for pattern in _SECRET_RES:
            match = pattern.search(text)
            assert match is None, f"{path.name} matches {pattern.pattern}: {match.group(0)!r}"


def test_submission_docs_do_not_claim_a_live_phone_payment():
    for path in DOCS:
        for line_number, line in enumerate(_read(path).splitlines(), start=1):
            if _NEGATION.search(line):
                continue
            match = _PAYMENT_CLAIM.search(line)
            assert match is None, f"{path.name}:{line_number} claims a phone payment: {line.strip()}"


def test_devpost_draft_marks_pending_live_demos():
    text = _read(DEVPOST)
    assert text.count("[PENDING LIVE DEMO]") >= 3
    assert "Q1" in text
    assert "Q2" in text
    assert "Q3" in text
    for command in (
        "python -m pytest",
        "python -m voice_ai.eval",
        "python -m voice_ai.load",
        "python -m voice_ai.audio_sim",
        "/demo",
        "voice_ai.demo_ui",
    ):
        assert command in _read(DOCS[1]), command
    runbook = _read(DOCS[2])
    assert "voice_ai.orchestrator.app:app" in runbook
    assert "dev/voice-ai" in runbook
    for package in (
        "voice_ai.security",
        "voice_ai.voice",
        "voice_ai.demo_ui",
        "voice_ai.load",
        "voice_ai.offline_pack",
        "voice_ai.audio_sim",
    ):
        assert package in runbook


def test_submission_docs_have_no_broken_relative_links():
    for path in DOCS:
        body = _FENCE.sub("", _read(path))
        raw_targets = (
            [match.group(1) for match in _INLINE_LINK.finditer(body)]
            + [match.group(1) for match in _IMAGE_LINK.finditer(body)]
            + [match.group(1) for match in _REF_LINK.finditer(body)]
        )
        for raw in raw_targets:
            target = _destination(raw)
            if _is_external(target):
                continue
            relative = target.split("#", 1)[0].split("?", 1)[0]
            relative = unquote(relative)
            if relative == "":
                continue
            resolved = (path.parent / relative).resolve()
            try:
                resolved.relative_to(ROOT)
            except ValueError:
                raise AssertionError(f"{path.name} links outside the repo: {raw}") from None
            assert resolved.is_file(), f"{path.name} broken relative link: {raw}"


def _destination(raw: str) -> str:
    target = raw.strip()
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1].strip()
    if " " in target:
        target = target.split()[0]
    return target


def _is_external(target: str) -> bool:
    lowered = target.lower()
    return lowered.startswith(("http://", "https://", "mailto:", "tel:")) or target.startswith("#")
