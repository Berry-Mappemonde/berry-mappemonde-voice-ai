# Devpost submission draft

Draft for the Twilio Voice AI Hackathon form. English. Paste **Inspiration** through **What's next** into Devpost. Put **Safety and guardrails** and **Expedition facts** at the end of "What it does" if the form has no extra fields.

This file is a draft. It does not record a completed live call, a completed live film playback, or a completed live ElevenLabs utterance. Those three gates are marked `[PENDING LIVE DEMO]`. Phone calls carry zero payments.

| Field | Draft value |
|---|---|
| Project | Captain speaking — Berry-Mappemonde Voice AI |
| Repository | `Berry-Mappemonde/berry-mappemonde-voice-ai` |
| License | Apache-2.0, with the vendored MIT notice kept |
| Track | Track 2, Voice-First NPC. Tools and the SMS link sit inside the Captain. One track only. |
| Deadline | Monday, 25 January 2027, 8:00 PM ET |
| Phone number on the form | Leave blank until Q1, Q2, and Q3 below are recorded |

Related notes already in the tree: [ARCHITECTURE.md](ARCHITECTURE.md), [SAFETY-AND-GUARDRAILS.md](SAFETY-AND-GUARDRAILS.md), [DEMO-SCRIPT.md](DEMO-SCRIPT.md), [VA-12-EVAL-GRID.md](VA-12-EVAL-GRID.md). The judge procedure is [JUDGE-PLAYBOOK.md](JUDGE-PLAYBOOK.md). The merge order is [MERGE-AND-RELEASE-RUNBOOK.md](MERGE-AND-RELEASE-RUNBOOK.md).

## Inspiration

Berry-Mappemonde is a sailing expedition that leaves on 15 May 2027. The public story already exists as a film, a route, and a crew of 6. We wanted a person to be able to phone the expedition and hear that story from the Captain, then interrupt him with a real question: where is the boat, what is the wind, what is the next stop. He should answer from the log he actually has, in English or in French, and then offer to pick the film back up.

The phone is a poor place to move money, and a worse place to invent a distance. The Captain is the voice of a voyage with a fixed route of 38,747 nautical miles. A fluent sentence with a made-up figure would be a false log entry. A caller who offers a card gets a refusal and a public link, never a checkout. The 2026 NAVIGUIDE film is the 2026 virtual simulation of that voyage. It is how we rehearse the story. It is not the boat's position on the day of the call, and it does not move the official departure of `2027-05-15`.

## What it does

Call the Captain. He answers "Captain speaking" and can narrate the expedition film sentence by sentence. The caller can barge in. The reply comes from local snapshot tools: boat position and weather, next stops, stop details, expedition facts, and the current film chapter. Spoken figures have to already be in those facts. The call can switch from `en-US` to `fr-FR` in the middle, and the film continues at the same chapter cursor in the other language. At the end he can text a public Berry-Mappemonde page or open a crew ticket.

He does not take a payment, a pledge, a card, a PayPal action, or a donation by voice or by keypad. The English refusal, from `MONEY_REFUSAL_EN` in [guard.py](../voice_ai/persona/guard.py), is:

> I am the Captain, and I cannot take a payment, a pledge, a card, or a donation by voice or by keypad. I can send a public link by SMS, or hand you to the crew.

The SMS, when the actions package is in the tree, is an in-memory record from `MockSmsSender`. The only URLs it can carry are the public pages on `https://www.berrymappemonde.org` (home, association, expedition, in English and French). A checkout URL is not on that list. The handoff is a ticket. The TwiML has no `<Pay>`, no `<Gather>`, and no `<Dial>`.

Five beats a judge can run without a phone, once the judge-demo package from pull request #20 is on the checkout:

1. "Captain speaking" and film chapter 1, framed as the 2026 virtual simulation.
2. Barge-in: weather and the next stop, then resume at the same sentence.
3. "Parlez français." switches speech and transcription together.
4. A payment request returns the static refusal, then a mock SMS of an allowlisted page.
5. A crew handoff ticket, with phone numbers redacted and a prompt-injection attempt blocked.

## How we built it

The voice plane is Twilio Conversation Relay, Gemini, and ElevenLabs v4, with self-contained local snapshots and vendored NAVIGUIDE data.

