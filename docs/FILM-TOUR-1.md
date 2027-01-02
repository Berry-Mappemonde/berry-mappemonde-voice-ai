# Expedition film · Tour 1

This is an offline experiment based on Voice AI `d1cb13102430c70d28ab17fdc476f949a126db12`. The phone worker, Captain, deployment settings, menu and production snapshots have no dependency on these modules. No network access, account, model or speech credit is needed. A listening decision belongs to Clément.

## Reproduce the review

From the checkout root, with the project dependencies installed, run

```sh
python -m scripts.audit_tour1 /tmp/voice-ai-film-review --takes 8
python -m pytest tests/narrative
ruff check .
python -m voice_ai.chaos --run
```

Keep the output outside the checkout so that the repository speech audit sees only its own corpus. The review directory contains the following material.

| File | Interpretation |
| --- | --- |
| `references.json`, `sources.json`, `baseline.csv` | Saved texts, source digests and chapter measurements for the public demo, embedded phone text after unit expansion, local rules and October controls. A baseline has no trusted cue binding. |
| `official-sheets.json`, `witness-sheets.json` | Allowed values and source identifiers before writing. |
| `waters.csv` | One row per source occurrence including duplicates, with bilingual names or the reason for withholding a name. |
| `iterations.csv`, `chapter-iterations.csv` | Every attempt, including deterministic ties. The ranking favours enriched passages and penalizes unused time, repeated openings and language duration gaps. This is a selection metric only. |
| `chapters.csv` | Selected chapter measurements, used fields, omitted cues, continuity, sentence parity and final spoken guard. An enriched chapter has a supporting sentence in addition to its passage. Repetitions count repeated openings of up to five words. Continuity compares endpoints. Neither measure judges prose by ear. |
| `{official,witness}/{150,180,full}/film_chapters.{fr,en}.json` | Twelve newly generated local snapshots. The 180-second case comes from the documented October variants. The December set, warning log and 906-nautical-mile track remain unverified. |

For a single play use `generate(official_route(), 150, take=3)` from `voice_ai.narrative.film_selection` and `voice_ai.narrative.film_routes`. Supply `islands_route()` for the separate control itinerary. Use `0` or `"full"` for the unbounded edition. The same inputs yield the same film. An alternative take can change the chosen evidence. There is no global cursor or caller cache.

## Evidence and selection

- The calendar and public expedition data supply two road legs, two flights and sixteen sea passages. The official itinerary covers 38,747 nautical miles. The simulated approaches add to 39,384. Only simulated sea legs can speak an approach distance. Official dates come from the 2027 calendar. An unknown road arrival time stays empty. The raw October control supports the change to a second sailboat. The return names La Rochelle without claiming a berth.
- The two languages share cue keys and fact slots. The planner reserves all named passages before allocating optional sentences by relevance, variety and remaining space at 15 characters per second in each language. When the required passages cannot fit, selection fails. The full edition also avoids repeated explanatory frames. Calendar anchors are rebuilt against the retained text. The 150-second window is an engine test, outside the live menu.
- `film_facts.guard` accepts only the preselected wording with its exact typed values, including written numbers, whole dates and compound names. It validates the chapter and the output of the existing `FilmNarration` iterator. A new free-form rewrite requires independent review. The guard cannot establish the truth of an erroneous source.
- An optional ranking can only supply existing chapter and cue IDs. The preference order is Azure DeepSeek in France Central, then Nebius Nemotron, then local rules. Only synthetic rankings have been tested. No live clients, secrets, model IDs, endpoints or changes to the shared router are included.
- All caller-visible texts remain caller-local. Never share a mutable list of chapters or an interruption cursor across sessions. For an offline playback test pass the selected folder through `open_narration_directory`, load the returned directory with `LiveNarration.load` and release the temporary owner after playback.

## Provenance

The calendar, budget, coast lookup, stop identity, anchors, spoken-unit expansion, snapshot adapter and playback iterator are reused directly. Selection, dose, fact-sheet and toponym rules adapt the MIT simulator at [a4100fa](https://github.com/Berry-Mappemonde/NAVIGUIDE/tree/a4100faab6cfa19a60ad766c67b08b965c2fe103/naviguide-simulator). See `server/film_script.py`, `server/toponyms.py` and the harbour and translation tests. Copyright 2026 Berry-Mappemonde. The existing [MIT notice](../vendor/naviguide/LICENSE-NAVIGUIDE-MIT) applies. The sourced 115-entry `src/engine/toponymsTable.json` is unchanged, including the VLIZ Marine Regions v12 attribution. The bilingual crosswalk consumes complete source titles. A contested boundary or unknown subdivision stays silent.

The October archive has route key `c4a0d2dc06cea61b`. Its unbounded film ends at Mata-Utu. For the remaining sea passages the extractor pairs the frozen moments with their own clock marks. Only descriptive events are retained. The endpoint pair must match the public calendar before use. No archived locations, dates or route lengths are attached to the new map. The archive and its published successor must never be treated as the same track.

The independent witness uses the seven validated Azores and Madeira seed entries in the order approved for this exercise. The port sequence has no inferred track, distance, voyage date or entry clearance. Public data were read from the Blue Intelligence snapshot `3e91231ab0726a1eaecc53af4ab476e83f38a75f`. Port geocoding © OpenStreetMap contributors via Nominatim (ODbL). Maritime boundaries © Flanders Marine Institute, Marine Regions v12 (CC BY 4.0). The seasonal descriptions contain modified Copernicus Marine Service information. January and July use the nearest valid sea cells for [significant wave height](https://doi.org/10.48670/moi-00022) (1993–2019, P50 and P90) and [wind roses](https://doi.org/10.48670/moi-00183) (1994–2020, most frequent 45-degree sector). Heights are spoken to the nearest decimetre and frequencies to the nearest percentage point. No local forecast or navigation advice is inferred.

The reviewed extracts are shipped under `voice_ai/tools/data`. To rebuild them from the pinned local originals, with NumPy available, use

```sh
python scripts/extract_tour1.py --archive /path/to/official_store.tar.gz --atlas /path/to/atlas-checkout
```

The extractor checks input Git blob IDs before writing the two small JSON files. It opens the archive in memory and reads local grids only.

## Migration after judging

Keep the judged simulator read-only throughout the freeze ending 25 January 2027. After the freeze and a separate human decision, port the typed sheets, bilingual selection, fact guard, water-name mapping, attribution and regression tests to NAVIGUIDE-APP. Rebuild its integration against that application's current route, clock and event contracts. Keep telephony adapters, the snapshot envelope, barge-in and session isolation with the future CAPTAIN-APP integration. Preserve the distinction between the public submission and private applications. No migration, deployment or submission is performed here.
