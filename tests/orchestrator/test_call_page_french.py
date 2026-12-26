"""Every string the /call page shows has a French version.

The page keeps English in its markup and script and switches to French through
one table, ``FR``, keyed by the English text. These tests read the page source
and fail when something visible has no entry there: markup text, the
aria-label, alt, title and placeholder attributes, and any string the script
puts on screen, in any quote style.

The script is read with a small tokenizer rather than regular expressions on
the raw source: comments are dropped and every string literal is swapped for a
numbered placeholder, so apostrophes in comments, brackets inside strings and
the quote style cannot confuse the checks. The tokenizer does not understand
regular-expression literals; the page has none, and the self-check fails if one
breaks the parse.

The last test plants gaps in a copy of the page and requires each one to be
reported, so the checks themselves stay honest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

import pytest

from voice_ai.app.language import prompt_language

PAGE = Path(__file__).resolve().parents[2] / "voice_ai" / "webrtc" / "page.html"

# Shown as is in both languages: language codes and names, the clock, story
# lengths, the dots. The language buttons name each language in itself.
NEUTRAL = {
    "EN",
    "FR",
    "English",
    "Français",
    "0:00",
    "2 min",
    "3 min",
    "5 min",
    "10 min",
    ".",
}
# Attributes whose text a person sees or hears.
SHOWN_ATTRIBUTES = ("aria-label", "alt", "title", "placeholder")
# Script calls whose arguments end up on screen, and which argument (None: all).
_SINKS = {"say": None, "announce": None, "showCall": None, "showVoice": None, "startCountdown": 1}
# Properties and attributes the script can write shown text into.
_SHOWN_PROPERTIES = ("textContent", "innerText", "innerHTML", "title", "alt", "placeholder")
_PLACEHOLDER = re.compile(r"\x01(\d+)\x02")
_TERNARY = re.compile(r"(?<!\?)\?(?![.?])")
_WORD = re.compile(r"[^\W\d_]")


@dataclass(frozen=True)
class _Literal:
    value: str
    interpolated: bool = False


@dataclass(frozen=True)
class _Script:
    code: str
    literals: tuple[_Literal, ...]


# --- reading the script ---------------------------------------------------------------------


def _escape(source: str, index: int) -> tuple[str, int]:
    """Decode the escape at ``source[index]`` (a backslash). Returns the text and the next index."""

    code = source[index + 1]
    if code == "u" and source[index + 2] == "{":
        end = source.index("}", index)
        return chr(int(source[index + 3 : end], 16)), end + 1
    if code == "u":
        return chr(int(source[index + 2 : index + 6], 16)), index + 6
    simple = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\n": ""}
    return simple.get(code, code), index + 2


def _read_string(source: str, index: int) -> tuple[_Literal, int]:
    quote = source[index]
    index += 1
    parts: list[str] = []
    interpolated = False
    while True:
        if index >= len(source):
            raise ValueError("unterminated string")
        char = source[index]
        if char == "\\":
            text, index = _escape(source, index)
            parts.append(text)
        elif char == quote:
            return _Literal("".join(parts), interpolated), index + 1
        elif quote == "`" and source.startswith("${", index):
            interpolated = True
            parts.append("\0")
            index = _skip_interpolation(source, index + 2)
        elif char == "\n" and quote != "`":
            raise ValueError(
                f"line break inside a {quote} string near: {source[index - 40 : index]!r}"
            )
        else:
            parts.append(char)
            index += 1


def _skip_interpolation(source: str, index: int) -> int:
    depth = 1
    while depth:
        char = source[index]
        if char in "'\"`":
            _, index = _read_string(source, index)
            continue
        depth += {"{": 1, "}": -1}.get(char, 0)
        index += 1
    return index


def _tokenize(source: str) -> _Script:
    """The script with comments dropped and each string literal replaced by \\x01n\\x02."""

    code: list[str] = []
    literals: list[_Literal] = []
    index = 0
    while index < len(source):
        if source.startswith("//", index):
            end = source.find("\n", index)
            index = len(source) if end < 0 else end
        elif source.startswith("/*", index):
            index = source.index("*/", index + 2) + 2
            code.append(" ")
        elif source[index] in "'\"`":
            literal, index = _read_string(source, index)
            code.append(f"\x01{len(literals)}\x02")
            literals.append(literal)
        else:
            code.append(source[index])
            index += 1
    return _Script("".join(code), tuple(literals))


def _page() -> str:
    return PAGE.read_text(encoding="utf-8")


def _script(page: str) -> _Script:
    inline = re.findall(r"<script>(.*?)</script>", page, re.DOTALL)
    assert len(inline) == 1, "expected one inline script"
    return _tokenize(inline[0])


def _until(code: str, start: int, stops: str) -> tuple[str, int]:
    """Code from ``start`` up to the first of ``stops`` outside brackets, or an unmatched closer."""

    depth = 0
    index = start
    while index < len(code):
        char = code[index]
        if depth == 0 and char in stops:
            break
        if char in "([{":
            depth += 1
        elif char in ")]}":
            if depth == 0:
                break
            depth -= 1
        index += 1
    return code[start:index], index


def _arguments(code: str, opening: int) -> list[str]:
    """The arguments of the call whose ``(`` is at ``opening``."""

    found = []
    index = opening + 1
    while True:
        argument, index = _until(code, index, ",")
        found.append(argument)
        if index >= len(code) or code[index] != ",":
            return found
        index += 1


def _french_table(script: _Script) -> dict[str, str]:
    start = re.search(r"\bconst FR = \{", script.code)
    assert start, "FR table not found"
    body, _ = _until(script.code, start.end(), "")
    table = {}
    for key, name, value in re.findall(
        r"(?:\x01(\d+)\x02|([A-Za-z_]\w*))\s*:\s*\x01(\d+)\x02", body
    ):
        english = script.literals[int(key)].value if key else name
        table[english] = script.literals[int(value)].value
    return table


def _shown_expressions(script: _Script) -> list[str]:
    """The pieces of code whose string values end up on screen."""

    code = script.code
    found: list[str] = []
    for match in re.finditer(r"\b(?:text|label)\s*:\s*", code):
        found.append(_until(code, match.end(), ",;")[0])
    for match in re.finditer(r"\b(\w+)\(", code):
        if match.group(1) not in _SINKS:
            continue
        arguments = _arguments(code, match.end() - 1)
        position = _SINKS[match.group(1)]
        if position is None:
            found.extend(arguments)
        elif position < len(arguments):
            found.append(arguments[position])
    properties = "|".join(_SHOWN_PROPERTIES)
    for match in re.finditer(rf"\.(?:{properties})\s*\+?=(?!=)", code):
        found.append(_until(code, match.end(), ";,")[0])
    for match in re.finditer(r"\.setAttribute\(", code):
        name, *rest = _arguments(code, match.end() - 1)
        literal = _PLACEHOLDER.fullmatch(name.strip())
        if literal and script.literals[int(literal.group(1))].value in SHOWN_ATTRIBUTES:
            found.extend(rest)
    return found


def _script_strings(script: _Script) -> tuple[set[str], set[str]]:
    """English strings the script shows, and interpolated templates it shows with words in."""

    constants: dict[str, set[int]] = {}
    for name, index in re.findall(r"\b(?:const|let|var)\s+(\w+)\s*=\s*\x01(\d+)\x02", script.code):
        constants.setdefault(name, set()).add(int(index))
    strings: set[str] = set()
    templates: set[str] = set()
    for expression in _shown_expressions(script):
        ternary = _TERNARY.search(expression)
        # In a ternary only the branches are shown, not the condition.
        if ternary:
            expression = expression[ternary.start() :]
        indexes = {int(index) for index in _PLACEHOLDER.findall(expression)}
        for name in re.findall(r"(?<![.\w\x01])([A-Za-z_]\w*)", _PLACEHOLDER.sub(" ", expression)):
            indexes |= constants.get(name, set())
        for index in indexes:
            literal = script.literals[index]
            if literal.interpolated:
                if _WORD.search(literal.value.replace("\0", "")):
                    templates.add(literal.value.replace("\0", "${…}"))
            elif _WORD.search(literal.value):
                # Punctuation and numbers read the same in both languages.
                strings.add(literal.value)
    return strings, templates


# --- reading the markup ---------------------------------------------------------------------


class _Visible(HTMLParser):
    """Text of <title> and <body>, and the shown attributes of body elements."""

    def __init__(self) -> None:
        super().__init__()
        self.strings: list[str] = []
        # (attribute, value, the element's attributes)
        self.attributes: list[tuple[str, str, dict[str, str | None]]] = []
        self._skip = 0
        self._head = False
        self._title = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag in ("script", "style"):
            self._skip += 1
        self._head = self._head or tag == "head"
        self._title = tag == "title"
        if not self._head:
            for name in SHOWN_ATTRIBUTES:
                value = " ".join((attributes.get(name) or "").split())
                if value:
                    self.attributes.append((name, value, attributes))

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


def _visible(page: str) -> _Visible:
    parser = _Visible()
    parser.feed(page)
    return parser


# --- the checks -----------------------------------------------------------------------------


def _markup_problems(page: str) -> list[str]:
    table = _french_table(_script(page))
    markup = _visible(page)
    problems = [
        f"markup text without French: {text!r}"
        for text in sorted(set(markup.strings))
        if text not in NEUTRAL and text not in table
    ]
    for name, value, attributes in markup.attributes:
        if value in NEUTRAL:
            continue
        if value not in table:
            problems.append(f"{name} without French: {value!r}")
        elif name == "aria-label" and "data-say-label" not in attributes:
            problems.append(f"aria-label {value!r} is not marked data-say-label")
    return problems


def _script_problems(page: str) -> list[str]:
    script = _script(page)
    table = _french_table(script)
    strings, templates = _script_strings(script)
    problems = [
        f"script string without French: {text!r}" for text in sorted(strings - table.keys())
    ]
    problems += [
        f"template with words shown on screen, use FR entries instead: {text!r}"
        for text in sorted(templates)
    ]
    return problems


def _marking_problems(page: str) -> list[str]:
    """Static strings the script never rewrites must carry data-say, or FR never shows them."""

    script = _script(page)
    rewritten_by_id = {
        script.literals[int(index)].value[1:]
        for index in re.findall(r"querySelector\(\x01(\d+)\x02\)", script.code)
    }
    body = page[page.index("<body>") : page.index("<script")]
    problems = []
    for tag, attributes, text in re.findall(r"<(\w+)([^>]*)>([^<]+)</\1>", body):
        text = " ".join(text.split())
        if not text or text in NEUTRAL:
            continue
        element_id = re.search(r'\bid="([\w-]+)"', attributes)
        if element_id and element_id.group(1) in rewritten_by_id:
            continue
        if "data-say" not in attributes:
            problems.append(f"<{tag}> {text!r} is not marked data-say")
    return problems


def _translation_problems(page: str) -> list[str]:
    table = _french_table(_script(page))
    return [
        f"entry left in English: {english!r}"
        for english, french in sorted(table.items())
        if not french.strip() or french == english
    ]


def _problems(page: str) -> list[str]:
    return (
        _markup_problems(page)
        + _script_problems(page)
        + _marking_problems(page)
        + _translation_problems(page)
    )


# --- tests on the page ----------------------------------------------------------------------


def test_the_reader_finds_what_the_page_shows() -> None:
    """Guards the checks against reading nothing: each way of showing text is found."""

    page = _page()
    script = _script(page)
    assert len(_french_table(script)) > 40
    strings, _ = _script_strings(script)
    for expected in (
        "Call ended.",  # a state's text:
        "Try again",  # a state's label:
        "The Captain is speaking.",  # a ternary branch in showVoice()
        "Hang up",  # a ternary branch in say()
        "Call",  # after ?? in say()
        "left",  # startCountdown()'s caption
        "Couldn’t reach your microphone. Check it’s connected.",  # a constant used as text:
        "30 seconds left.",  # a textContent write
    ):
        assert expected in strings, f"the reader missed {expected!r}"
    assert "loading" not in strings, "a state name was read as shown text"
    markup = _visible(page)
    assert "Call the Captain" in markup.strings
    assert ("aria-label", "Call mode") in {(name, value) for name, value, _ in markup.attributes}


def test_every_visible_markup_string_has_french() -> None:
    assert _markup_problems(_page()) == []


def test_every_string_the_script_shows_has_french() -> None:
    assert _script_problems(_page()) == []


def test_marked_markup_is_what_the_language_switch_translates() -> None:
    assert _marking_problems(_page()) == []


def test_french_entries_are_translations() -> None:
    assert _translation_problems(_page()) == []


def test_the_language_suggestion_switches_the_call() -> None:
    """Saying the page's language chip gets the other language, from either side.

    Speech to text listens in the call's current language, so each suggestion
    has to be in the language of the page it is shown on.
    """

    page = _page()
    chips = re.search(r'<ul class="chips"[^>]*>(.*?)</ul>', page, re.DOTALL)
    assert chips is not None
    assert " lang=" not in chips[1], "a suggestion is in another language than the call"
    english = re.findall(r"<li [^>]*>([^<]+)</li>", chips[1])
    table = _french_table(_script(page))
    asks_french = [text for text in english if prompt_language({}, text) == "fr-FR"]
    asks_english = [table[text] for text in english if prompt_language({}, table[text]) == "en-US"]
    assert asks_french == ["Can you speak French?"]
    assert asks_english == ["Pouvez-vous parler anglais\u00a0?"]


# --- planted gaps: each must be reported ----------------------------------------------------


def _in_script(line: str):
    return lambda page: page.replace(
        "    function boot() {", f"    {line}\n    function boot() {{", 1
    )


def _in_body(markup: str):
    return lambda page: page.replace("<footer data-say>", f"{markup}\n    <footer data-say>", 1)


def _replace(old: str, new: str):
    def mutate(page: str) -> str:
        assert old in page, old
        return page.replace(old, new, 1)

    return mutate


PLANTED = {
    "single-quoted sink argument": (_in_script("announce('Planted line.');"), "Planted line."),
    "double-quoted sink argument": (_in_script('announce("Planted line.");'), "Planted line."),
    "backtick sink argument": (_in_script("announce(`Planted line.`);"), "Planted line."),
    "template with words": (_in_script("announce(`${n} planted calls`);"), "planted calls"),
    "textContent write": (_in_script("callButton.textContent = 'Planted';"), "'Planted'"),
    "double-quoted textContent write": (
        _in_script('statusText.textContent = "Planted status.";'),
        "Planted status.",
    ),
    "textContent append": (_in_script("statusText.textContent += ' planted';"), "planted"),
    "lower-case constant shown": (
        _in_script("const note = 'Planted note.'; announce(note);"),
        "Planted note.",
    ),
    "ternary branch": (_in_script("announce(a ? 'Planted yes.' : 'Planted no.');"), "Planted no."),
    "script sets aria-label": (
        _in_script("muteButton.setAttribute('aria-label', 'Planted label');"),
        "Planted label",
    ),
    "script sets title": (_in_script("muteButton.title = 'Planted tip';"), "Planted tip"),
    "dropped FR entry": (
        _replace("      'Call cancelled.': 'Appel annulé.',\n", ""),
        "Call cancelled.",
    ),
    "entry left in English": (
        _replace("'Reconnected.': 'Reconnecté.'", "'Reconnected.': 'Reconnected.'"),
        "Reconnected.",
    ),
    "markup text": (_in_body("<p data-say>Planted text</p>"), "Planted text"),
    "markup not marked data-say": (_in_body("<p>Call again</p>"), "not marked data-say"),
    "aria-label without French": (
        _in_body('<button aria-label="Planted label"></button>'),
        "Planted label",
    ),
    "aria-label with French but not marked": (
        _in_body('<button aria-label="Call mode"></button>'),
        "not marked data-say-label",
    ),
    "alt": (_in_body('<img alt="Planted yacht" src="/x.webp">'), "Planted yacht"),
    "title attribute": (_in_body('<span title="Planted tip"></span>'), "Planted tip"),
    "placeholder": (_in_body('<input placeholder="Planted hint">'), "Planted hint"),
}

# Changes that must not be reported: they are fine, and a check that flagged them would be noise.
HARMLESS = {
    "quotes and apostrophes in a comment": _in_script('// it\'s "fine" and `fine` (really'),
    "brackets inside a string": _in_script("announce('Call ended.' + ')');"),
    "entry wrapped over two lines": _replace(
        "      Reload: 'Recharger',", "      Reload:\n        'Recharger',"
    ),
    "double-quoted entry": _replace("      Reload: 'Recharger',", '      "Reload": "Recharger",'),
    "number-only template": _in_script("timeValue.textContent = `${a}:${b}`;"),
    "empty alt": _in_body('<img alt="" src="/x.webp">'),
}


@pytest.mark.parametrize("name", sorted(PLANTED))
def test_a_planted_gap_is_reported(name: str) -> None:
    mutate, expected = PLANTED[name]
    page = _page()
    planted = mutate(page)
    assert planted != page, "the gap was not planted"
    problems = _problems(planted)
    assert any(expected in problem for problem in problems), problems


@pytest.mark.parametrize("name", sorted(HARMLESS))
def test_a_harmless_change_is_not_reported(name: str) -> None:
    page = _page()
    changed = HARMLESS[name](page)
    assert changed != page
    assert _problems(changed) == []