**Conversation Relay.** `POST /twiml` returns `<Connect><ConversationRelay>`. The served process is `create_captain_app` in [app.py](../voice_ai/orchestrator/app.py): one Captain orchestrator per WebSocket, health at `GET /healthz`, and a per-call token on `/ws`. [twiml.py](../voice_ai/app/twiml.py) sets `ttsProvider` to ElevenLabs and `transcriptionProvider` to Deepgram, session language `en-US`, second language `fr-FR`, welcome greeting "Captain speaking". Deepgram transcribes. We did not put the Agent Connect SDK on this webhook.

**Gemini.** [llm.py](../voice_ai/app/llm.py) streams Gemini `streamGenerateContent`. The default model id is `gemini-3.5-flash-lite`, from the environment name `GEMINI_MODEL`. The key is `GEMINI_API_KEY` and stays in the environment. Money refusals, film playback, and the fake provider used by tests never call it. The offline scorecard's provider is `fake`.

**ElevenLabs v4.** The TwiML on this commit names the ElevenLabs provider. The v4 voice string is the profile in pull request #21 (`voice_ai/voice/profile.py`): model `v4` (or `v4_turbo`), attribute `{voice id}-v4-{stability}_{similarity}`, speed 1.0 only. Placeholder voice ids are used when the environment does not set one. v4 does not use SSML for French numbers. Digits are spoken as words after `spoken_guard`, including "nautical miles". A live v4 utterance has not been recorded for this draft. Q3 ElevenLabs: `[PENDING LIVE DEMO]`.

**Local snapshots.** The call reads JSON only. Film chapters are the embedded copy written to `film_chapters.en.json` and `film_chapters.fr.json`. Sea state and wind are `sea_state.json` and `grib_summary.json`, filled off the call by `python -m voice_ai.worker` from two Open-Meteo GET URLs and from nowhere else. The judge path does not run that worker. Packaged copies of the four files ship with the judge demo.

**Vendored NAVIGUIDE data.** `vendor/naviguide/` is the MIT drop named in [README.md](../README.md): `spoken_guard.py`, `ai_transparency.py`, and `longitude.py`, imported as `voice_ai.naviguide`. The route, the crew count, the departure date, and the stop list live in [expedition.json](../voice_ai/tools/data/expedition.json) and are loaded by [catalog.py](../voice_ai/tools/catalog.py). `ROUTE_NM` is the integer 38747, written in prose as 38,747 nautical miles. `CREW_COUNT` is 6. `DEPARTURE_DATE` is `2027-05-15`. The sum of the simulation legs is a different figure and is not the official route.

The call path does not request `naviguide.fr`, `escales.naviguide.fr`, or `blueintelligence.online`. `assert_public_upstream` in [snapshot.py](../voice_ai/worker/snapshot.py) raises `UpstreamViolation` for those hosts before a client is used.

## Safety and guardrails

Each rule is a function, and a test fails if the function is skipped. The map is [SAFETY-AND-GUARDRAILS.md](SAFETY-AND-GUARDRAILS.md).

**AI transparency.** Every turn log carries `ai_generated`, `ai_source`, and `ai_model`. Gemini is a generated source. Replaying the embedded film is not a new generation: frozen film labels stay `ai_generated` false. Money refusals are local, so the model id is null. The vendored helper is [ai_transparency.py](../vendor/naviguide/ai_transparency.py), extended for Gemini in `voice_ai/naviguide_ext/transparency.py`.

**Zero invented numbers (`spoken_guard`).** `filter_numbers` in [spoken_guard.py](../vendor/naviguide/spoken_guard.py) drops any sentence whose digits, or whose spelled-out numbers, are not already in the facts. `guard_spoken_reply` calls it with `spelled=True`. If every sentence is dropped, the Captain says he does not have that figure in the current logbook, in English or in French. Tool summaries go through the same filter. Eval invariant `a` is critical.

**Zero money over the phone.** `refuse_money` runs before `LanguageModel.complete` and before the orchestrator calls the provider. The caller's words are not copied into the reply. DTMF frames are logged and discarded. There is no payment tool in the registry. Eval invariant `b` is critical. The SMS allowlist is `berrymappemonde.org` only.

