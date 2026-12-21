"""Every string the /call page shows has a French version.

The page keeps English in its markup and script and switches to French through
one table, ``FR``, keyed by the English text. These tests read the page source
and fail when a visible string (markup text, an aria-label the page translates,
or a status line or label the script puts on screen) has no entry there.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

PAGE = Path(__file__).resolve().parents[2] / "voice_ai" / "webrtc" / "page.html"

# Shown as is in both languages: language codes, the clock, story lengths, the dots.
NEUTRAL = {"EN", "FR", "0:00", "2 min", "3 min", "5 min", "10 min", "."}

_LITERAL = r"'((?:[^'\\]|\\.)*)'"
# The script's string sinks: what these are called with ends up on screen.
_SINKS = ("say", "announce", "showCall", "showVoice")


def _page() -> str:
    return PAGE.read_text(encoding="utf-8")


def _script(page: str) -> str:
    inline = re.findall(r"<script>(.*?)</script>", page, re.DOTALL)
    assert len(inline) == 1, "expected one inline script"
    return inline[0]


def _french_table(script: str) -> dict[str, str]:
    body = re.search(r"const FR = \{(.*?)\n    \};", script, re.DOTALL)
    assert body, "FR table not found"
    table = {}
    for line in body.group(1).splitlines():
        entry = re.match(rf"\s*(?:{_LITERAL}|(\w+)):\s*{_LITERAL},?\s*$", line)
        if entry:
            table[entry.group(1) or entry.group(2)] = entry.group(3)
    return table


class _VisibleText(HTMLParser):
    """Text nodes of <title> and <body>, and the aria-labels marked data-say-label."""

    def __init__(self) -> None:
        super().__init__()
        self.strings: list[str] = []
        self.labels: list[str] = []
        self._skip = 0
        self._head = False
        self._title = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag in ("script", "style"):
            self._skip += 1
        self._head = self._head or tag == "head"
        self._title = tag == "title"
        if "data-say-label" in attributes:
            self.labels.append(attributes["aria-label"])

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip -= 1
        if tag == "head":
            self._head = False
        self._title = False

    def handle_data(self, data):
        text = " ".join(data.split())
        if text and not self._skip and (self._title or not self._head):
            self.strings.append(text)


def _visible_markup(page: str) -> _VisibleText:
    parser = _VisibleText()
    parser.feed(page)
    return parser


def _script_strings(script: str) -> set[str]:
    """English strings the script shows: state lines and labels, constants, sink arguments."""
    found = set(re.findall(rf"\b(?:text|label):\s*{_LITERAL}", script))
    found |= set(re.findall(rf"\bconst [A-Z_]+ = {_LITERAL};", script))
    found |= set(re.findall(rf"\bstartCountdown\([^,]+,\s*{_LITERAL}", script))
    for sink in _SINKS:
        for start in (match.end() for match in re.finditer(rf"\b{sink}\(", script)):
            depth, end = 1, start
            while depth:
                depth += {"(": 1, ")": -1}.get(script[end], 0)
                end += 1
            argument = script[start : end - 1]
            # In a ternary only the branches are shown, not the condition.
            if "?" in argument:
                argument = argument[argument.index("?") :]
            found |= set(re.findall(_LITERAL, argument))
    return found


def test_every_visible_markup_string_has_french() -> None:
    page = _page()
    table = _french_table(_script(page))
    markup = _visible_markup(page)
    shown = {text for text in markup.strings + markup.labels if text not in NEUTRAL}
    assert shown, "no visible strings found; the parser is broken"
    missing = sorted(text for text in shown if text not in table)
    assert not missing, f"visible strings without French: {missing}"


def test_every_string_the_script_shows_has_french() -> None:
    script = _script(_page())
    table = _french_table(script)
    shown = _script_strings(script)
    for expected in ("Call ended.", "The Captain is speaking.", "Hang up", "left"):
        assert expected in shown, f"extraction missed {expected!r}"
    missing = sorted(text for text in shown if text not in table)
    assert not missing, f"script strings without French: {missing}"


def test_marked_markup_is_what_the_language_switch_translates() -> None:
    """Static strings the script never rewrites must carry data-say, or FR never shows them."""
    page = _page()
    script = _script(page)
    rewritten_by_id = set(re.findall(r"querySelector\('#([\w-]+)'\)", script))
    body = page[page.index("<body>") : page.index("<script")]
    for tag, attributes, text in re.findall(r"<(\w+)([^>]*)>([^<]+)</\1>", body):
        text = " ".join(text.split())
        if not text or text in NEUTRAL:
            continue
        element_id = re.search(r'\bid="([\w-]+)"', attributes)
        if element_id and element_id.group(1) in rewritten_by_id:
            continue
        assert "data-say" in attributes, f"<{tag}> {text!r} is not marked data-say"


def test_french_entries_are_translations() -> None:
    table = _french_table(_script(_page()))
    assert len(table) > 40
    same = sorted(
        english for english, french in table.items() if not french.strip() or french == english
    )
    assert not same, f"entries left in English: {same}"
