# VA-0 — Bootstrap audit

Audit of the Voice AI bootstrap on `dev/voice-ai` at `e631eb3e9834a27e8dbba56542e6dc74897d6624`.
The tree is the single commit `e631eb3` ("Bootstrap: Apache-2.0, README with provenance, vendored NAVIGUIDE helpers, tests, gitleaks CI").
There is no application package yet: no FastAPI app, no snapshot worker, no persona, no `pyproject.toml`.

Copied code was checked against [`Berry-Mappemonde/NAVIGUIDE`](https://github.com/Berry-Mappemonde/NAVIGUIDE) at `a4100faab6cfa19a60ad766c67b08b965c2fe103` (the commit named in `README.md`).
Comparison is by git blob SHA, plus an AST comparison for the extracted spoken-text helpers and a unified diff for the one test that the bootstrap modified.
This document does not change those files. VA-1 is the change that should act on the gaps below.

## 1. Inventory and audit

### 1.1 Every bootstrap file

| Path | Role | Origin at `a4100faa` |
|---|---|---|
| `vendor/naviguide/longitude.py` | Longitude wrap, unwrap, delta, interpolate | `naviguide-simulator/server/longitude.py`, byte-identical |
| `vendor/naviguide/ai_transparency.py` | AI-generated flags on model payloads | `naviguide-simulator/server/ai_transparency.py`, byte-identical |
| `vendor/naviguide/spoken_guard.py` | Number guard and spoken-text helpers | Extracted from `naviguide-simulator/server/story_cascade.py`. Function and constant bodies match. Module docstring is new |
| `vendor/naviguide/LICENSE-NAVIGUIDE-MIT` | MIT licence for the vendored software | Byte-identical to NAVIGUIDE `LICENSE` and `LICENSE-MIT` |
| `tests/naviguide/test_longitude.py` | Longitude contract tests | `naviguide-simulator/server/tests/test_longitude.py`, byte-identical |
| `tests/naviguide/test_ai_transparency.py` | Transparency tests | Same upstream path, minus `test_writers_enrich_their_payloads` |
| `tests/test_spoken_guard.py` | Number guard, units, and the film-contract test | Written for this repo. Not in the upstream tree |
| `tests/fixtures/naviguide/film_150_raw_2026-10-29.json` | 18-chapter French film, 150-second cut, with anchors | `naviguide-simulator/server/tests/fixtures/film_150_raw_2026-10-29.json`, byte-identical |
| `tests/fixtures/naviguide/film_integral_written_2026-10-29.json` | 18-chapter written film, `fr` and `en` | Same fixture directory upstream, byte-identical |
| `README.md` | Product, target architecture, Provenance, quick start | This repo. Provenance table matches the blobs above |
| `LICENSE` | Apache Licence 2.0, standard text, appendix still the unfilled template | Same bytes as NAVIGUIDE `LICENSE-APACHE` (the unmodified Apache-2.0 text) |
| `NOTICE` | Copyright 2026 Association Berry-Mappemonde, plus the NAVIGUIDE MIT pointer | This repo. NAVIGUIDE at `a4100faa` has no `NOTICE` file |
| `conftest.py` | Inserts `vendor/naviguide` on `sys.path` | This repo |
| `requirements-dev.txt` | `pytest>=8` only | This repo |
| `.env.example` | Variable names, empty secrets | This repo |
| `.gitignore` | Secrets, virtualenvs, `snapshots/`, caches | This repo |
| `.github/workflows/tests.yml` | Python 3.12, `pip install -r requirements-dev.txt`, `pytest -q` | This repo |
| `.github/workflows/gitleaks.yml` | gitleaks 8.21.2, full history, on push, pull request, and workflow dispatch | This repo |

Nothing else is tracked. There is no `__init__.py`, `pyproject.toml`, `setup.cfg`, `setup.py`, or `pytest.ini`.

`README.md` Provenance lists every copied path and the spoken-guard extraction.
`tests/test_spoken_guard.py` and `conftest.py` are correctly absent from that table: they were not copied.

### 1.2 Blob check

| Local path | Git blob | Upstream blob | Verdict |
|---|---|---|---|
| `vendor/naviguide/longitude.py` | `d3100d016a6fc64af8bee95e025b7c38533d5be9` | same | identical |
| `vendor/naviguide/ai_transparency.py` | `7ad2b0572c9967cedb97f31bcc42c3c183c72b92` | same | identical |
| `vendor/naviguide/LICENSE-NAVIGUIDE-MIT` | `474bae72f77021a46ad2cf36c3496c7f9d24485f` | `LICENSE` and `LICENSE-MIT` | identical |
| `tests/naviguide/test_longitude.py` | `b6bd4f4ca254442c363f2243c3133e771ac70f1d` | same | identical |
| `tests/fixtures/naviguide/film_150_raw_2026-10-29.json` | `de28c4c6dfb4bff79892ce6cb1687a711bec1bfa` | same | identical |
| `tests/fixtures/naviguide/film_integral_written_2026-10-29.json` | `995db118c69847aededd6e9b93ccc3a22b77aa8d` | same | identical |
| `tests/naviguide/test_ai_transparency.py` | `1e0b5ada4f60cedffc87661789f12bd10f12dbf2` | `99cb8923c2eb69647bc82ccdb33a424f382432df` | expected delta, below |
| `vendor/naviguide/spoken_guard.py` | `82b751b7be5bc2aa71c3cb2166dae3d643a2a433` | bodies taken from `story_cascade.py` `ebb5faf101dd2311478c2665160062883a5d8766` | bodies identical |

The `test_ai_transparency.py` delta is only:

- removed `from pathlib import Path` and `_SERVER = Path(__file__).resolve().parents[1]`
- removed `test_writers_enrich_their_payloads`, which read `story_cascade.py`, `logbook_chat.py`, `escale_api.py`, and `main.py` as source text and asserted that `@with_ai_transparency` / `enrich_llm_payload` appear there
- added the NOTE at the bottom of the file

That upstream test never called the decorator. It grepped modules this repo did not copy. Dropping it matches the README.

The spoken-guard extraction matches the README list. These bodies are identical to `story_cascade.py` (AST span, including docstrings): `_NUM_RE`, `_numbers`, `_FR_UNITS`, `_NUM_HUNDRED`, `_NUM_THOUSAND`, `_NUM_LINK`, `_NUM_ALONE_SKIP`, `_NUM_WORD_RE`, `_words_value`, `spelled_numbers_to_digits`, `_GROUPED_NUM_RE`, `_numbers_spoken`, `NO_NUMBER_FILTER`, `filter_numbers`, `expand_spoken_units`, `split_short_sentences`, `_split_sentences`.
The LLM cascade, provider keys, and `_apply_filter` were not copied.

### 1.3 `vendor/naviguide/longitude.py`

French module docstring. No copyright header inside the file (same as upstream). Public surface is `__all__`:

| Symbol | Signature | Behaviour |
|---|---|---|
| `wrap_lon` | `(lon: float) -> float` | Fold into `[-180, 180]`. A value already inside the interval, including ±180, is returned unchanged, bit for bit. `abs(x) > 720` is reduced with `math.fmod` before the ±360 loops. Non-finite input is returned as itself and does not loop |
| `unwrap_lon` | `(ref: Optional[float], lon: float) -> float` | Copy of `lon` within 180° of `ref`, so a track stays continuous across the antimeridian. `ref is None` returns `float(lon)` and does not fold. Non-finite `lon` or `ref` returns `lon` |
| `delta_lon` | `(a: float, b: float) -> float` | Shortest signed arc from `a` to `b`, via `wrap_lon(b - a)`, in `[-180, 180]` |
| `interp_lon_shortest` | `(a: float, b: float, t: float) -> float` | `wrap_lon(a + delta_lon(a, b) * t)`. `t` is not clamped. The result is folded |
| `wrap_lon_into` | `(lon: float, west: float) -> float` | Fold into `[west, west + 360)` for 0–360 grids (HYCOM and similar). Non-finite `lon` or `west` returns `lon` |
| `lon_east_of` | `(lon: float, west: float) -> float` | `wrap_lon(lon)`, then +360° while it is still west of `west`. The result may lie outside `[-180, 180]` |

Edge cases covered by `tests/naviguide/test_longitude.py` (20 collected tests):

- `wrap_lon` around ±180, ±181, 236.84, −314, ±540, 725.5, −1085, and the in-range bit-exact samples
- NaN, +inf, −inf return without looping; `1e12 + 0.5` still lands in range
- `unwrap_lon` nearest copy, including `None` ref, NaN, and `1e9`
- `delta_lon(-180, 179.85) ≈ -0.15` and the Mata-Utu (−176) → Nouméa (+166) arc of −18°, not +342°
- `interp_lon_shortest` stays on the short arc across the antimeridian, including the half-step from −176 to +166 landing on 175
- `wrap_lon_into` with west 74 (HYCOM-style) and `lon_east_of`

Checked while reading, and not asserted in the suite: `wrap_lon(360)`, `wrap_lon(720)`, and `wrap_lon(-720)` are `0.0`. `delta_lon(nan, 10)` is NaN. `unwrap_lon(None, 200)` stays `200` (no fold). VA-1 callers that lack a previous fix must call `wrap_lon` themselves.

The three modules do not import each other.

### 1.4 `vendor/naviguide/ai_transparency.py`

No copyright header inside the file (same as upstream). No `__all__`.

Public:

| Symbol | Behaviour |
|---|---|
| `is_ai_generated_source(source: str \| None) -> bool` | `False` for empty, for a `+local` suffix, and for `rules` / `budget`. `True` for the fixed set `nemotron-nano`, `nemotron-lightning`, `nemotron-super`, `nemotron-super-vl`, `nemotron-ultra`, `openrouter`, `claude`, `cache`, for any string containing `nemotron`, and for the regex `gpt-oss`, `nvidia-gpt`, or the word `nim` |
| `text_is_ai_generated(payload: dict) -> bool` | `False` when `text` (or `answer` if `text` is absent) is missing, not a string, or blank. `False` when `engine` or `source` ends with `+local`. An engine `cache:<inner>` is classified as `<inner>`. Otherwise the source, then the engine, is classified |
| `transparency_fields(source, engine=None) -> dict` | `{"ai_generated": False}` or `{"ai_generated": True, "ai_model", "model"}`. Builds a dummy payload with `text` `"x"` so the text gate passes |
| `enrich_llm_payload(payload) -> dict` | Copies a dict and sets `ai_generated`. On a positive result sets `ai_model`, fills `model` when blank, and fills `generated_at` from `t`, else `cachedAt`, else UTC now. On a negative result removes `ai_model` and leaves the rest. A second call keeps an existing `generated_at`. `None` becomes `{}`. Any other non-dict is returned as itself |
| `with_ai_transparency(fn)` | Async decorator. Dict results pass through `enrich_llm_payload`. Other results pass through |

Private: `_LLM_SOURCES`, `_NOT_AI`, `_MODEL_RE`, `_payload_text`, `_unwrap_engine`, `_model_name`, `_stamp`, `_utc_now`.

`_stamp` ignores `None` and `bool` (so `True` is not read as `1`). A number above `10_000_000_000` is treated as milliseconds. Overflow becomes `None`, and the caller then falls through to the next stamp or to UTC now. OpenRouter keeps an explicit model id even when that id would not itself match `is_ai_generated_source` (the `gpt-4o-mini` case in the comment).

`tests/naviguide/test_ai_transparency.py` (6 tests) covers: the source table including `nvidia-nim` and `nemotron-super+local`; flag insertion and the `rules` negative path; `+local` engine and `text: None`; `cache:nemotron-super` keeping the inner model and a `cachedAt` epoch of `1700000000` (year 2023); `cache:rules`; chat payloads that use `answer` and a string `t`; `transparency_fields`.

No test in this repo calls `with_ai_transparency`. The deleted upstream test would not have called it either.

`gemini` and `gemini-2.5-flash` return `ai_generated: False`. So does `openai` and `gpt-4o-mini` when they are passed as the source. `.env.example` names `GEMINI_MODEL` with the example value `gemini-2.5-flash`. A Gemini turn logged through this module is recorded as not AI-generated. See section 3.4.

### 1.5 `vendor/naviguide/spoken_guard.py`

The module docstring records the MIT copyright, the upstream path, and commit `a4100faa`, and states that the provider cascade was not copied.
No `__all__`. Public names are whatever is not underscore-prefixed.

| Symbol | Behaviour |
|---|---|
| `spelled_numbers_to_digits(text) -> str` | Rewrites French and a subset of English number-words into digits. `cent soixante-dix-sept` becomes `177` (asserted). A lone `un` / `une` / `neuf` / `one` / `mille` is left alone, so `un bateau` and `one of` stay words. `quatre` followed by `vingt`/`vingts` adds 76 on top of the 4 already counted, which is how `quatre-vingts` becomes 80 and `quatre-vingt-seize` becomes 96. Plural `milles` is not the thousand marker: `deux milles` becomes `2 milles`, and `un mille` stays `un mille`. Singular `mille` after any other multiplier is the thousand |
| `filter_numbers(answer, facts, *, spelled=False) -> tuple[str, int]` | Drops every sentence that contains a figure absent from `facts`. Returns `(kept text, dropped count)`. Sentences with no figure are kept. Kept sentences are joined with a single space. `facts` may be a string; otherwise it is `json.dumps(..., ensure_ascii=False, default=str)`. Years and clock times survive when those digits occur in the fact blob. With `spelled=False` (the default) neither number-words nor grouped thousands are normalised |
| `expand_spoken_units(text, lang="fr") -> str` | `nm` / `NM` after a number, then a bare `nm`, becomes `nautical miles` when `lang` lowercased starts with `en` (`en`, `en-US`), otherwise `milles nautiques` |
| `split_short_sentences(text, max_len=160) -> str` | Splits on sentence punctuation, adds a final period when missing, and only breaks a too-long sentence on `;` or `:`. If that break does not shorten the sentence, the whole sentence is kept, even past `max_len`. A long sentence with no `;` or `:` is kept whole |
| `NO_NUMBER_FILTER` | Sentinel object. `filter_numbers` does not look at it |

Private: `_numbers`, `_words_value`, `_numbers_spoken`, `_split_sentences`, and the word tables.

`_numbers` uses `\d+(?:[.,]\d+)?` and `format(float(...), "g")`, so `8,393` is the single value `8.393`, and `8 393` is the two values `8` and `393`.
`_GROUPED_NUM_RE` joins groups separated by space, comma, U+202F, or U+00A0, and it runs only when `spelled=True`. Under that flag `8 393` and `8,393` both become `8393`.

`_split_sentences` splits on `.!?…` only when whitespace follows and more text remains. `12.5` does not split. `1. Next` does.

`NO_NUMBER_FILTER` is a footgun if it is passed as `facts`. Upstream `story_cascade.py` tests `facts is not NO_NUMBER_FILTER` at the call site and only then calls `_apply_filter`. `_apply_filter` was not copied. `filter_numbers` will `json.dumps` the sentinel via `default=str`, so the bypass does not happen, and digits inside the object's `repr` can become allowed figures. Callers in VA-1 have to branch before the call, the way the cascade does.

`tests/test_spoken_guard.py` (5 tests):

| Test | What it actually locks |
|---|---|
| `test_invented_numbers_are_dropped` | `5153` kept from `distanceNm`, `42` dropped. Default `spelled=False` |
| `test_spelled_numbers_are_checked_too` | `cent soixante-dix-sept` → `177`, and that sentence is dropped against `{"nm": 120}` when `spelled=True` |
| `test_units_are_spoken` | `12 nm` in `en` and `fr` |
| `test_short_sentences_keep_whole_sentences` | The result starts with `Short one.`. It does not assert that the long tail was split |
| `test_film_fixture_contract` | `film_150_raw_2026-10-29.json` chapters each have `id`, `tA`, `tB`, `text`, and `filter_numbers(text, chapter)` drops nothing |

The film test passes the chapter dict, including `text`, as the facts. Every digit in the narration is therefore allowed. It checks that the splitter runs and that the four keys exist. It does not check that the figures exist in the metadata. See section 3.4.

Not covered: `NO_NUMBER_FILTER`, grouped thousands, `spelled=False` versus French `8 393` and English `8,393`, bare `nm`, `lang="en-US"`, the colon recursion guard, `quatre-vingt`, `milles` versus `mille`, string facts, or `film_integral_written_2026-10-29.json`.

### 1.6 Film fixtures

Both files are the upstream bytes. No `film_*.en.json`, `film_chapters.en.json`, `film_chapters.fr.json`, `grib_summary.json`, or `sea_state.json` exists here. Upstream `naviguide-simulator/server/tests/fixtures/` at `a4100faa` has these two JSON files and `FILM_DISCOURS_ETAT_2026-09-28.md`. The GRIB and sea-state snapshot files were not forgotten copies; they were never fixtures.

#### `film_150_raw_2026-10-29.json`

Top-level keys: `chapters` (18), `targetSeconds` (`150`).
Chapter keys: `id`, `tA`, `tB`, `text`, `anchors`, `fromName`, `toName`.
Ids `leg-0` … `leg-17`. `tA` and `tB` are monotonic. The span is `2026-05-15T08:00:00Z` → `2027-05-31T22:50:43Z`.
Narration is French and short (55–271 characters, 2,799 in total). Nine chapters use space-grouped thousands (`1 819`, `8 393`). No chapter contains the token `nm`.
61 anchors. Kinds present: `depart`, `escale`, `alert-on`, `project`, `zee-enter`. Anchor keys are `charIdx`, `t`, and sometimes `kind` and `place`.
One anchor (the last on `leg-17`) has no `kind`. On 12 of the 18 chapters at least one `charIdx` is past the end of `text` (the arrival anchor on `leg-3` sits at 365 while the text is 118 characters). Those indexes belong to a longer text than the one stored here. A narrator cannot seek this file by `charIdx`.

`tests/test_spoken_guard.py` is the only reader. The integral file is not.

#### `film_integral_written_2026-10-29.json`

Top-level keys: `_source`, `fr`, `en`.

`_source` is: "Film rédigé intégral réel (Nemotron Super + Ultra, Lightning EN), run du 29/10/2026 02 h 59 Toronto, lot fix/film-defauts-0125 ; textes seuls (ancres/évènements retirés)."

`fr` and `en` each hold `chapters` only. Eighteen chapters, same ids, same `tA` / `tB` / `fromName` / `toName` as the raw file. No `anchors`, no `targetSeconds`, no `lang` field, no source URL, no `fetched_at`.
Chapter text is the long written narration (French 11,448 characters, English 10,959). Zero of the 18 French texts equal the raw chapter text.
English distances use commas (`1,819`, `8,393`, `10,000`). French distances use spaces (`1 819`, `8 393`, `10 000`).
Several chapters also contain long integer tokens that are not in the metadata (for example `4903331` on `leg-1`).

Against metadata with `text` removed, `filter_numbers(..., spelled=False)` drops sentences in 16 of 18 raw chapters (`leg-6` and `leg-9` pass; their only figures already sit in the timestamps) and in 17 of 18 integral chapters in each language (`leg-9` passes).

Route encoded by both files, which is the chapter order a narrator has to walk:

| id | from | to | note for the voice plane |
|---|---|---|---|
| leg-0 | Saint-Maur | Ajaccio (Corse) | |
| leg-1 | Ajaccio (Corse) | Fort-de-France (Martinique) | |
| leg-2 | Fort-de-France (Martinique) | Pointe-à-Pitre (Guadeloupe) | |
| leg-3 | Pointe-à-Pitre (Guadeloupe) | Gustavia (Saint-Barthélemy) | |
| leg-4 | Gustavia (Saint-Barthélemy) | Marigot (Saint-Martin) | |
| leg-5 | Marigot (Saint-Martin) | Cayenne (Guyane) | |
| leg-6 | Cayenne (Guyane) | Halifax (Nouvelle-Écosse) | |
| leg-7 | Halifax (Nouvelle-Écosse) | Saint-Pierre (Saint-Pierre-et-Miquelon) | |
| leg-8 | Saint-Pierre (Saint-Pierre-et-Miquelon) | Halifax (Nouvelle-Écosse) | |
| leg-9 | Halifax (Nouvelle-Écosse) | Cayenne (Guyane) | flight, short text |
| leg-10 | Cayenne (Guyane) | Papeete (Polynésie française) | enters the Pacific |
| leg-11 | Papeete (Polynésie française) | Mata-Utu (Wallis-et-Futuna) | |
| leg-12 | Mata-Utu (Wallis-et-Futuna) | Nouméa (Nouvelle-Calédonie) | antimeridian leg; the longitude test's −176 → +166 case |
| leg-13 | Nouméa (Nouvelle-Calédonie) | Dzaoudzi (Mayotte) | |
| leg-14 | Dzaoudzi (Mayotte) | Tromelin (TAAF) | |
| leg-15 | Tromelin (TAAF) | Saint-Gilles (La Réunion) | |
| leg-16 | Saint-Gilles (La Réunion) | Europa (TAAF) | |
| leg-17 | Europa (TAAF) | La Rochelle | |

### 1.7 Other bootstrap files

`conftest.py` is the whole import mechanism:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "vendor" / "naviguide"))
```

`requirements-dev.txt` contains `pytest>=8` and nothing else. CI installs that file on Python 3.12 and runs `pytest -q`. It does not install a package.

`.github/workflows/tests.yml` triggers on every push and pull request, permissions `contents: read`.
`.github/workflows/gitleaks.yml` installs gitleaks `v8.21.2` and runs `gitleaks detect --source . --redact --verbose --exit-code 1` with `fetch-depth: 0`.

`.gitignore` ignores `.env` and `.env.*` except `.env.example`, `*.pem`, `*.key`, `secrets/`, virtualenvs, bytecode, tool caches, coverage, `snapshots/`, and `*.log`.

`.env.example` is names only. The secret values are empty. Names that the later packages will read: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`, `TWILIO_TWIML_APP_SID`, `ELEVENLABS_VOICE_ID`, `TTS_PROVIDER`, `STT_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `PUBLIC_BASE_URL`, `NAVIGUIDE_BASE_URL`, `SNAPSHOT_DIR`, `DAILY_CALL_MINUTES_CAP`, `KILL_SWITCH`.
Example non-secret defaults already filled in that file: TTS `ElevenLabs`, STT `Deepgram`, `GEMINI_MODEL=gemini-2.5-flash`, `NAVIGUIDE_BASE_URL=https://naviguide.fr`, `SNAPSHOT_DIR=./snapshots`, `KILL_SWITCH=false`.

