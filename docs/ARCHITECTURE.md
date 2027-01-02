# Architecture

VA-15 map of the Captain voice plane, for the W7 feature freeze and the W8 Devpost submission.
The stack decision this map assumes is the raw Conversation Relay spike in
[docs/VA-7-TAC-vs-CR.md](VA-7-TAC-vs-CR.md)
([PR #3](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/3),
branch `docs/va-7-tac-vs-cr`). That file is not copied into this pull request.

The served process is one Captain: `uvicorn voice_ai.orchestrator.app:create_captain_app --factory`. Each `/ws` gets its own `CaptainOrchestrator` (history, language, narration cursor, reconnect checkpoint). The tool registry, snapshot reader, model, caller-memory store, and reconnect store are shared. `RelaySession` remains a library used by the VA-4 tests. It is not a second served Captain.

## Runtime independence

The voice process is independent of the expedition sites that are submitted
alongside this repository. A call reads local JSON only. The snapshot worker,
which runs off the call, writes that JSON from two sources:

- Film chapters are embedded in `voice_ai/worker/film_data.py` (`FILM_SOURCE = "embedded:voice_ai.worker.film_data"`). The worker copies them into `film_chapters.en.json` and `film_chapters.fr.json`. It does not fetch the film. That film is the 2026 virtual simulation. `FilmNarration` frames each spoken sentence (`voice_ai/persona/framing.py`) before `LiveNarration` plays it: a 2026 date is the simulation, and a line such as "Today, the boat is in La Rochelle" is not spoken as the live position. The official expedition stays departure on 15 May 2027, a crew of 6, and a route of 38747 nautical miles (`route_nm`, role `official_naviguide_route`). `approach_nm` values are the simulation legs. Their sum is `simulated_approach_nm` (39384). That sum is not the official route. English route distances are spoken as "nautical miles".
- Sea state and wind are direct HTTPS GET requests to Open-Meteo, and only those two URLs: `https://marine-api.open-meteo.com/v1/marine` and `https://api.open-meteo.com/v1/forecast` (`MARINE_ENDPOINT`, `FORECAST_ENDPOINT` in `voice_ai/worker/snapshot.py`). `assert_public_upstream` refuses every other method, host, path, port, and userinfo.

Zero runtime HTTP calls go to the submitted sites:

- `naviguide.fr`
- `escales.naviguide.fr`
- `blueintelligence.online`

`voice_ai.worker.assert_public_upstream` raises `UpstreamViolation` for those hosts before a client is used. The same three hosts are `SUBMITTED_DOMAINS` in `voice_ai/eval/grid.py` and `FORBIDDEN_HOSTS` in `tests/worker/test_snapshot.py` and `tests/tools/conftest.py`. The call path (`persona`, `harness`, `narration`, `tools`, `actions`, `resilience`) reads `SNAPSHOT_DIR` or the packaged fixtures through `voice_ai.worker.read_snapshot`. Proof and test names are in [SAFETY-AND-GUARDRAILS.md](SAFETY-AND-GUARDRAILS.md) under C7.

The four snapshot files, each with `source`, `fetched_at`, and `stale`, are:

| File | Writer | Reader |
|---|---|---|
| `film_chapters.en.json` | `voice_ai.worker.snapshot._write_film` | `voice_ai.persona.film`, `voice_ai.narration.controller`, `voice_ai.tools.film` |
| `film_chapters.fr.json` | same | same |
| `sea_state.json` | `_fetch_sea` from the marine endpoint | `voice_ai.tools.weather.get_boat_position_and_weather` |
| `grib_summary.json` | `_fetch_wind` from the forecast endpoint | same |

`voice_ai.harness.snapshots.load_snapshot_facts` loads whichever of the four files are present and passes them to `guard_spoken_reply` as the only figures the Captain may speak.

## Diagram

```mermaid
flowchart TB
  caller[Caller]
  browser[Browser map and film player]
  twilio[Twilio Conversation Relay]
  app["create_captain_app<br/>POST /twiml and WebSocket /ws"]
  loop["CaptainOrchestrator<br/>one instance per call"]
  persona[voice_ai.persona]
  narration[voice_ai.narration]
  tools[voice_ai.tools]
  actions[voice_ai.actions]
  resilience[voice_ai.resilience]
  guard["voice_ai.naviguide_ext<br/>guard_spoken_reply and attach_ai_transparency"]
  llm["LLMProvider<br/>live calls: Microsoft Azure, then Nebius<br/>tests: fake"]
  snap[(Local snapshot JSON)]
  harness[voice_ai.harness]
  eval[voice_ai.eval]
  worker[voice_ai.worker.run_snapshot]
  filmdata[Embedded film_data]
  meteo[Open-Meteo marine and forecast]
  blocked[Submitted sites]

  caller --> twilio
  twilio <--> app
  app --> loop
  harness --> loop
  eval -. scores .-> loop
  loop --> resilience
  loop --> persona
  loop --> narration
  loop --> tools
  loop --> actions
  loop --> llm
  llm --> guard
  persona --> guard
  narration --> browser
  narration --> snap
  tools --> snap
  persona --> snap
  harness --> snap
  filmdata --> worker
  meteo --> worker
  worker --> snap
  worker -. refused by assert_public_upstream .-> blocked
  loop -. zero HTTP .-> blocked
```

One caller turn on `CaptainRelaySession`. The socket keeps reading while a reply or the film is generating. A generation counter is checked before every `send_json`. `TextSession` remains the text harness used by part of the eval grid:

```mermaid
sequenceDiagram
  participant Caller
  participant Relay as CaptainRelaySession
  participant Orch as Call loop
  participant Mem as resilience
  participant Nar as narration
  participant Tools as tools
  participant LLM as LLMProvider
  participant Guard as naviguide_ext

  Caller->>Relay: prompt or interrupt or dtmf
  Relay->>Orch: final voicePrompt
  Orch->>Mem: AntiFraudGuard.inspect
  Orch->>Orch: refuse_money before any model
  alt money or open circuit
    Orch-->>Caller: fixed refusal or block
  else question during a chapter
    Orch->>Nar: pause and detour
    Nar-->>Caller: narration_interrupted and map frame
    Orch->>Tools: local snapshot tool
    Tools-->>Orch: ToolResult facts
    Orch->>LLM: system prompt plus facts
    LLM-->>Guard: raw text
    Guard-->>Caller: guarded sentence and ai_transparency
    Orch->>Nar: resume
  end
```

`dtmf` frames stop in `CaptainRelaySession`: the handler logs the event without the digit. On the `PSTN_WELCOME_MENU_NUMBER` line, 1 chooses chat and 2 starts the story. On every call, 9 deletes what the app holds about the caller, and the Captain says whether that worked. A key pressed over the AI notice makes the Captain repeat it, after the answer when the key was 9. Every other digit is ignored. Digits are not appended to history and are not passed to a model or a payment API. A callback note is an email from `CallbackNotes`, sent only after a clear yes. The TwiML that opens the call has no `<Dial>`. When `CREW_DIAL_NUMBER` is set and the caller asks for the crew, `POST /twiml/crew-transfer` returns one `<Dial>` to that number.

## Module map

| Package | Path | Responsibility | Branch | Tests |
|---|---|---|---|---|
| `app` | `voice_ai/app/` | Library Conversation Relay pieces: TwiML, Twilio signatures, `RelaySession`, and `CallTokenStore`. `create_app` is the test app for that library. The served process does not use `voice_ai.app.main:app`. | `feat/va-5-text-harness` `4cebfd9`, [PR #9](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/9). Relay starter is [PR #4](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/4). Barge-in and language are [PR #8](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/8). | `tests/app/test_relay.py`, `tests/app/test_twiml.py`, `tests/app/test_signatures.py`, `tests/app/test_barge_in_language.py`, `tests/app/test_llm.py` |
| `worker` | `voice_ai/worker/` | Off-call snapshot writer and `read_snapshot` / `read_snapshots`. Film from `film_data.py`. Weather from the two Open-Meteo GETs, gated by `assert_public_upstream`. One run per GFS cycle (`gfs_cycle_id`). | `4cebfd9`, also [PR #6](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/6) | `tests/worker/test_snapshot.py` |
| `persona` | `voice_ai/persona/` | Captain prompts, `FilmNarration` cursor `(chapter_id, sentence_index)`, and the money gate `refuse_money` / `Captain.reply`. | `4cebfd9`, persona [PR #5](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/5) | `tests/persona/test_prompts.py`, `tests/persona/test_film.py`, `tests/persona/test_guard.py` |
| `naviguide_ext` | `voice_ai/naviguide_ext/` | `guard_spoken_reply` over vendored `filter_numbers`, and `attach_ai_transparency` (Azure, Nebius and Gemini, plus the vendored sources). Vendored modules stay in `vendor/naviguide/`, imported as `voice_ai.naviguide`. | `4cebfd9`, [PR #7](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/7) | `tests/naviguide_ext/test_guard.py`, `tests/naviguide_ext/test_transparency.py`, `tests/naviguide_ext/test_exports.py`, `tests/test_spoken_guard.py`, `tests/naviguide/test_ai_transparency.py` |
| `harness` | `voice_ai/harness/` | Text Captain. `python -m voice_ai.harness`. `TextSession.handle` refuses money, loads local snapshots, calls the provider, then `guard_spoken_reply` and `attach_ai_transparency`. Fake LLM by default. | `4cebfd9`, [PR #9](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/9) | `tests/harness/test_session.py` |
| `narration` | `voice_ai/narration/` | `LiveNarration` over `FilmNarration`. `play`, `pause`, `resume`, `detour`, `switch_language`. In-process `EventBus` of `chapter_started`, `chapter_paused`, `chapter_resumed`, `chapter_completed`, `narration_interrupted`, encoded as WebSocket text or SSE by `MapSyncProtocol`. Local film files only. | `feat/va-8-live-narration-sync` `7979ee7`, [PR #13](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/13) | `tests/narration/test_playback.py`, `tests/narration/test_sync.py`, `tests/narration/test_language.py`, `tests/narration/test_detour.py` |
| `tools` | `voice_ai/tools/` | Five deterministic tools, no sockets: `get_boat_position_and_weather`, `get_next_stops`, `get_stop_details`, `get_expedition_facts`, `get_film_chapter_info`. Registry: `captain_registry`. Spoken lines must survive `filter_numbers` (`voice_ai/tools/grounding.py`). Route facts are vendored in `voice_ai/tools/data/expedition.json`. | `feat/va-9-track1-tools` `5965720`, [PR #14](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/14) | `tests/tools/test_isolation.py`, `tests/tools/test_registry.py`, `tests/tools/test_route.py`, `tests/tools/test_snapshots.py` |
| `actions` | `voice_ai/actions/` | `MockSmsSender` for allowlisted `https://www.berrymappemonde.org` pages only. `CallbackNotes` emails the crew through Brevo after a clear yes. `MockHandoffManager` tickets, for the demo page only. `FillerLineProvider` when latency exceeds the threshold. No live SMS, no SIP transfer, no payment fields. | `feat/va-10-sms-handoff-fillers` `8616aa8`, [PR #10](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/10) | `tests/actions/test_sms_link.py`, `tests/actions/test_handoff.py`, `tests/actions/test_fillers.py` |
| `resilience` | `voice_ai/resilience/` | Salted SHA-256 caller memory (`JsonMemoryStore`, `SqliteMemoryStore`), `SessionReconnectManager`, `FallbackLLMProvider`, `AntiFraudGuard` circuit breaker. | `feat/va-11-resilience-memory` `a1d0653`, [PR #11](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/11) | `tests/resilience/test_memory.py`, `tests/resilience/test_reconnect.py`, `tests/resilience/test_fallback.py`, `tests/resilience/test_antifraud.py`, `tests/resilience/test_boundaries.py` |
| `eval` | `voice_ai/eval/` | W6 grid. `python -m voice_ai.eval` runs the fake LLM, prints a Markdown table and a JSON scorecard, and exits non-zero on a failed row. `NetGuard` counts socket attempts. Critical rows: invented numbers, money, submitted domains. | `feat/va-12-eval-harness` `d61cddf`, [PR #12](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/12). Rubric write-up on that branch: `docs/VA-12-EVAL-GRID.md`. | `tests/eval/test_eval.py` |
| `orchestrator` | `voice_ai/orchestrator/` | The served Captain. `create_captain_app` exposes `GET /healthz`, `POST /twiml`, and WebSocket `/ws`. `handle_captain_relay` builds one `CaptainOrchestrator` per socket. Money is refused before the model. Every spoken reply passes `guard_spoken_reply`. The model system prompt is `voice_ai.persona.prompts.system_prompt`. `VOICE_AI_CALLER_SALT` hashes caller memory; a missing salt keeps memory in the call. | This branch | `tests/orchestrator/test_relay.py`, `tests/orchestrator/test_scripted_call.py`, `tests/orchestrator/test_routing.py`, `tests/eval/test_eval.py` |

`pyproject.toml` installs the voice-plane packages, including `voice_ai.orchestrator`, `voice_ai.tools`, and the vendored `voice_ai.naviguide` map. `voice_ai/tools/data/expedition.json` is package data so the image can read the route without a network call.

## What each plane owns

**Voice plane (a live call).** `POST /twiml` checks `X-Twilio-Signature` in `voice_ai/app/signatures.py` and returns `<Connect><ConversationRelay applicationReconnect="true">` from `voice_ai/app/twiml.py`. That document has no `<Dial>`; only `POST /twiml/crew-transfer` can return one, when `CREW_DIAL_NUMBER` is set. `/ws` accepts the socket only with the per-call token from `CallTokenStore`, then `fork_call()` so two calls do not share history or language. Spoken text that reaches the caller has passed `guard_spoken_reply`. Money turns are answered by `refuse_money` before `LLMProvider` is called, and those text frames include `interruptible: false`. A reconnect `setup` (`connectionType` `reconnect`) restores that call's checkpoint. DTMF only drives the welcome menu, the repeat of the AI notice, and 9 for "forget me"; it never reaches a model or a payment. Caller memory uses `VOICE_AI_CALLER_SALT`. When that variable is unset, the call keeps its history in memory and does not write the caller store. A money turn is stored as `[redacted money request]`, and card-like digit runs are masked in logs.

**AI providers (a live call).** Whatever the fixed rules and the local tools do not answer goes to a model, with the conversation so far, after the email addresses and long numbers that the code recognises are removed. Microsoft Azure comes first. For our type of deployment, [Microsoft says](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/deployment-types) that Azure processes the text only inside its EU data zone. Nebius is only a reserve: it receives the same text when Azure is too slow to start, fails before its first word, or is being skipped after errors or too many requests (up to five minutes at a time). Zero Data Retention is on at Nebius, but processing in Europe is not guaranteed there. `LLM_CHAIN` on Render sets the order ([DEPLOYMENT.md](DEPLOYMENT.md#llm-failover-chain)). What each company may keep is in [the Devpost draft](DEVPOST-SUBMISSION-DRAFT.md#what-is-kept-from-a-call-and-for-how-long).

**Snapshot plane (off the call).** `python -m voice_ai.worker` runs `run_snapshot` once per 6-hour GFS cycle. Missing boat position still writes the film files and writes an error envelope for sea and wind, with no HTTP (`tests/worker/test_snapshot.py::test_missing_position_writes_films_without_http`). A failed fetch keeps the previous payload and marks it stale. On the call, `get_boat_position_and_weather` also treats a report as old when `fetched_at` is missing, invalid, or more than 6 hours 15 minutes ago (`MAX_REPORT_AGE`: one update cycle plus a margin for the run), so a stopped worker is noticed.

**Submitted sites.** They stay outside this process. The VA-7 note's "heavy plane" (Copernicus, GRIB writing, film writing) is not a runtime dependency of this repository. Film text that the Captain speaks is the embedded copy. Weather the Captain speaks is the Open-Meteo snapshot on disk.

## Conversation Relay, not Agent Connect

[docs/VA-7-TAC-vs-CR.md](VA-7-TAC-vs-CR.md) recommends raw Conversation Relay: `<Connect><ConversationRelay>` plus this FastAPI WebSocket. The reasons that bind the module map:

- Narration needs `text` frames (`last`, and `interruptible` on a money refusal), the `interrupt` event's `utteranceUntilInterrupt`, and a mid-call `language` message. `CaptainRelaySession` sends those frames. `voice_ai/app/language.py` builds the language message: `ttsLanguage` and `transcriptionLanguage` together. `RelaySession` in `voice_ai/app/relay.py` stays the library used by the VA-4 tests.
- `filter_numbers` drops whole sentences, so the loop yields `split_short_sentences` output after the guard, not raw tokens. `voice_ai/persona/film.py` splits chapter text once with `split_short_sentences`.
- The live chapter cursor is app state (`NarrationCursor`, saved by `voice_ai.resilience.memory` under a caller hash). Twilio Conversation Memory stays off the hot path, as the spike recommends.
- The no-money sentence is sent with `interruptible: false` so the refusal is heard in full. `CaptainRelaySession` sets that field on the money-refusal text frames only.

The spike's fallback (pinned Agent Connect, voice only, `memory_mode=never`) is a W2 choice if NAMER office hours require the SDK. It is not a W7 migration. The spike says not to change transport after the 17 January 2027 feature freeze.

## W7 composition and W8 freeze

W7 adds `voice_ai/orchestrator` and calls, in this order, on every final caller turn:

1. `hash_caller_id` from `voice_ai.resilience.caller_hash`, then `AntiFraudGuard.inspect`. An open circuit or a block returns a fixed line and does not call the model.
2. `refuse_money` from `voice_ai.persona.guard`. A refusal is logged with `attach_ai_transparency` and `ai_generated=False`, then spoken with `interruptible: false`.
3. Language. `language_intent` / `prompt_language` in `voice_ai.app.language`, then `LiveNarration.switch_language` and `CaptainRelaySession.switch_language`. A real change emits one `language` frame.
4. If narration is playing and the turn is a question, `LiveNarration.pause` and `detour`. The answer comes from `captain_registry` (`voice_ai.tools`), which reads local snapshots only.
5. Otherwise `FallbackLLMProvider.stream` (`voice_ai.resilience.fallback`) with `voice_ai.persona.prompts.system_prompt`, then `guard_spoken_reply`. A tool answer is guarded with the tool's facts. A model answer is guarded with an empty fact set, so a figure the model invents is dropped.
6. `LiveNarration.resume`, and the map bus emits `chapter_resumed`.
7. An SMS is `MockSmsSender`, and callback notes are off, until production credentials are configured outside the repo. The URL has to be in `ALLOWLISTED_URLS`.

W7 does not add a payment verb, a DTMF collector, or an HTTP client aimed at the three submitted hosts. After 17 January 2027 the spike allows defect fixes only. W8 records the three-minute call in [DEMO-SCRIPT.md](DEMO-SCRIPT.md) and submits on Devpost before Monday 25 January 2027, 8:00 PM ET.

## How to run the plane that is on this branch

```bash
pip install -e ".[dev]"
pytest -q
ruff check .
python -m voice_ai.harness          # text Captain, fake LLM, local fixtures
python -m voice_ai.worker           # one snapshot cycle; film is local, weather is Open-Meteo
uvicorn voice_ai.orchestrator.app:create_captain_app --factory --host 0.0.0.0 --port ${PORT:-8000} --no-access-log
```

`SNAPSHOT_DIR` selects the JSON directory. When it is unset, the harness uses `voice_ai/harness/fixtures/`. Gemini is used only when the harness is started with `--provider gemini` or `HARNESS_PROVIDER=gemini` and `GEMINI_API_KEY` is set in the environment. The key is not committed. `.env.example` lists names only.