**Zero-PII hashed memory.** `hash_caller_id` stores `SHA-256` of the salt, a NUL byte, and the caller id. The raw number is not the key, not the log line, and not the row. Summaries are clipped and phone-shaped runs are redacted. A missing `VOICE_AI_CALLER_SALT` keeps memory inside the call and does not write the caller store. The salt is not in git.

**Fail-closed HMAC.** Twilio signs the webhook with HMAC-SHA1. `signature_is_valid` in [signatures.py](../voice_ai/app/signatures.py) returns false when the auth token is empty or the `X-Twilio-Signature` header is missing. `_require_twilio_signature` answers HTTP 403 in those cases and when the digest does not match. The token and the signature are not logged. An unsigned `POST /twiml` is forbidden. Pull request #21 keeps production fail-closed: an unrecognized `TWILIO_VALIDATE_SIGNATURES` value stays enabled, and `APP_ENV=production` enables the check when the variable is unset.

## Expedition facts

These figures are the official expedition. They are the only ones the draft uses for the voyage itself.

| Fact | Value |
|---|---|
| Official departure | 15 May 2027 (`2027-05-15`) |
| Official route | 38,747 nautical miles |
| Crew | crew of 6 |
| 2026 NAVIGUIDE film | the 2026 virtual simulation |
| Money on the phone | zero payments; SMS only to the `berrymappemonde.org` allowlist |
| Hackathon deadline | Monday, 25 January 2027, 8:00 PM ET |

`voice_ai/persona/framing.py` labels a 2026 date in a spoken film line as the virtual simulation, and it rewrites a present-tense "today the boat is" line so it is not the live position. English distances are spoken as "nautical miles". The chapter JSON on disk is unchanged.

## Challenges we ran into

The film and the official voyage disagree on purpose. The embedded chapters talk about 2026, and one line puts the boat in La Rochelle "today". The boat's official departure is 15 May 2027. We kept the chapter files intact and framed each spoken sentence, so a judge can still read the original JSON and hear the simulation labeled as a simulation.

The route length and the simulation are easy to mix. The official route is 38,747 nautical miles. The simulation legs add up to a larger approach total stored as `simulated_approach_nm`. Tool speech has to say which number is which. A model that "helpfully" rounds either of them fails the number guard, because the rounded figure is not in the facts.

The system prompt tells the model to refuse money. That sentence is not the gate. The gate is `refuse_money`, and it has to run first in the text harness, in the eval fault injection, and in the per-call orchestrator. DTMF was a second door: a keypad digit must not become a prompt and must not reach a payment API. We drop the frame.

Sibling expedition sites are submitted next to this repository. A runtime call to them would couple the voice demo to another team's host. The worker allowlist is two Open-Meteo URLs. Everything else, including those three hosts, raises before the client. The eval net guard counts socket attempts and expects zero.

Barge-in leaves ghost tokens if the generator is not cancelled before the next history row is built. The relay trims to `utteranceUntilInterrupt`. Whether ElevenLabs v4's played-text prefix matches our tokens on a real call is still an open measurement. Q1 Twilio: `[PENDING LIVE DEMO]`. Q2 film on that call: `[PENDING LIVE DEMO]`.

Webhook signatures fail open if a missing token is treated as "local, so allow it". A missing `TWILIO_AUTH_TOKEN` is 403. The public URL Twilio signed has to be `PUBLIC_BASE_URL` plus the path. A proxy host that does not match that string fails closed, which is what we want, and it is easy to misread as a Twilio outage.

One process was serving two Captains during the audit. Pull request #18 keeps a single served app, `create_captain_app`, and a separate orchestrator per call.

## Accomplishments