`LICENSE` is the standard Apache-2.0 text. The appendix still says `Copyright [yyyy] [name of copyright owner]`. `NOTICE` is where this repo's copyright line actually is.

## 2. Captain usage map

No production code imports these modules. The map is the wiring VA-1 has to build. It follows the target architecture in `README.md`: NAVIGUIDE stays the heavy plane, a worker writes snapshots, the voice plane speaks chapter text and answers interrupts from those snapshots. The Captain does not write the film on the call.

### 2.1 `spoken_guard.filter_numbers` — number guard

Use it on every model-written answer (interrupt questions about the boat, the weather, the next stop) before that answer is spoken or logged.

```text
facts = the snapshot JSON the answer is allowed to cite
kept, dropped = filter_numbers(answer, facts, spelled=True)
```

`spelled=True` is required on the voice path. The default lets a model spell `cent soixante-dix-sept` or print `8 393` / `8,393` and slip past the guard. French integral chapters use spaces; English ones use commas.

The fact blob should be the snapshot (distances, dates, wind, coordinates), not the answer. A year or a time that appears in the snapshot stays allowed, which is the contract the docstring shares with upstream `logbook_chat.filter_numbers`.

When `kept` is empty and `dropped > 0`, the persona says it does not have that figure. Returning the empty string to TTS is silence on a phone call.

