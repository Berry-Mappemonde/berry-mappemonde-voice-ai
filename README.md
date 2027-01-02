# Berry-Mappemonde Voice AI

**"Captain speaking"** — a phone-callable voice agent for the Berry-Mappemonde sailing expedition, built for the
Twilio Voice AI Hackathon (submission deadline: January 25, 2027).

Call the Captain and he narrates the expedition film live, chapter by chapter. You can interrupt him at any time
to ask about the boat, the weather at sea, or the next stop; he answers from fresh data snapshots, then offers to
resume. A call can end with an SMS link to a stop page or a handoff to a crew member.
**The Captain never moves money by phone**: no payment, pledge or card detail is ever taken by voice.

> Status: Track 1 Captain is in this repository (Conversation Relay, orchestrator, local snapshots).
> Development lands on `dev/voice-ai`; `main` receives reviewed merges. This tree does not attach a phone
> number and does not deploy a service.

## Architecture

```mermaid
flowchart LR
  judge[US/CA caller] --> tw[Twilio Voice<br/>Conversation Relay · STT · TTS]
  web[Browser<br/>Voice JS SDK + film player] --> tw
  tw <-->|WebSocket| orch[FastAPI orchestrator<br/>persona · narration state]
  orch --> llm[LLM<br/>tool calling · cascade]
  orch --> mem[Conversation Memory]
  orch --> sms[SMS + human handoff]
  llm --> snap[(Snapshot store<br/>film · sea state · wind JSON)]
  film[Embedded film chapters] --> worker
  meteo[Open-Meteo<br/>marine and forecast] --> worker
  worker[Snapshot worker<br/>every GFS cycle] --> snap
```

- **Submitted sites (never on a call):** Copernicus, GRIB writing, and film writing stay on NAVIGUIDE (`https://naviguide.fr`). The worker does not call that host, nor `escales.naviguide.fr`.
- **Snapshot plane:** once per GFS cycle the worker copies the embedded film into `film_chapters.{en,fr}.json` and writes `sea_state.json` and `grib_summary.json` from two public Open-Meteo GETs only (`https://marine-api.open-meteo.com/v1/marine` and `https://api.open-meteo.com/v1/forecast`). Each file carries its source and timestamp.
- **Voice plane:** during a call the Captain reads those local files. Chapters are streamed as interruptible text; on interrupt he answers, then resumes.

## Repository layout

| Path | Content |
|---|---|
| `docs/` | Runbook, Devpost draft, and the other notes in this tree |
| `scripts/` | `start.sh`, the image command |
| `.github/` | GitHub Actions. The only subdirectory is `workflows/` |
| `.github/workflows/` | gitleaks secret scanning, pytest, and ruff |
| `vendor/` | Third-party tree. The only subdirectory is `naviguide/` |
| `vendor/naviguide/` | NAVIGUIDE modules copied read-only, plus a new package `__init__.py` (see Provenance). Installed as the `voice_ai.naviguide` package |
| `voice_ai/` | Installable packages from `pyproject.toml`. `voice_ai.naviguide` is mapped to `vendor/naviguide/` and has no directory under `voice_ai/`. Package directories: `voice_ai/actions/`, `voice_ai/app/`, `voice_ai/audio_sim/`, `voice_ai/chaos/`, `voice_ai/compliance/`, `voice_ai/cost_guard/`, `voice_ai/demo_ui/`, `voice_ai/dtmf_menu/`, `voice_ai/eval/`, `voice_ai/harness/`, `voice_ai/integrator/`, `voice_ai/llm/`, `voice_ai/load/`, `voice_ai/narration/`, `voice_ai/narrative/`, `voice_ai/naviguide_ext/`, `voice_ai/observability/`, `voice_ai/offline_pack/`, `voice_ai/orchestrator/`, `voice_ai/outreach/`, `voice_ai/persona/`, `voice_ai/release_check/`, `voice_ai/resilience/`, `voice_ai/security/`, `voice_ai/speech_qa/`, `voice_ai/submission/`, `voice_ai/tools/`, `voice_ai/twilio_config/`, `voice_ai/upstream/`, `voice_ai/voice/`, `voice_ai/webrtc/`, `voice_ai/worker/`. Directories that are not separate packages: `voice_ai/demo_ui/packaged/`, `voice_ai/harness/fixtures/`, `voice_ai/submission/pack/`, `voice_ai/tools/data/` |
| `tests/` | Pytest suite. Directories: `tests/actions/`, `tests/app/`, `tests/audio_sim/`, `tests/chaos/`, `tests/compliance/`, `tests/cost_guard/`, `tests/demo_ui/`, `tests/dtmf_menu/`, `tests/e2e/`, `tests/eval/`, `tests/fixtures/`, `tests/harness/`, `tests/integrator/`, `tests/llm/`, `tests/narration/`, `tests/narrative/`, `tests/naviguide/`, `tests/naviguide_ext/`, `tests/observability/`, `tests/offline_pack/`, `tests/orchestrator/`, `tests/outreach/`, `tests/persona/`, `tests/release_check/`, `tests/resilience/`, `tests/security/`, `tests/speech_qa/`, `tests/submission/`, `tests/tools/`, `tests/twilio_config/`, `tests/upstream/`, `tests/voice/`, `tests/worker/` |
| `tests/fixtures/` | The only subdirectory is `naviguide/` |
| `tests/fixtures/naviguide/` | Frozen film payloads used as the snapshot contract |
| `tests/narration/fixtures/` | Film-chapter fixtures for narration tests |
| `tests/narrative/fixtures/` | Stock film fixtures for narrative tests |
| `tests/persona/fixtures/` | Film-chapter fixture for persona tests |
| `tests/tools/fixtures/` | Subdirectories `tests/tools/fixtures/broken/`, `tests/tools/fixtures/fresh/`, and `tests/tools/fixtures/stale/` |
| `tests/upstream/fixtures/` | Recorded Open-Meteo responses |
| `tests/worker/fixtures/` | Recorded forecast and marine responses |
| `pyproject.toml` | Package metadata, pytest, and ruff configuration |
| `Makefile` | `make test` and `make lint` |
| `.env.example` | Names of the environment variables (no values) |

