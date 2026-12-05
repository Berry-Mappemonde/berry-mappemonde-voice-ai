# R6 — `charIdx` to `t` map sync

`/events` keeps the map on the narration clock. Each anchor is a character
index in the chapter text and the UTC instant the boat has reached there.
After any edit, indexes stay strictly increasing and time never runs backward.

`charIdx`, `sentenceCharIdx`, and anchor indexes all count characters in the
written chapter `text`. They do not count characters in the relay's spoken
string, which never reaches `/events`. `clean_speech` spells out numbers and
dates, so a spoken line is longer than its written sentence. Event sentence
`i` is spoken line `i`, and its `charIdx` is where that line's written
sentence starts. Counting in spoken characters would move the boat ahead of
the narration: on EN leg 0 it would reach Ajaccio one sentence early.

## Anchor rules

`voice_ai/narration/anchors.py` carries the edit rules used when a chapter is
rewritten:

- `remap_anchors_after_edit` follows an anchor onto the same sentence. A
  deleted sentence drops it. A place name that is no longer spoken drops it.
- `reindex_edited_chapters` runs that remap after a text change, then places
  bubbles on the final text.
- `with_written_text` stores the written chapter and places its bubbles on
  that text.
- `strict_increasing_anchors` is the monotonic pass: `charIdx` increases by at
  least one, and a `t` that would move backward is held at the previous
  instant.
- `resolve_t_for_char_idx` and `interpolate_anchor_ms` read the clock at a
  character. Knots keep their original `t` string. Values between knots are
  linear. `char_idx_at_instant` is the inverse lookup.

## Condensed and full narration

The speaking rate is 15 characters per second.

| Window | Seconds | Character ceiling |
| --- | ---: | ---: |
| 2 min | 120 | 1800 |
| 3 min | 180 | 2700 |
| 5 min | 300 | 4500 |
| 10 min | 600 | 9000 |
| full | 0 | none |

`condense_chapters` drops whole sentences from the end until the ceiling
holds. It always leaves the first sentence of the first chapter, then
reindexes anchors. `MapSyncProtocol.bind_chapters` stores that script.
Outbound WebSocket and SSE frames use its `charIdx` and `t`. With no script
bound, frames stay the events already on the bus.

## What `/events` emits

`NarrationEvent` adds `charIdx` and `t` when the chapter waypoint has
`sentenceCharIdx` plus anchors. `location_fields` copies `anchors`, `tA`,
`tB`, and `sentenceCharIdx` onto the waypoint. Older fixtures without
`sentenceCharIdx` do not gain those two fields.

The demo film is the full script. Its chapter-started frame for leg 0 is
character 0 at `2027-05-15T08:00:00Z`. A bound 2, 3, 5, or 10 minute window
emits the clock of the shortened script instead.

## Demo fixture

`voice_ai/demo_ui/packaged/film_chapters.en.json` and
`film_chapters.fr.json` are the 2027 judge film, ten official legs:

- official departure `2027-05-15` (15 May 2027)
- official route 38,747 nautical miles, 10 official legs, crew of 6
- the 2026 film's 39,384 nautical miles is the 2026 virtual simulation and is
  not the official route

The same separation is in the spoken lines. A 2026 date in those lines is the
simulation, not the departure.