Do not run this guard on the frozen chapter text against metadata that omits `text`. That drops 16 of 18 raw chapters and 17 of 18 integral chapters, because the prose contains figures the metadata does not list. The authored chapter is the script. The guard is for new sentences.

`test_film_fixture_contract` does the opposite: it passes the chapter, text included, as the facts. Keep that test as a structural check, and add a separate test that an invented figure in an answer is dropped against a snapshot that does not contain the answer.

`NO_NUMBER_FILTER` is how upstream skips the guard for a reviewer verdict that quotes bad numbers without publishing them. VA-1 must keep that test at the call site. Passing the sentinel into `filter_numbers` does not skip the filter.

### 2.2 `spoken_guard.expand_spoken_units` — speakable units

Run it on text that is about to be spoken, after the number guard for model answers, and on snapshot fields that still say `nm`:

```text
expand_spoken_units(text, lang)  # "en" / "en-US" → "nautical miles"; anything else → "milles nautiques"
```

The frozen film already writes `milles` or `miles`, and neither fixture contains `nm`. The expander still matters for GRIB and sea-state answers, and for any snapshot field the worker stores with the abbreviation. Default `lang` is `fr`, so an English call that forgets the argument speaks French units.

`split_short_sentences` is the TTS chunker for the same path. It will not break a long sentence that has no `;` or `:`. Chapter text should be split before it is sent to the relay, and a chunk longer than the relay's limit has to be handled by the persona, because this helper will hand it back whole.