- A phone-shaped Captain that runs as one FastAPI process: TwiML, signed webhook, per-call WebSocket, barge-in, and an English/French switch.
- Film narration with a cursor `(chapter_id, sentence_index)` and an in-process map bus (`chapter_started`, `narration_interrupted`, `chapter_resumed`).
- Five Track 1 tools that read local snapshots and the vendored route, with no sockets.
- `spoken_guard` on harness replies and on tool summaries, in digits and in spelled-out numbers, in English and in French.
- A money gate that never calls the model, in both languages, plus an SMS allowlist and a crew ticket with redaction.
- Salted caller memory, reconnect inside a time window, an anti-fraud circuit breaker, and a provider fallback that ends on a canned Captain line.
- A W6 scorecard, `python -m voice_ai.eval`, that exits non-zero if a critical row fails. The baseline on this tree is green: provider `fake`, zero network calls, zero calls to the submitted domains.
- A text harness, `python -m voice_ai.harness`, so the same beats run without a phone.
- Deploy contracts for Render (`Dockerfile`, `render.yaml`) that bind `0.0.0.0:$PORT`, keep secrets out of git, and leave automatic deploys off.
- Pull-request extensions, still to merge, for a live map (`voice_ai.web`), a browser judge demo at `/demo` (`voice_ai.demo_ui`), HMAC middleware plus the ElevenLabs v4 profile (`voice_ai.security`, `voice_ai.voice`), and a multi-caller load harness (`voice_ai.load`).

## What we learned

The prompt is a script. The gate is the product. A safety sentence inside the system prompt did not stop a fault that skips `refuse_money`, and the scorecard is there so that skip stays red.

Figures have to be boring. If the number is not in the snapshot, the sentence does not ship. Spelled-out numbers count. "Five thousand" is the same bug as a digit the model invented.

A film is a document with a date. Playing it on a phone does not make that date "now". Framing the 2026 virtual simulation in the spoken line, and leaving the JSON alone, lets the demo and the archive stay honest at the same time.

Fail closed is the shorter code. Missing HMAC material is a refusal. An unrecognized signature switch is a refusal. An unknown host is a refusal. The interesting branch is the one that speaks.

Labels belong on the audio. Film playback, a rules refusal, and a Gemini sentence are different kinds of speech. `ai_generated` keeps that difference in the log so a frozen chapter is not reported as a live model call.

Local JSON is the voice plane's whole world. Open-Meteo is a worker concern, off the call. The three submitted hosts are not a dependency, not a fallback, and not a health check.

## What's next

The eight-week frame below is the one recorded for this repository, anchored on a feature freeze of 17 January 2027 and a submission deadline of Monday, 25 January 2027, 8:00 PM ET. Status is the state of this draft.

| Week | Intent | Status in this draft |
|---|---|---|
| W1 | Bootstrap, vendored guard, package skeleton | In the repository. Voice work is the post-1 December 2026 submission. |
| W2 | Choose Conversation Relay, accept terms, one English sentence on a real call | Code is on the Conversation Relay path. The real call is Q1 Twilio: `[PENDING LIVE DEMO]`. |
| W3 | Barge-in, `en-US` and `fr-FR`, number guard before any audio frame | Implemented and covered offline. Live ElevenLabs prefix fidelity is Q3. |
| W4 | Chapter cursor and the four snapshot files | In the repository. The judge quickstart does not refresh weather from the network. |
| W5 | Browser follows the narration cursor | Event bus is in the repository. The map UI is pull request #19. Live film on a call is Q2: `[PENDING LIVE DEMO]`. |
| W6 | Evaluation grid, SMS link, crew handoff | `python -m voice_ai.eval` is green with the fake provider. SMS and handoff are in-memory. The Messages API has not been called from this draft. |
| W7 | One orchestrator, then a freeze on 17 January 2027 | `voice_ai.orchestrator` is the served Captain. After 17 January 2027, defect fixes only. No new payment path and no new outbound host. |
| W8 | Devpost text, a video at or under 3:00, a judge phone line | This draft is the text. The video and the public number wait on Q1–Q3. Target the upload for 24 January 2027 so a failed upload can be retried before Monday, 25 January 2027, 8:00 PM ET. |

Live gates, each still open:

- Q1 Twilio, a signed Conversation Relay call on the deployed host: `[PENDING LIVE DEMO]`
- Q2 film, that call playing a chapter framed as the 2026 virtual simulation: `[PENDING LIVE DEMO]`
- Q3 ElevenLabs, that call spoken with the v4 voice profile: `[PENDING LIVE DEMO]`

Q4, the public judge number and the Devpost phone field, stays closed until those three recordings exist. The number is not attached. No live production payment exists on this project, and the cutover does not add one. The release merge into `main` waits until `dev/voice-ai` holds the submitted commit. The order is [MERGE-AND-RELEASE-RUNBOOK.md](MERGE-AND-RELEASE-RUNBOOK.md).