## Provenance of copied code

Copied **read-only** from [`Berry-Mappemonde/NAVIGUIDE`](https://github.com/Berry-Mappemonde/NAVIGUIDE)
at commit `a4100faab6cfa19a60ad766c67b08b965c2fe103` (MIT License, Copyright (c) 2026 Berry-Mappemonde; the MIT
notice is kept in `vendor/naviguide/LICENSE-NAVIGUIDE-MIT`). NAVIGUIDE itself was not modified.

| File here | Source in NAVIGUIDE | Change |
|---|---|---|
| `vendor/naviguide/longitude.py` | `naviguide-simulator/server/longitude.py` | none |
| `vendor/naviguide/ai_transparency.py` | `naviguide-simulator/server/ai_transparency.py` | none |
| `vendor/naviguide/spoken_guard.py` | `naviguide-simulator/server/story_cascade.py` | only the number guard and spoken-text helpers extracted (`_numbers`, `spelled_numbers_to_digits`, `filter_numbers`, `expand_spoken_units`, `split_short_sentences`, `_split_sentences`); LLM provider code not copied |
| `vendor/naviguide/__init__.py` | — | new in this repository (relative re-exports only). The three copied modules above are unchanged |
| `tests/naviguide/test_longitude.py` | `naviguide-simulator/server/tests/test_longitude.py` | imports rewritten to `voice_ai.naviguide`; MIT provenance header added |
| `tests/naviguide/test_ai_transparency.py` | `naviguide-simulator/server/tests/test_ai_transparency.py` | dropped one test that reads NAVIGUIDE-only modules; imports rewritten to `voice_ai.naviguide`; MIT provenance header added |
| `tests/fixtures/naviguide/film_150_raw_2026-10-29.json` | `naviguide-simulator/server/tests/fixtures/` | none |
| `tests/fixtures/naviguide/film_integral_written_2026-10-29.json` | `naviguide-simulator/server/tests/fixtures/` | none |

### Conversation Relay reference

`voice_ai/app/` implements the Twilio Conversation Relay voice plane (`POST /twiml`, WebSocket `/ws`,
and a Gemini client that is used only in development). On live calls, whatever
the fixed rules and local tools do not answer goes to Microsoft Azure first, and to Nebius only when
Azure does not answer. The shape follows the public starter
[`rishabkumar7/twilio-cr-gemini-python`](https://github.com/rishabkumar7/twilio-cr-gemini-python)
at commit `30ae39be59f00ded0cd6c05ccbd9a4640b180e64` (reviewed 2026-12-02).

License check: the GitHub repository metadata reports `license: null`. The tree has no `LICENSE`
file, and the README does not grant a licence. No source file from that repository was copied,
including `main.py` and `tools.py`. `voice_ai/app/` is original code under this repository's
Apache-2.0 licence, written against Twilio's public Conversation Relay TwiML and WebSocket
documents and the public Gemini `streamGenerateContent` HTTP API (`GEMINI_API_KEY` is read from
the environment; the call uses `httpx`). The starter's store-hours tool and `google-genai` SDK
client are not included.

The snapshot worker does not read NAVIGUIDE HTTP endpoints. Film chapters come from the embedded copy in `voice_ai/worker/film_data.py`. Sea state and wind are the two Open-Meteo GETs named above. `assert_public_upstream` refuses every other method, host, path, port, and userinfo, including the expedition's own HTTP services (`docs/DEPLOYMENT.md`).

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
make test
make lint
cp .env.example .env   # fill in values locally; .env is git-ignored
```

## Security

- No secret is ever committed: `.env` is ignored, `.env.example` holds names only, and gitleaks runs on every push and PR.
- Twilio request signatures will be validated on every webhook; rate limits and Usage Triggers cap spending.
- Report a vulnerability privately to the maintainers (GitHub Security Advisories).

## License

[Apache License 2.0](LICENSE). Vendored NAVIGUIDE files remain under their original MIT notice.