### 2.3 `ai_transparency` — flags in logs, harness, and metadata

Every model turn, in the phone orchestrator and in the text harness, goes through `enrich_llm_payload` before it is logged or attached to call metadata. Async writers can use `with_ai_transparency` once they exist; that decorator has no runtime test here, so VA-1 adds one when the first writer lands.

The flag set this module knows is the NAVIGUIDE set (Nemotron family, OpenRouter, Claude, NIM, `cache`, `gpt-oss`). It does not know Gemini. The example model in `.env.example` is `gemini-2.5-flash`, which this module marks `ai_generated: False`.

Keep the vendored file byte-identical. Put a Voice AI wrapper next to the provider that records `gemini` as AI-generated, then call `enrich_llm_payload` only for sources the vendored module already understands, or teach the wrapper to set `ai_generated`, `ai_model`, `model`, and `generated_at` itself for Gemini. Editing `vendor/naviguide/ai_transparency.py` would break the blob match in section 1.2; if VA-1 does edit it, the Provenance table has to record the change.

Speaking a frozen chapter is not a new generation. The snapshot envelope should carry the film's own `ai_generated` / `ai_model` / `generated_at` (the integral `_source` says Nemotron Super + Ultra, and Lightning for English, run of 29 October 2026), and the persona copies those flags into the log. It does not call the model to rewrite the chapter.

