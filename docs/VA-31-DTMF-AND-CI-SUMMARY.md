# VA-31 DTMF navigation and Conversation Intelligence summary

Week 6 keypad menu and offline post-call summary for the Captain. One digit selects a spoken action. A longer digit sequence is refused. The post-call summary is built in process. The package does not open a network connection, and the Captain does not move money by phone. There is no payment, pledge, card, PIN, or PayPal path.

## Navigation map

The expedition briefing is key 1. The 2026 virtual simulation is key 2. Stops are key 3. The crew handoff is key 0.

`DtmfMenuRouter.route` accepts one menu key. Outer whitespace is ignored. The result always carries an English prompt and a French prompt. `spoken` is the line for the requested language (`en` or `fr`, including tags such as `en-US` and `fr_FR`).

| Key | Action | What the caller hears |
| --- | --- | --- |
| `1` | `expedition_briefing` | Expedition briefing with the official P0-3 figures |
| `2` | `film_narration` | 2026 virtual simulation film, opening chapter `leg-0` |
| `3` | `stops_milestones` | Stops and milestones, departure and the next calls |
| `0` | `crew_handoff` | Crew handoff |

Key `1` speaks and stores these official figures:

| Fact | Value |
| --- | --- |
| Departure | 15 May 2027 (`2027-05-15`) |
| Route | 38747 nautical miles (`38,747` NM) |
| Crew | 6 |
| Embedded film | the 2026 virtual simulation, not the live voyage |

Key `2` frames the embedded film as the 2026 virtual simulation. It is not a live position, and it does not replace the official 15 May 2027 departure. The structured field `film_chapter` is `leg-0`.

Key `3` names La Rochelle, then Ajaccio and Fort-de-France. The structured stop ids are `la-rochelle`, `ajaccio`, and `fort-de-france`.

Key `0` sets `handoff_requested`. The menu does not send SMS. `sms_sent` on the summary is a separate flag for a link sent elsewhere in the call.

## Multi-digit rejection

Only the four keys above are navigation. Anything else is refused.

| Input | `reason` | What is stored |
| --- | --- | --- |
| One menu key | none (accepted) | The key `0`, `1`, `2`, or `3` |
| Any other single key, symbol, or empty input | `invalid_digit` | `digit_count` only |
| Two or more digits, including a PIN (4–6), a card run (13–19), or a phone-shaped sequence | `multi_digit_rejected` | `digit_count` only |

Separators that people use when reading a card or a phone (spaces, dashes, dots, parentheses, a leading `+`) still count as one sequence. `12`, `0000`, `2027`, and `9999 9999 9999 9999` are all `multi_digit_rejected`. A sequence is never accepted as its first digit: `12` is not key `1`.

The refusal log line is:

```text
dtmf refusal reason="multi_digit_rejected" digit_count=16
```

The route object, its JSON, its `repr`, and that log line do not contain the digits. The spoken refusal tells the caller to press 1, 2, 3, or 0. It does not read the sequence back.

## Zero-PII summary

`CallSummaryGenerator.generate` (also `summarize`) builds a post-call summary from keypad decisions and optional caller text. This is the offline Conversation Intelligence contract: the same fields a post-call summary would carry, produced locally.

| Field | Meaning |
| --- | --- |
| `topics_covered` | Accepted actions, in first-seen order |
| `languages_used` | `en` and `fr` actually spoken |
| `stops_discussed` | Stop ids from key `3`, plus any extra names passed in |
| `film_chapter_reached` | Last film chapter, or an explicit override. `null` when the film was not opened |
| `sms_sent` | Whether a public link was sent. The keypad itself never sends one |
| `handoff_requested` | True when key `0` was accepted, unless the caller overrides it |
| `refusal_count` | How many keypad sequences were refused |
| `highlights` | Spoken lines, refusal notes (`reason` and `digit_count`), and caller text, already redacted |

Every string is redacted before it is stored:

- Email addresses become `[redacted]`.
- Phone numbers become `[redacted]`. A leading `+` with 8 or more digits, or 10 or more digits with or without spaces, dashes, dots, or parentheses, is a phone number.
- A card-like run of 13 or more digits, with those same separators, becomes `[redacted]`.
- A field that is only a 4 to 6 digit keypad dump becomes `[redacted]`, except the official figures `2026`, `2027`, and `38747`. A pasted phone number or card is removed by the rules above.

These official figures are kept when they appear in a sentence or as the whole field: `2027-05-15`, `2026`, `2027`, and `38747`. Menu keys and the crew count are shorter than a phone number, so they stay in the spoken prompts.

`to_json()` returns deterministic JSON (`sort_keys`, trailing newline). `to_markdown()` returns an English summary with one bullet per highlight.

```json
{
  "film_chapter_reached": "leg-0",
  "handoff_requested": true,
  "highlights": ["[redacted]"],
  "languages_used": ["en"],
  "refusal_count": 1,
  "sms_sent": false,
  "stops_discussed": ["la-rochelle", "ajaccio", "fort-de-france"],
  "topics_covered": ["expedition_briefing", "film_narration", "stops_milestones", "crew_handoff"]
}
```

```markdown
# Post-call summary

- Topics covered: expedition_briefing, film_narration, stops_milestones, crew_handoff
- Languages used: en
- Stops discussed: la-rochelle, ajaccio, fort-de-france
- Film chapter reached: leg-0
- SMS sent: no
- Handoff requested: yes
- Refusal count: 1

## Highlights

- [redacted]
```

## CLI

From the repository root:

```bash
python -m voice_ai.dtmf_menu --demo-summary
python -m voice_ai.dtmf_menu --demo-summary --lang en
python -m voice_ai.dtmf_menu --demo-summary --lang fr
```

The demo routes keys `1`, `2`, `3`, and `0`, then refuses one 16-digit sequence. It prints the routing trace, then `## JSON`, then `## Markdown`. A sample caller line with an email, a phone number, and a digit run is included only so the summary can show `[redacted]`. Those values are not printed. The process exits 0. It does not use the network.

| Exit | When |
| --- | --- |
| 0 | `--demo-summary` finished, or `--help` |
| 2 | `--demo-summary` was omitted, or `--lang` is not `en` or `fr` |

## Tests

```bash
python -m pytest tests/dtmf_menu
python -m ruff check voice_ai/dtmf_menu tests/dtmf_menu
python -m ruff format --check voice_ai/dtmf_menu tests/dtmf_menu
```

The suite covers all four keys in English and French, multi-digit card and PIN refusal (the raw digits must not appear in the result, the log, or the demo), summary redaction, JSON and Markdown rendering, the CLI, and a network block around the demo.
