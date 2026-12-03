# VA-24 speech quality

Offline bilingual lint for the Captain. `SpeechQualityLinter` reports voice-unfriendly text. `sanitize_for_tts(text, lang)` returns plain text that can be placed in a Twilio ConversationRelay `text` token. A local pronunciation table carries the alias a token should speak and the IPA an ElevenLabs v4 dictionary would store.

The package does not call ElevenLabs, Twilio, or any URL. It does not take a payment. It does not read or write a secret.

## Lint rules

`SpeechQualityLinter.lint(text, lang)` inspects the original string. It does not rewrite it. `lang` accepts `en`, `fr`, and tags such as `en-US` and `fr_FR`.

| Code | What it flags | What sanitizing does |
| --- | --- | --- |
| `markdown` | Fenced or inline code, `**` / `__`, star or underscore emphasis, headings, quotes, list markers, strikethrough, images, Markdown links | Keep the visible words. Drop the markers. An ordered marker `1.` keeps the digit. A link keeps its label. |
| `url` | `http://`, `https://`, `www.`, and an autolink `<https://...>` | Delete the URL. Keep a sentence period that followed it. The issue message is `raw URL` and does not repeat the address. |
| `unit` | `kn`, `kt`, `kts`, `NM`, `nm`, `nmi`, `°C`, `°F`, `℃`, `℉`, with or without a space after the number | Speak the unit. The written number is copied unchanged. |
| `length` | More than `max_words` words or `max_chars` characters, after `strip` | Keep a spoken prefix of whole sentences, then clauses, then tokens. |

Default budget: **80 words** and **420 characters**. That is one phone turn, larger than the 160-character sentence frame used elsewhere, and small enough that a multi-paragraph film chapter fails. Pass both limits to the linter, to `sanitize_for_tts`, or to the CLI flags `--max-words` and `--max-chars`.

A bare unit with no number is spoken in the plural (`NM` becomes `nautical miles` or `milles nautiques`). `1` selects the singular (`1 kn` becomes `1 knot` or `1 nœud`). `1.0` and `1,0` are singular. Every other value, including `0` and `-3`, is plural. `kn` inside a word such as `unknown` is not a unit.

Pronunciation is not a lint failure. Fixtures keep ordinary spelling. The alias is applied only when text is sanitized for speech.

## Sanitizing for TTS

`sanitize_for_tts(text, lang)` runs five steps:

1. Drop Markdown and raw URLs.
2. Collapse whitespace, including a space that was left before punctuation.
3. Expand units in English or French.
4. Apply the pronunciation alias table when `pronounce` is true (the default).
5. Fit the turn to the budget and close it with `.` when it has no sentence end.

The result is plain text. It contains no SSML, no slash-delimited IPA, and no URL. Running the function again returns the same string.

### Numbers

A numeric token is a signed integer, a decimal written with `.` or `,`, or a grouped thousands form. Grouping spaces may be a normal space, a no-break space, or a narrow no-break space. These are each one token: `5153`, `12,5`, `5,153`, `1 819`, `-3`, `+2`.

Sanitizing copies those characters or omits the whole token. It does not turn `1 819` into `1819` or `1`, and it does not turn `12,5` into `12.5`. An ordinal glued to a number, such as `1er`, stays `1er`.

Two omissions are deliberate:

- Digits that occur only inside a removed URL are removed with that URL.
- A token that does not fit in the remaining budget is dropped whole. A grouped number that would have to be split is dropped whole, so a one-word budget cannot emit the `1` from `1 819`.

Tokens that remain are a subsequence of the source tokens, in the same order, with the same spelling. The function does not add a digit.

## Pronunciation table

Each row is local data. `alias` is the plain text to put in a ConversationRelay token. `ipa` is the phoneme an ElevenLabs `eleven_v4` dictionary rule would store (`alphabet` `ipa`). Eleven v4 does not speak SSML `<phoneme>` tags, and ConversationRelay forwards plain text, so this package does not wrap a token in `/ipa/` and does not upload the dictionary.

Lookup is `lookup_pronunciation(term, lang)`. It matches the written grapheme, ignoring case, hyphen style, and surrounding punctuation. `Berry Mappemonde` finds `Berry-Mappemonde`. An alias is not a key unless it is the same written form.