`rules` and `budget` stay `ai_generated: False`. A `+local` engine stays false even when the source name is a Nemotron. A `cache:<model>` hit stays attributed to `<model>`, which is what the harness wants when it replays a snapshot.

### 2.4 `longitude` — boat position, GRIB, sea state

The worker and any on-call sea-state read normalise longitude only through this module.

| Call | Where |
|---|---|
| `wrap_lon` | Boat longitude before a query that expects `[-180, 180]`, and before a position is stored on the snapshot |
| `wrap_lon_into(lon, west)` | GRIB or HYCOM grids addressed as `[west, west+360)`. The tests use west `74` |
| `lon_east_of` | A wrapped longitude shifted until it sits on the east side of a grid's western edge. The result may be above `180` |
| `unwrap_lon(prev, lon)` | Continuous track from the previous fix. A missing previous fix does not fold; call `wrap_lon` in that case |
| `delta_lon` | Shortest signed difference for course and for "how far east or west of the boat" |
| `interp_lon_shortest` | Positions interpolated along the short arc |

Leg-12 of the film is Mata-Utu → Nouméa. That is the antimeridian case already pinned by `test_interp_lon_shortest`: −176 to +166 is 18° west, midpoint 175, and must not be interpolated the long way across the globe. Leg-10 and leg-11 (Cayenne → Papeete → Mata-Utu) are the Pacific approach. GRIB, `/wave`, and `/current` for those legs are wrong if a hand-rolled `% 360` is used instead of this module.

Non-finite input comes back non-finite and must be rejected before a query is sent. The functions do not raise.

### 2.5 `tests/fixtures/naviguide/film_*.json` — chapter contract

The Captain narrates a frozen film, chapter by chapter, and does not ask a model to write it.

- Order is `leg-0` … `leg-17` for both languages. Timestamps and port names already match across raw, `fr`, and `en`.
- The voice plane speaks `film_chapters.{en,fr}.json` from the snapshot store (README), not these test files directly. Until the worker exists, the harness reads the fixtures.
- The raw file is the 150-second structural contract (keys, order, anchors). The integral file is the prose, in both languages, with anchors already removed.
- Interrupt: remember `(leg id, sentence index)`, answer from the snapshots, then resume that sentence. Resume does not restart the leg and does not generate a new chapter.
- Seek by `id` and `tA`/`tB`. Do not seek the raw file by `charIdx` (section 1.6).
- Language comes from the call, and selects `fr` or `en` plus the `lang` argument of `expand_spoken_units`.

The contract test that exists today locks only the raw French file's keys and a tautological number check. The English prose and the integral prose have no test.

## 3. Gaps list

### 3.1 Missing English film fixture

Missing as a file: there is no `film_*.en.json`, and there is no `film_chapters.en.json` / `film_chapters.fr.json`.

What does exist: `film_integral_written_2026-10-29.json` → `en.chapters`, eighteen English chapters aligned with `fr` and with the raw ids. No test loads it. It is not a snapshot envelope: no endpoint URL, no `fetched_at`, no `ai_model`.

VA-1 can promote `en.chapters` and `fr.chapters` into the snapshot shape instead of writing new narration. The raw file stays the structural fixture. A new test should load the English chapters, check the same ids and timestamps as `fr`, and run `expand_spoken_units(..., "en")` on a sample that contains `nm` once sea-state fixtures exist.

### 3.2 Missing GRIB and sea-state fixtures

Missing, in this repo and in the upstream fixture directory at `a4100faa`:

- `grib_summary.json`
- `sea_state.json`
- any saved response body for `GET /voyage/official/grib`, `POST /wave`, or `POST /current`

The README names the endpoints the worker will call:

- `GET /voyage/official/film?lang=&seconds=&style=`
- `GET /voyage/official/grib?lat=&lon=&t=`
- `POST /wave` and `POST /current` (position body, rate-limited on the server)

VA-1 should freeze small response bodies, with longitude already expressed the way the client will send it (`wrap_lon` or `wrap_lon_into` documented on the fixture), under `tests/fixtures/naviguide/`. Suggested envelope, the body left as the upstream JSON:

```json
{
  "source": "https://naviguide.fr/voyage/official/grib",
  "query": {"lat": 0.0, "lon": 0.0, "t": "2026-10-29T00:00:00Z"},
  "fetched_at": "2026-10-29T03:00:00Z",
  "body": {}
}
```

Same envelope for `/wave` and `/current`. The number guard's fact blob for a weather answer is this envelope, so a fixture that contains only prose and no figures cannot lock `filter_numbers`.

### 3.3 Import, `sys.path`, and packaging

These are the defects VA-1 has to remove. They are reproduced, not theoretical.

1. `vendor/naviguide` is a directory of scripts, not a package. There is no `__init__.py` anywhere in the repository, and no build backend.
2. The only reason the tests import is `conftest.py` inserting `vendor/naviguide` at `sys.path[0]`.
3. The three test modules use bare imports: `from longitude import ...`, `from ai_transparency import ...`, `from spoken_guard import ...`.
4. Outside pytest, on Python 3.12.3 from the repo root: `import longitude` raises `ModuleNotFoundError: No module named 'longitude'`.
5. `pytest -q --import-mode=importlib` still passes, because the conftest mutates `sys.path` before the test modules are imported. Switching import mode does not remove the hack.
6. Those three top-level names sit in front of site-packages for the whole pytest process. `longitude` is an easy name to shadow.
7. `requirements-dev.txt` cannot install the code. CI never runs `pip install -e .`. There is nothing to install.
8. No production module imports the vendored code, because there is no production module.

VA-1 keeps the 31 tests passing by changing the import paths and deleting the `sys.path` insert. It does not need to change assertions. The vendored function bodies stay as they are.

Relative imports inside `longitude.py`, `ai_transparency.py`, or `spoken_guard.py` would fail today, because pytest loads them as top-level modules. Leave those three files free of package-relative imports. A new `__init__.py` may use relative imports; the copied modules must not.

### 3.4 Other contract gaps the same change should close

- Gemini (the model named in `.env.example`) is classified as not AI-generated. Wrapper in `voice_ai`, vendored file left byte-identical, Provenance updated if the vendored file is edited.
- `with_ai_transparency` has no runtime test.
- `filter_numbers` defaults to `spelled=False`, which mis-reads the thousands separators actually used in the fixtures.
- The film contract test does not ground figures in metadata, and it does not open the integral file.
- Raw-film `charIdx` values run past `text` on 12 chapters. The persona seeks by `id` and timestamps.
- `NO_NUMBER_FILTER` is public and inert inside `filter_numbers`.

## 4. Licence and provenance

### 4.1 What is in place

- `LICENSE` is the Apache Licence 2.0. `README.md` states that the project is Apache-2.0 and that vendored NAVIGUIDE files stay under their MIT notice.
- `NOTICE` names Association Berry-Mappemonde (2026) and states that the product includes NAVIGUIDE, Copyright (c) 2026 Berry-Mappemonde, MIT, with the pointer `vendor/naviguide/LICENSE-NAVIGUIDE-MIT`.
- `LICENSE-NAVIGUIDE-MIT` is the full MIT text and is byte-identical to NAVIGUIDE `LICENSE` and `LICENSE-MIT` at `a4100faa`, including `Copyright (c) 2026 Berry-Mappemonde`.
- `longitude.py` and `ai_transparency.py` match upstream byte for byte. Those upstream files have no in-file copyright header either. The notice travels with the directory licence, which is the right place for an unmodified copy of those modules.
- `spoken_guard.py` is a substantial excerpt. Its docstring carries the copyright line, the MIT name, the upstream path, and the commit. The function bodies match `story_cascade.py`. The full permission paragraph is the sibling `LICENSE-NAVIGUIDE-MIT`, which sits in the same directory.
- The Provenance table in `README.md` matches section 1.2, including "change: none" on the byte-identical files and the description of the spoken-guard extraction.