| Lang | Grapheme | Alias | IPA |
| --- | --- | --- | --- |
| en | Berry-Mappemonde | Berry Map-monde | /bɛ.ʁi map.mɔ̃d/ |
| en | escale | ess-kal | /ɛsˈkɑl/ |
| en | escales | ess-kal | /ɛsˈkɑl/ |
| en | Brest | Brest | /brɛst/ |
| en | Ushuaia | Oo-swah-ya | /uˈswa.ja/ |
| en | Cap Horn | Cape Horn | /keɪp hɔːrn/ |
| en | Azores | Azores | /əˈzɔːrz/ |
| en | Açores | Azores | /əˈzɔːrz/ |
| en | La Rochelle | La Roh-shell | /la ʁɔ.ʃɛl/ |
| fr | Berry-Mappemonde | Berry Mappemonde | /bɛ.ʁi map.mɔ̃d/ |
| fr | escale | escale | /ɛs.kal/ |
| fr | escales | escales | /ɛs.kal/ |
| fr | Brest | Brest | /bʁɛst/ |
| fr | Ushuaia | Ouchouaïa | /u.swa.ja/ |
| fr | Cap Horn | Cap Orne | /kap ɔʁn/ |
| fr | Azores | Açores | /a.sɔʁ/ |
| fr | Açores | Açores | /a.sɔʁ/ |
| fr | La Rochelle | La Rochelle | /la ʁɔ.ʃɛl/ |

`pronunciation_rules(lang)` returns the alias row and the phoneme row for each hint. `apply_pronunciation(text, lang)` performs the same substitution the sanitizer uses. A capitalized source keeps a capital alias. An all-caps source produces an all-caps alias. Longer graphemes are replaced first, so `escales` is not cut down to `escale`.

English `Cap Horn` is spoken `Cape Horn`. French `Cap Horn` is spoken `Cap Orne`, which carries the French vowel of Horn. French `Ushuaia` is spoken `Ouchouaïa`. The hyphen in `Berry-Mappemonde` is removed so a voice does not say the hyphen.

## CLI

From the repository root:

```bash
python -m voice_ai.speech_qa
python -m voice_ai.speech_qa --max-words 80 --max-chars 420
python -m voice_ai.speech_qa --root /path/to/a/tree
```

The command lints two sets of spoken lines:

- Captain persona refusals in `voice_ai/persona/guard.py` (`money-refusal`, English and French). System prompts are instructions, not turns, and are not included.
- Every `text` field in a `film_*.json` fixture under `--root` (the repository root by default). `film_chapters.en.json` and `film_chapters.fr.json` supply the language. A bilingual document uses its `en` and `fr` branches. Any other fixture is classified from function words. Envelope fields such as `source` are not spoken and are not linted.

Stdout is a Markdown table of pass or fail, the language, the fixture path, the chapter id, and the issue codes. The spoken text is not printed. `network_calls: 0` is the invariant of this tool: it has no HTTP client.

| Exit code | Meaning |
| --- | --- |
| 0 | Every sample passed. |
| 1 | One or more samples failed. |
| 2 | The command was rejected (unknown flag, bad budget, missing root, or a fixture that is not JSON). |

On this tree the persona refusals pass. The harness chapters fail `unit` because they say `5153 nm`. Integral film chapters that exceed 80 words or 420 characters fail `length`. Those failures are the audit. Sanitizing a failed line expands the unit or keeps a prefix. It does not edit the fixture.

## API

```text
SpeechQualityLinter(max_words=80, max_chars=420, language="en").lint(text, lang) -> SpeechLint
sanitize_for_tts(text, lang, *, max_words=80, max_chars=420, pronounce=True) -> str
lookup_pronunciation(term, lang) -> PronunciationHint | None
apply_pronunciation(text, lang) -> str
pronunciation_rules(lang=None) -> tuple[dict, ...]
audit_repository(root=None, *, max_words=80, max_chars=420) -> AuditReport
```

`SpeechLint.ok` is true when `issues` is empty. `AuditReport.exit_code` matches the CLI.