Directory-level MIT preservation for `vendor/naviguide/` is in place.

### 4.2 Incomplete items VA-1 should fix

1. The copied tests are not covered by a nearby MIT notice. `tests/naviguide/test_longitude.py` is a byte-identical copy of MIT-licensed NAVIGUIDE software, and `tests/naviguide/test_ai_transparency.py` is that software with one test removed. Both live outside `vendor/naviguide/`. Neither file has a copyright line. `NOTICE` does not name them. Add a one-line provenance header to each copied test (path, commit `a4100faa`, MIT, pointer to `vendor/naviguide/LICENSE-NAVIGUIDE-MIT`) and name those two paths in `NOTICE`. `tests/test_spoken_guard.py` is original to this repo; it stays under Apache-2.0 and does not need the MIT header.
2. `spoken_guard.py` cites MIT and the copyright holder and does not include the permission paragraph. That is enough while `LICENSE-NAVIGUIDE-MIT` remains in the same directory as the module. If VA-1 moves the module, the licence file moves with it. Do not ship `spoken_guard.py` alone.
3. `NOTICE` says "Association Berry-Mappemonde". The MIT line says "Berry-Mappemonde", which is the upstream wording. Leave the MIT line unchanged. Leave the Apache appendix placeholder alone; `NOTICE` is the copyright notice for this project. Filling the appendix would fork the standard licence text for no gain.

### 4.3 Do not do this in the name of attribution

- Do not add a header inside `longitude.py` or `ai_transparency.py`. They are documented as unmodified, and the blob check depends on that. Point at the licence from the new package `__init__.py` instead.
- Do not rewrite `Copyright (c) 2026 Berry-Mappemonde` to the association name.
- Do not drop `LICENSE-NAVIGUIDE-MIT` when the import path becomes `voice_ai.naviguide`.

## 5. Package layout proposed for VA-1+

Python 3.12, installable, no `sys.path` mutation in production or in tests.
The vendored modules stay on disk under `vendor/naviguide/` so the Provenance paths remain true. Setuptools maps that directory to the import package `voice_ai.naviguide`.

```text
pyproject.toml
voice_ai/
  __init__.py
  app/
    __init__.py
    main.py            # FastAPI app
    twiml.py           # /twiml
    relay.py           # /ws Conversation Relay
    signatures.py      # Twilio signature check
    llm.py             # provider interface
  worker/
    __init__.py
    snapshot.py        # NAVIGUIDE snapshot worker
  harness/
    __init__.py
    __main__.py        # python -m voice_ai.harness
  persona/
    __init__.py
    captain.py         # interrupt / resume state
    film.py            # chapter walker
  naviguide_ext/
    __init__.py        # Gemini transparency wrapper, NO_NUMBER_FILTER call-site helper
vendor/naviguide/
  __init__.py          # new, re-exports only; copied modules untouched
  LICENSE-NAVIGUIDE-MIT
  longitude.py
  ai_transparency.py
  spoken_guard.py
tests/
  naviguide/           # same tests, imports rewritten
  test_spoken_guard.py
  fixtures/naviguide/
```

`voice_ai/naviguide_ext/` is original code (Apache-2.0). It is the place for the Gemini flag and for the `facts is NO_NUMBER_FILTER` branch. It imports `voice_ai.naviguide` and does not copy the MIT bodies.

`vendor/naviguide/__init__.py` is new and small. It re-exports with relative imports and points at the MIT file in its docstring. The three copied modules stay byte-identical and keep absolute-free, sibling-free imports.

```python
"""Vendored NAVIGUIDE helpers. MIT; see LICENSE-NAVIGUIDE-MIT in this directory."""
from .ai_transparency import (
    enrich_llm_payload,
    is_ai_generated_source,
    text_is_ai_generated,
    transparency_fields,
    with_ai_transparency,
)
from .longitude import (
    delta_lon,
    interp_lon_shortest,
    lon_east_of,
    unwrap_lon,
    wrap_lon,
    wrap_lon_into,
)
from .spoken_guard import (
    NO_NUMBER_FILTER,
    expand_spoken_units,
    filter_numbers,
    spelled_numbers_to_digits,
    split_short_sentences,
)
```

Proposed `pyproject.toml`:

```toml
[build-system]
requires = ["setuptools>=69"]
build-backend = "setuptools.build_meta"

[project]
name = "berry-mappemonde-voice-ai"
version = "0.0.0"
requires-python = ">=3.12"
dependencies = [
  "fastapi",
  "uvicorn",
  "httpx",
  "pydantic",
]

[project.optional-dependencies]
dev = [
  "pytest>=8",
  "pytest-asyncio",
  "ruff",
]

[tool.setuptools]
packages = [
  "voice_ai",
  "voice_ai.app",
  "voice_ai.worker",
  "voice_ai.harness",
  "voice_ai.persona",
  "voice_ai.naviguide_ext",
  "voice_ai.naviguide",
]

[tool.setuptools.package-dir]
"voice_ai.naviguide" = "vendor/naviguide"

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"

[tool.ruff]
target-version = "py312"
src = ["voice_ai", "vendor/naviguide", "tests"]
line-length = 100
```

Dependency names are the VA-1 set. `pytest>=8` is the bound this repo already uses. VA-1 resolves the others on Python 3.12 when it creates the file. The Twilio Python SDK is not in that set; the signature check can use `hmac`, `hashlib`, and `base64` from the standard library.

If the `package-dir` map mis-builds on the setuptools version VA-1 pins, move the three modules and `LICENSE-NAVIGUIDE-MIT` to `voice_ai/naviguide/` and leave `vendor/naviguide/README` stating the new path. Update the Provenance table in the same commit. Do not maintain two copies of the modules.

Imports tests must grow, and then the `sys.path` insert is deleted:

```python
from voice_ai.naviguide.longitude import (
    delta_lon,
    interp_lon_shortest,
    lon_east_of,
    unwrap_lon,
    wrap_lon,
    wrap_lon_into,
)
from voice_ai.naviguide.ai_transparency import (
    enrich_llm_payload,
    is_ai_generated_source,
    text_is_ai_generated,
    transparency_fields,
)
from voice_ai.naviguide.spoken_guard import (
    expand_spoken_units,
    filter_numbers,
    spelled_numbers_to_digits,
    split_short_sentences,
)
```

CI today never installs a package. The commit that deletes `conftest.py`'s `sys.path` insert also updates `.github/workflows/tests.yml` to `pip install -e ".[dev]"` (or installs `requirements-dev.txt` plus the package). Until that lands, `import voice_ai` fails in CI the same way `import longitude` fails outside pytest today. Keep `requirements-dev.txt` if something external still reads it; the source of truth becomes `pyproject.toml`.

Run the app with `uvicorn voice_ai.app.main:app --host 0.0.0.0 --port ${PORT:-8000}`.

### 5.1 `voice_ai/app/` — Conversation Relay

- `POST /twiml` (and `GET` if the Twilio console fetches the URL) returns TwiML that `<Connect>`s `<ConversationRelay>` to `wss://<PUBLIC_BASE_URL host>/ws`.
- `signatures.py` checks `X-Twilio-Signature` on `/twiml` with HMAC-SHA1 over the public URL and the form body, using `TWILIO_AUTH_TOKEN`. A missing or mismatched header is a rejection. The token is not logged.
- The WebSocket does not carry that HTTP header. `/twiml` embeds a per-call token in the socket URL, and `/ws` accepts the connection only when the token matches a call this process just authorised.
- `/ws` handles the Conversation Relay session (start, caller speech, interrupt, playback). It calls the persona. It does not call NAVIGUIDE.
- `llm.py` is the provider interface the persona depends on. Gemini is the first implementation, behind the interface, so the harness can substitute a fake:

```python
class LLMProvider(Protocol):
    name: str
    async def complete(
        self, *, system: str, user: str, tools: list[ToolSpec] | None = None
    ) -> LLMTurn: ...

@dataclass
class LLMTurn:
    text: str
    source: str
    model: str
```

The persona runs `filter_numbers(..., spelled=True)` and `expand_spoken_units` on `LLMTurn.text`, then the transparency wrapper, then the log. The provider does not speak and does not filter.

### 5.2 `voice_ai/worker/` — snapshot worker

One process, off the call path. Once per GFS cycle, `httpx` against `NAVIGUIDE_BASE_URL`:

- `GET /voyage/official/film?lang=fr` and `lang=en`, written to `film_chapters.fr.json` and `film_chapters.en.json`
- `GET /voyage/official/grib?lat=&lon=&t=` with `lon` passed through `wrap_lon` or `wrap_lon_into`, written to `grib_summary.json`
- `POST /wave` and `POST /current` with the same position, folded into `sea_state.json`

Each file carries `source`, the query, `fetched_at`, and the body. Output directory is `SNAPSHOT_DIR` (gitignored). Failures leave the previous snapshot in place and record the error on the snapshot; a call never blocks on this process.

### 5.3 `voice_ai/harness/` — text-only terminal

`python -m voice_ai.harness` drives the same persona as `/ws`, with stdin as the caller and stdout as the Captain. No Twilio, no audio. It reads `SNAPSHOT_DIR` when the files exist and the fixtures under `tests/fixtures/naviguide/` otherwise. The harness logs the same transparency fields as the phone path, which is how a Gemini session is shown to be flagged before any handset is involved.

### 5.4 `voice_ai/persona/` — Captain and film narrator

`film.py` loads one language, walks `leg-0` … `leg-17`, and yields sentences from `split_short_sentences`. It does not call the provider.

`captain.py` holds `(leg id, sentence index)`. An interrupt freezes that pair, asks the provider with the snapshots as the tool context, speaks the filtered answer, and resumes the same sentence. A chapter is never regenerated to cover the gap.

The provider is not given the job of inventing distances, dates, or wind. If the guard drops every sentence, the Captain says the snapshot does not contain that figure and offers to resume.

### 5.5 What VA-1 changes, and what it leaves alone

Change: `pyproject.toml`, package directories, `vendor/naviguide/__init__.py`, the three import lines, deletion of the `sys.path` insert, the CI install step, provenance headers on the two copied tests, a `NOTICE` line naming those tests.

Leave byte-identical: `longitude.py`, `ai_transparency.py`, `LICENSE-NAVIGUIDE-MIT`, `test_longitude.py`, both film fixtures. `spoken_guard.py` stays body-identical; its docstring already carries the attribution. `test_spoken_guard.py` assertions stay. New tests are added beside them for the English chapters, the snapshot fixtures, Gemini flags, and `with_ai_transparency`.

## 6. Verification

Command, from the repo root, the same one CI runs after `pip install -r requirements-dev.txt` on Python 3.12:

```text
$ python -m pytest -q
...............................                                          [100%]
31 passed in 0.05s
```

Local interpreter: Python 3.12.3. Resolved pytest: 9.2.0 (from `pytest>=8`).

Also run:

```text
$ python -m pytest -q --import-mode=importlib
...............................                                          [100%]
31 passed in 0.02s
```

```text
$ python -c 'import longitude'
ModuleNotFoundError: No module named 'longitude'
```

The suite is green because of the `sys.path` insert, including under importlib mode. The bare import fails. That is the packaging gap in section 3.3, and it is unchanged by this docs-only commit.

Collected tests: 20 in `tests/naviguide/test_longitude.py` (12 parametrized `wrap_lon` cases plus 8 functions), 6 in `tests/naviguide/test_ai_transparency.py`, 5 in `tests/test_spoken_guard.py`.
