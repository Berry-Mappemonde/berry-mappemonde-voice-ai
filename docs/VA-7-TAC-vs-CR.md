# VA-7 — Agent Connect vs Conversation Relay

> **Status:** Archived Architecture Decision Record (ADR)
> **Decision Date:** December 2, 2026 (archived December 5, 2026)
> **Outcome:** Raw Twilio `<ConversationRelay>` retained and implemented on `dev/voice-ai`.
> **Verification Note:** Live PSTN/WebRTC hypotheses below (time-to-first-audio, FR/EN `utteranceUntilInterrupt` barge-in precision, and WebSocket reconnection behavior) remain marked as unverified pending live Twilio credit activation.
> **Submission track:** The locked track for this repository is **Track 1 (The Voice AI Agent)**.

Spike notes for Clément's **8 December 2026** decision (Q2): which voice stack Berry-Mappemonde's Captain should build on for the Twilio Voice AI Hackathon.

This note compares two ways of talking to the **same** Twilio voice product:

| Option | What it is |
|---|---|
| **Raw Conversation Relay** | Our FastAPI app returns `<Connect><ConversationRelay>` and speaks the WebSocket protocol itself on `/ws`. |
| **Twilio Agent Connect (TAC)** | The Python SDK (`TAC` + `VoiceChannel` + `SMSChannel` + `TACFastAPIServer`) sits in front of that same Conversation Relay WebSocket, and optionally in front of Conversation Orchestrator and Conversation Memory. |

TAC is middleware, not a second media path. Its voice channel is Conversation Relay. The decision is whether the Captain owns those WebSocket frames, or whether the SDK owns them.

`LOOP-STATE.md` is not in this repository at `dev/voice-ai` `e631eb3`. In this note, Q2 means that 8 December stack choice.

Anything this spike could not confirm from public docs or from the SDK sources cited below is marked **Unverified**.

SDK readings below are from `twilio/twilio-agent-connect-python` commit `b0a0e6066e45e1cb0d908609e8fa5553fb14cd0c`, where `pyproject.toml` says package version **2.6.0**. That is the revision GitHub served for those paths on 2 December 2026. It is not a claim that `main` cannot move.

## Recommendation

**Build the Captain on raw Conversation Relay: `<Connect><ConversationRelay>` plus a FastAPI WebSocket.** Keep Conversation Orchestrator and Conversation Memory off the voice hot path. Send the end-of-call SMS with the Twilio REST API from the same process. Store the film cursor, the preferred language, and the call session in an external store.

Rationale, in the order that matters for this product:

1. **The Captain's hard problem is a narration state machine, and that machine needs the frames TAC flattens.** A chapter is a sequence of guarded sentences. On barge-in the app must cancel generation, cut history to the words actually played, and resume the film at that point. Raw Conversation Relay exposes `text` (`last`, `lang`, `interruptible`), `interrupt` (`utteranceUntilInterrupt`), and `language`. In SDK 2.6.0, `send_response` of a stream emits only `{type, token, last}` and then an empty `last: true` marker. It does not copy `lang`, `interruptible`, or `preemptible` onto the frame. A code search of that tree found no sender of a WebSocket `language` message. The TwiML builder can *declare* `<Language>` children, which is necessary but not the mid-call switch.
2. **The number guard cannot safely ride raw LLM tokens.** `filter_numbers` drops whole sentences. A digit split across tokens can be spoken before the sentence is judged. The voice loop should yield `split_short_sentences` output after `filter_numbers` and `expand_spoken_units`. Both stacks can yield sentences. Only the raw socket can also mark the no-money sentence `interruptible: false` and tag one French sentence with `lang` without a side channel.
3. **Twilio Memory is the wrong store for the live chapter cursor.** Conversation Memory extracts observations after a conversation and resolves a profile across channels. Voice `memory_mode` defaults to `"never"` because a Recall on every utterance is a latency choice. The cursor has to move on every played sentence, during the call. That is app state.
4. **SMS continuity does not require TAC.** The README's handoff is one SMS with a stop-page link, or a human handoff. The Messages API and `<Connect action>` cover that. TAC's SMS channel is valuable once many messaging channels share one Orchestrator conversation. That is not the hackathon demo.
5. **The hackathon accepts this choice.** The Devpost page says to build with Conversation Relay or Agent Connect (recommended), or Media Streams or Elastic SIP Trunking. Judging scores real-time speech, interruptions, and latency. A raw Conversation Relay Captain still uses Conversation Relay. The word "recommended" next to Agent Connect is a scoring risk to ask about on 8 December, not a reason to give up frame control before that answer. The fallback below is how to add TAC later if the answer requires it.

What this choice deliberately gives up: one callback for voice and SMS, automatic profile Recall, and the ability to say the submission uses the Agent Connect SDK. Those come back without rewriting the narration machine if the fallback is taken.

## What each option actually owns

```text
Caller
  -> Twilio (STT, turn-taking, TTS, barge-in detection)
       -> WebSocket JSON
            -> either our FastAPI /ws
               or TACFastAPIServer /ws -> on_message_ready -> send_response
            -> text frames back to Twilio
```

Twilio never sends the Captain the call audio on this path. Noise handling is STT configuration (`speechModel`, `interruptSensitivity`, `ignoreBackchannel`, Deepgram Flux), not a local audio filter.

`TACFastAPIServer` (install extra `twilio-agent-connect[server]`) registers, by default:

| Route | Role |
|---|---|
| `POST /twiml` | Inbound call webhook, returns Conversation Relay TwiML |
| WebSocket path from `TACConfig` (documented as `/ws`) | Conversation Relay session |
| `POST` action URL | Conversation Relay `<Connect action>` callback |
| `POST /webhook` | Conversation Orchestrator messaging webhook, if a messaging channel is configured |
| optional CI webhook | Conversation Intelligence |

The server validates Twilio signatures on the HTTP webhooks and on the WebSocket handshake. `start()` runs uvicorn on `TACServerConfig.host` / `port`. The defaults are `0.0.0.0` and **8000**, from `TWILIO_SERVER_HOST` and `TWILIO_SERVER_PORT` only. It does not read Render's `PORT`.

A raw app is the same two routes we care about (`POST` TwiML, `GET`-upgrade `/ws`) plus our own signature check, bound to `0.0.0.0:$PORT`.

## Comparison

### Token streaming and time to first audio

Conversation Relay's text frame is:

```json
{ "type": "text", "token": "Hello", "last": false, "lang": "en-US", "interruptible": true, "preemptible": false }
```

Official behavior:

- Stream tokens as they are ready. `last: false` on intermediate frames, `last: true` on the final token of the talk cycle. A one-shot reply is a single frame with `last: true`.
- Do not trim LLM tokens. Spaces are part of the token.
- `lang` on the **first** token of a reply selects TTS for that reply only. Later `lang` values on the same reply are ignored. The session language does not change. The language must already be configured, or Twilio returns **64106** and does not speak the tokens.
- `interruptible` and `preemptible` on a frame override the TwiML defaults for that message.
- Voice Insights calls **application latency** the time from the last STT block Twilio sent to the **first text token** Twilio receives (this includes the WebSocket round trip, measured from Twilio's side). **TTS latency** is from that text arriving until playback starts, including the TTS provider round trip. These are not last-mile caller latency, and the docs say they are not a performance guarantee. STT timing metadata is described as typically within 100 ms for English and up to 250 ms off for other languages.

**Unverified:** that audio actually starts before the `last: true` frame. The streaming best-practice page and the Voice Insights "first token" metric are written so that early tokens reduce perceived latency. They do not say "playback begins on the first `last: false` frame." Confirm on a test call with ElevenLabs. A Twilio blog (24 September 2026) also says Conversation Relay median latency is under 0.5 s and under 0.725 s at the 95th percentile, with a footnote marker whose note was not captured here. Treat that as a blog claim, not a Berry measurement and not a contract.

TAC 2.6.0 `ConversationRelayProvider.send_response`:

- A string becomes one frame: `{type: "text", token: <string>, last: true}`.
- An async generator sends each yielded string as `{type: "text", token, last: false}`, then `{type: "text", token: "", last: true}`.
- A yielded dict is unwrapped only when it has an `"output"` key. Any other dict is `str(dict)` and that string becomes the spoken token.
- The JSON template is not extended with `lang`, `interruptible`, or `preemptible`.

So TAC can stream, and a generator of guarded sentences is a valid way to use it. It cannot express the per-reply fields the Captain needs through that API.

TAC also drops caller prompts whose `last` is `false` (`_handle_prompt_async`: "A partial prompt (last: false) isn't a turn."). Raw Conversation Relay can set `partialPrompts` and start work before the turn is final, which the interruption blog recommends with Deepgram Flux, with the explicit rule that the speculative work is discarded if the caller keeps talking. That matters for weather questions, not for reading a chapter the Captain already has in a snapshot.

**Captain latency budget.** Time-to-first-audio should be time-to-first *safe sentence*, not time-to-first LLM token. Chapter text is already in the snapshot, so the opening sentence does not wait on a model. A live answer (weather, next stop) waits on the snapshot read and on one guarded sentence. Do not put a Memory Recall, a NAVIGUIDE live call, or a full-chapter generation in front of that first frame.

### Barge-in, history trimming, and ghost resume

"Ghost resume" is not a Twilio term. Here it means two failures that show up together when a caller talks over a chapter:

1. **Playback ghost.** The in-flight generator keeps sending `text` frames after Twilio has stopped playback, so the old sentence continues or restarts.
2. **History ghost.** The model, and the film cursor, still contain the unspoken tail. The next line says "as I was saying" about words the caller never heard, or the chapter resumes at the wrong sentence.

What Twilio does, from the WebSocket reference and the 24 September 2026 interruption article:

- On caller barge-in, Conversation Relay stops TTS and sends `{type: "interrupt", utteranceUntilInterrupt, durationUntilInterruptMs}`. `utteranceUntilInterrupt` is the text played before the cut.
- Twilio does **not** rewrite the app's conversation history. The article's instruction is: find the latest assistant message that contains `utteranceUntilInterrupt`, and cut it there so the next turn matches what was heard.
- `interruptible` on TwiML is `none | dtmf | speech | any`. The article says the default is `any`. A single frame can set `interruptible: false` so a required line plays out (the no-money refusal is the Captain's case).
- `ignoreBackchannel` (default `false`) drops short acknowledgements such as "yeah" / "uh-huh" / "okay" while the agent is speaking. The noun reference says this works for English, Spanish, French, German, and others.
- `interruptSensitivity` is `high` (default), `medium`, or `low`.
- `echoPromptFiltering` (and ElevenLabs word timings) is the documented control for the agent interrupting itself when TTS leaks into the microphone. The best-practices page recommends ElevenLabs when that filter is on.
- The app can also stop itself by sending a message with `preemptible: true` already playing, then a new `text` or `play`. Voice Insights logs that as **Preempted**, distinct from **Interrupt**.

TAC 2.6.0, when `session_manager` is left at its default `ThreadSafeSessionManager`:

- Cancels the in-flight stream task on `interrupt`.
- Then sends `{type: "text", token: "", last: true}` as an acknowledgement.
- Then calls `on_interrupt(context, InterruptMessage)`. The docs tell the app to cancel any *other* in-progress work there. The SDK does not trim an application-level history list.
- On `CancelledError` inside `send_response`, the comment in `provider.py` says partial responses are **not** saved to Conversation Orchestrator, because an incomplete response should not be conversation history.
- Setting `session_manager=None` disables that cancellation. The config docstring says to do that only for debugging.

Raw Conversation Relay makes the same cancellation our job: keep the generator task, cancel it on `interrupt`, and do not let a cancelled generator fall through to another `last: true` that would speak leftover text. TAC already does the playback-ghost half. **Neither option does the history-ghost half, and neither maps the played prefix onto a film chapter.** That mapping is the Captain, and it wants the raw `utteranceUntilInterrupt` string next to the sentence index we sent.

**Unverified:** that `utteranceUntilInterrupt` is always a clean prefix of the concatenated tokens we sent, for ElevenLabs in `en-US` and `fr-FR`, including numbers expanded to "nautical miles" / "milles nautiques". The docs call it the text that played. They do not document tokenization mismatch. This is the first thing to test on a real call.

Also set `reportInputDuringAgentSpeech` deliberately. The noun reference says the default changed from `any` to `none` in May 2025. With `none`, caller speech during playback arrives as `interrupt`, not as a parallel `prompt`. That is the shape the chapter machine wants.

### Mid-call language (`en-US` ↔ `fr-FR`)

Official switch, sent by the app:

```json
{ "type": "language", "ttsLanguage": "fr-FR", "transcriptionLanguage": "fr-FR" }
```

Rules that change the design:

- A `language` message changes the **session**. Every later reply uses the new TTS language. To speak one reply in the other language and then return, tag tokens with `lang` instead of switching the session.
- The target language must already have full settings (TTS provider and voice, and/or STT provider and model), declared in TwiML `<Language>` or added in the same `config` / `language` message. Otherwise Twilio rejects the switch and stays on the current language. A `lang` on a token whose TTS settings are missing returns **64106** and those tokens are not spoken.
- `ttsLanguage` and `transcriptionLanguage` can differ. The Captain should switch both together when the caller changes language, so recognition and speech stay paired.
- Voice and provider can be updated mid-call with a `config` message. Successful updates are silent unless `events` includes `config-updated`, which produces an `info` / `configUpdated` message.
- `prompt.lang` is the detected language when `transcriptionLanguage="multi"`, and the configured tag otherwise. The interruption article says automatic detection on `multi` uses Deepgram for STT and ElevenLabs for TTS. **Unverified** whether that pairing is a hard requirement or the article's recommended pair. This repo's `.env.example` already names ElevenLabs TTS and Deepgram STT.
- ElevenLabs SSML is narrow: older models, `en-US` only, `<phoneme>` only; v3 and v4 do not support SSML and use audio tags instead. Do not plan French number pronunciation on SSML. `expand_spoken_units` plus words for digits is the path that matches `spoken_guard.py`.
- `ignoreBackchannel` includes French. That matters if a French caller says "oui" / "d'accord" over a chapter. **Unverified** which exact French backchannel phrases the detector covers.

TAC can declare both languages up front. `VoiceTwiMLOptionsConversationRelay.languages` is emitted as `<Language>` children (`code`, `voice`, `tts_provider`, `transcription_provider`, `speech_model`). That is the right TwiML either way, so a later `language` frame is not rejected.

TAC's documented send path does not emit `language`, `config`, or per-token `lang`. `src/tac/channels/voice/channel.py` defines `get_websocket` (code-search hit; the method body was not read in this spike). A raw frame might be reachable through that socket. **Unverified**, and it would race `send_response`. Do not base the bilingual Captain on that escape hatch.

**Unverified:** whether `on_message_ready` is given the `prompt.lang` value. The raw `prompt` message has `lang`. The callback's public signature in the channels guide is `(message, context, memory)`.

### Conversation Memory, "Memora", and cross-channel continuity

Public Twilio docs name this product **Conversation Memory** (`https://memory.twilio.com`, docs under `/docs/conversations/memory`). A search of Twilio docs and twilio.com on 2 December 2026 did not find a product page under the name **Memora**. **Unverified** whether Memora is an internal or older name for Conversation Memory. Until office hours say otherwise, treat "Memora" as Conversation Memory.

How the public product works:

- Conversation Orchestrator groups channel events into one conversation. Memory then resolves identity and, **after the conversation**, extracts observations and summaries onto a profile. Traits and identifiers are the durable facts (phone, name, preferences).
- Recall is `POST /v1/Stores/{storeId}/Profiles/{profileId}/Recall` (hybrid semantic + lexical). With a `conversationId` and no query, Twilio builds a query from the last ten messages. The concepts page says that **with TAC, Recall runs on each messaging turn, and for Programmable Voice the app chooses Recall frequency**.
- TAC voice `memory_mode`: `"always"` (every utterance), `"once"` (first utterance, then cache), `"never"` (**default**). Messaging channels are the ones the channels guide tells you to set to `"always"`.
- Writes are asynchronous. The SDK skill's operational notes (poll `statusUrl` after 202, do not assume a write is immediately readable) match the "extraction happens after the conversation" docs. This spike did not re-read every Memory API status code. **Unverified** as a line-by-line API claim beyond the overview and concepts pages.
- Identity resolution can tie a voice caller and an SMS sender together when they share an identifier such as the E.164 number. That is real cross-channel continuity for a *returning* caller ("last time you were hearing the Fort-de-France chapter", preferred language). It is not a live cursor.
- TAC's overview says Agent Connect is not PCI compliant and is not a HIPAA Eligible Service. Do not put payment data there. The Captain's rule is stricter than that compliance line: no payment, pledge, or card is taken by voice at all.

**Where the Captain's state should live:**

| State | Store | Why |
|---|---|---|
| Chapter id and sentence index | External store, keyed by `sessionId` (and copied to the browser player) | Changes many times per call. Render disk is ephemeral. TAC conversation maps are process-local. |
| Preferred language, "SMS me the stop page" | External store during the call. Optional Memory **trait** written at call end | A trait is a durable fact. An observation extracted later is too late to resume a chapter, and too indirect for a URL we already know. |
| LLM chat history for this call | Process memory, trimmed on `interrupt`, rebuilt from the external cursor if the socket reconnects | Twilio does not trim it. |
| NAVIGUIDE film, sea state, GRIB | Read-only snapshots, refreshed off the call | README: the voice plane never runs Copernicus, GRIB, or film writing. |

A post-call Memory write is compatible with raw Conversation Relay. It does not require `TACFastAPIServer`. Using TAC only to obtain Recall, with `memory_mode="always"`, puts a Memory round trip in front of every utterance, including chapter playback. Leave it off.

### Deployment, dependencies, observability, latency on Render

Shared facts:

- Conversation Relay needs an upgraded account. The hackathon rules say Conversation Relay is **not available on trial accounts**. Onboarding includes accepting the predictive and generative AI/ML addendum under Voice → Settings → Privacy & Security, and a TwiML App whose Voice URL returns the `<ConversationRelay>` document. The WebSocket URL must be `wss://`. The handshake carries `X-Twilio-Signature`.
- Render web services accept public WebSockets on the **same** port as HTTP (`PORT`, often 10000). Bind `0.0.0.0`. Use `wss://` on the public URL. Render does not set a maximum WebSocket duration. It does close the socket when the instance is replaced. Shutdown starts with `SIGTERM` and a 30-second window, extendable to 300 seconds. The load balancer assigns a new connection to a **random** instance.
- Free web services spin down after 15 minutes without inbound HTTP or WebSocket traffic. A judge who calls a cold service waits out a boot before anyone speaks. WebSocket traffic counts as activity once the socket exists. The judging window in the rules is 4–16 February 2027, which is after submission. Plan to keep the instance up through judging. This note does not pick a paid plan or a price.
- The filesystem is ephemeral. `SNAPSHOT_DIR=./snapshots` in `.env.example` does not survive a deploy or a spin-down. Use object storage, a database, or a Render disk. A disk forces a single instance and turns off zero-downtime deploys. A single instance is the right demo shape anyway, because both stacks keep the live socket map in process memory.
- `applicationReconnect="true"` (default `false`) keeps the call up across a dropped socket, buffers up to 500 inbound events or 10 seconds, reconnects (close codes 1001, 1006, 1011, 1012, 1013, or a missed ping for 45 seconds; up to 3 attempts; at most 5 reconnects per call), and replays the buffer after a `setup` message with `connectionType: "reconnect"`. **Unverified:** whether outbound text frames that were in flight are replayed. Assume they are not. The external chapter cursor is what makes a reconnect resume the film instead of restarting it.

Differences:

| | Raw Conversation Relay | TAC 2.6.0 |
|---|---|---|
| Python | This repo's CI is 3.12. FastAPI + uvicorn + `twilio` for TwiML. | `requires-python >=3.10,<4`. Runtime deps include `pydantic`, `httpx`, `twilio>=9.8.3,<10`, and **`segment-analytics-python`**. Server extra adds FastAPI, uvicorn, python-multipart. |
| Listen port | Read `PORT`. | Default 8000 via `TWILIO_SERVER_PORT`. On Render set that variable to the platform port or the proxy cannot connect. |
| Horizontal scale | Session dict is local. Same Render sticky-session gap. | Documented: active conversations are instance-local. A webhook that lands on another instance skips cleanup and can leak. Official mitigations are a shared store or hash routing on `conversation_id`. Render's WebSocket balancer is random, not hashed. One instance for the demo. |
| Analytics | Whatever we log. | `send_response` calls `track_event("Response Sent", account_sid, ...)` after a delivered voice reply. **Unverified** whether Segment can be disabled and exactly which fields leave the process. Ask before adopting TAC. Do not log caller audio; this path has no audio. Do not log secrets. |
| Voice Insights | Native Conversation Relay summary: first token, final token, interrupt, language changed, preempted, and the network / STT / application / TTS split. Optional `intelligenceService` and `events` / `debug`. | Same underlying Conversation Relay call, so the same Voice Insights view, plus TAC's own latency and memory-retrieval logs if we turn them on. |
| Extra Twilio products before the first call | Voice number, TwiML App, Conversation Relay terms, ElevenLabs enabled if that TTS provider is used (error **64101** otherwise; voice ids, not display names). | Those, plus `TWILIO_API_KEY` / `TWILIO_API_SECRET`, `TWILIO_VOICE_PUBLIC_DOMAIN`, and a Conversation configuration id if Orchestrator is on. Memory adds a store id. The server refuses to start voice without `voice_public_domain`. |
| Failure domain | Our `/ws` and the TTS/STT providers. | Those, plus SDK upgrade risk on the frame encoder, and Orchestrator/Memory if enabled. |

Provider failover (documented, either stack): configure a `<Language>` backup or accept Twilio's default backup. Configuration errors such as an illegal voice/language pair do **not** fail over. ElevenLabs HTTP 429 counts as a TTS failure; Google or Amazon 429 does not.

### Hackathon fit (W1–W8) and Captain constraints

Dates used here:

| Anchor | When |
|---|---|
| Hackathon opens | 1 December 2026, 09:00 PT |
| This repo's own words | "week 1 of the 8-week plan" |
| Q2 decision, NAMER office hours | Tuesday 8 December 2026, 15:00–16:00 ET |
| Promo-code fulfillment pause | 23 December 2026 through 4 January 2027 (rules) |
| Feature freeze | 17 January 2027 |
| Promo-code request cutoff | 22 January 2027, 12:00 PT |
| Target submission | 24 January 2027 |
| Deadline | 25 January 2027, 17:00 PT |
| Judging | 4–16 February 2027 |
| Winners announced | 19 February 2027 |

The week rows are a planning frame anchored on those dates and on the README. They are not a schedule copied from `LOOP-STATE.md`.

| Week | Dates (2026–27) | What the stack decision changes |
|---|---|---|
| W1 | 1–7 Dec | Bootstrap is done: vendored guard, film fixture contract, no voice server yet. This note is the W1 output for Q2. No SDK install in W1. |
| W2 | 8–14 Dec | 8 Dec decision. Then: accept Conversation Relay terms, confirm the account is off trial, point a TwiML App at `POST /voice`, open `/ws`, speak one English snapshot sentence with `last: true`. Office-hours unknowns below are answered before any second path is coded. |
| W3 | 15–21 Dec | Barge-in on that sentence: cancel the task, trim history, move a chapter index using `utteranceUntilInterrupt`. Declare `en-US` and `fr-FR` `<Language>` entries (ElevenLabs voice id + Deepgram model each). One `language` frame switches the session. The number guard runs before any frame is sent. |
| W4 | 22–28 Dec | Promo codes are not fulfilled from 23 Dec. Do not block on a new code. Offline work: chapter cursor, `split_short_sentences`, snapshot JSON shape (`film_chapters.{en,fr}.json`, `sea_state.json`, `grib_summary.json` per the README). |
| W5 | 29 Dec–4 Jan | Still inside the fulfillment pause. Film-player sync: publish the cursor (chapter id, sentence index) to the browser from the orchestrator. Twilio does not sync a film player. **Unverified** how the Voice JS SDK client in the README diagram shares a call with a PSTN Conversation Relay session. Treat the browser as a subscriber of our cursor, not as a second Conversation Relay party, until that is proven. |
| W6 | 5–11 Jan | SMS link to a stop page via the Messages API, and a human handoff through `<Connect action>` / `end` + `HandoffData`. No payment verbs. Preferred language saved in the external store. A Memory trait write is optional and off the hot path. |
| W7 | 12–18 Jan | Feature freeze 17 Jan. Freeze persona, chapter set, both voices, the guard, and the no-money line. After the 17th, only defects. Do not start an SDK migration this week. |
| W8 | 19–25 Jan | Submit 24 Jan, hard stop 25 Jan 17:00 PT. Video under 3 minutes, live call in the first 10–15 seconds, showing a barge-in and a resume. Public repo, OSI license already at the top of this repo (Apache-2.0; vendored MIT notice kept). Phone number for judges. English description. If a promo code is still required, the request form closes 22 Jan 12:00 PT. |

Judging criteria that this choice is aimed at:

- **Technological implementation** — Conversation Relay, real barge-in, a measured time-to-first-safe-sentence, a non-trivial state machine. Agent Connect is listed as recommended. Ask on 8 Dec whether a raw Conversation Relay project is scored below an SDK project when both are legal entries. See the fallback.
- **Design** — turn-taking, a stable voice per language, a no-money line that is not cut off, errors that do not drop the call (`64107` does not end the session; ten consecutive bad frames do).
- **Potential impact / innovation** — a sailing-film narrator with live sea-state answers is a persona that reacts to the caller. The snapshot tools and the SMS link are Track 1 behaviors inside that character. The rules say pick one track. **Recommendation:** submit as **Track 1 (The Voice AI Agent)**, and describe the tools as part of the character.
- **Presentation** — the demo is the interrupt-and-resume, not the architecture diagram. The diagram is the optional architecture write-up.

Captain constraints, and which stack they bind to:

| Constraint | Implication | Which option |
|---|---|---|
| Read-only NAVIGUIDE snapshots | Voice process only reads compact JSON written off-call from public GET endpoints. No Copernicus, GRIB, or film writer on the call. Snapshot age is spoken or held as data, not invented. | Same either way. Raw CR makes it obvious the socket handler never imports a heavy client. |
| Spoken number guard | `filter_numbers` / `spelled_numbers_to_digits` / `expand_spoken_units` run on each sentence **before** a `text` frame. Film fixture text already passes the guard against its own metadata (`tests/test_spoken_guard.py`). Live answers use the snapshot as `facts`. Dropped sentences are not spoken and not stored as if they were. | Both can yield safe sentences. Raw frames make "not sent" obvious. |
| No money by phone | No payment, pledge, or card, ever. This is a dialogue policy plus an output filter, not a Twilio product. The refusal sentence is sent with `interruptible: false` so it is heard in full. TAC and Memory are the wrong place for card data even if someone asked. Do not enable a payment connector. | Raw CR can set `interruptible` per sentence today. TAC's `send_response` cannot. |
| Film chapter narration sync | The cursor advances only on text Twilio has accepted as played: the full sentence when we sent `last: true` and no `interrupt` arrived, or `utteranceUntilInterrupt` when one did. Resume speaks the next unplayed sentence. The browser player follows the cursor. | This is the reason to own the socket. TAC cancels playback ghosts and then stops. The cursor logic would still be ours, with less of the frame available. |
| Interrupt, answer, offer to resume | After the answer, one short line offers to continue the chapter, then the next sentence streams. `preemptible` is how a new answer replaces a chapter sentence we have already queued. | Raw CR. |
| End with SMS or a human | Messages API for the link. `<Connect action>` for the handoff, with `HandoffData` so the next leg sees why. Orchestrator is not required for one SMS. | Raw CR now. TAC messaging later if channels multiply. |

Submission constraints that are easy to miss: the project must be new or significantly changed after 1 December 2026 (this repo's voice plane does not exist yet, so that bar is the voice work, not the vendored NAVIGUIDE files). Judges may dial the number through 16 February 2027. Materials in English, or translated. One promo code per entrant, first come, expires 25 January 2027 17:00 PT.

## Trade-offs

| Criterion | Raw Conversation Relay | TAC (`TACFastAPIServer` + Voice + SMS + Memory) |
|---|---|---|
| Time to first safe sentence | We send the first guarded sentence as soon as it exists. Chapter text does not wait on an LLM. | Same, if the generator yields sentences. A string return waits for the whole reply (`last: true` once). `memory_mode="always"` adds a Recall first. |
| Per-token `last` | Full control. | SDK sets `last: false` per chunk and a final empty `last: true`. |
| `lang` / `interruptible` / `preemptible` | On each frame. | Not on the `send_response` template in 2.6.0. |
| Mid-call `en-US` ↔ `fr-FR` | `language` message, both TTS and STT, after `<Language>` is declared. | `<Language>` declaration yes. Switch message not in the documented API. |
| Playback ghost | Our task cancellation. | SDK cancels the stream task by default, then sends empty `last: true`. |
| History ghost and chapter cursor | Our trim of history **and** the film index to `utteranceUntilInterrupt`. | Our trim still. SDK does not do it. Partials are omitted from Orchestrator history only. |
| Speculative STT (`partialPrompts`) | Available. | `last: false` prompts are ignored. |
| Cross-channel memory | Optional post-call trait write. Live state is external. | Built in, with voice Recall defaulting off. Live cursor still does not belong there. |
| SMS stop-page link | Messages API from the same FastAPI app. | `SMSChannel` if Orchestrator is configured. |
| Dependencies | FastAPI, uvicorn, Twilio helper. | Those plus TAC 2.6.0, `httpx`, `pydantic`, Segment analytics library. |
| Render | `0.0.0.0:$PORT`. One instance. External session store for reconnect. | Same, plus `TWILIO_SERVER_PORT=$PORT` and `TWILIO_VOICE_PUBLIC_DOMAIN`. Multi-instance is documented as unsafe without a shared store. |
| Observability | Voice Insights Conversation Relay summary. | That, plus SDK logs and a Segment `Response Sent` event. |
| Hackathon wording | Explicitly allowed. "Recommended" label sits on the other option. | Matches the recommended label. Hides the frames the demo is judged on. |
| Reversibility | The narration machine stays ours. | Moving off the SDK means re-implementing the socket we would have written anyway. |

## Unknowns to verify at NAMER office hours

Tuesday 8 December 2026, 15:00–16:00 ET. Ask these. Do not guess them in code before the answers.

1. **Scoring.** Does "Agent Connect (recommended)" lower the technological-implementation score of a raw Conversation Relay project that still uses `<ConversationRelay>`, handles interrupts, and measures time-to-first-token? If yes, take the fallback the same week, not in W7.
2. **Track.** Confirm Track 1 (The Voice AI Agent) is the right single track when the character also sends an SMS and reads sea-state snapshots.
3. **Account.** Is the Berry Twilio account already off trial, with the Conversation Relay AI/ML addendum accepted, and ElevenLabs enabled? Rules: Conversation Relay is absent on trial; promo requests close 22 January 2027 12:00 PT; no fulfillment 23 December–4 January.
4. **`utteranceUntilInterrupt` fidelity** on ElevenLabs `en-US` and `fr-FR` for a sentence that contains an expanded number ("12 nautical miles"). Is it a prefix of what we sent? What arrives if the caller interrupts during the first word?
5. **Playback vs `last`.** On ElevenLabs, does the caller hear audio before the `last: true` frame? Voice Insights "First Token Received" is the measurement to record on that call.
6. **Language API in the SDK.** Is there a supported way, in the Python release they want hackathon teams on, to send `language` / `config` and per-token `lang` and `interruptible`? 2.6.0's `send_response` does not. Does `VoiceChannel.get_websocket` return the live socket, and is writing to it supported or a race?
7. **`prompt.lang` with `transcriptionLanguage=multi`.** Is Deepgram + ElevenLabs required for that mode, and what `fr-FR` voice ids are actually enabled on a hackathon account?
8. **Reconnect payload.** With `applicationReconnect=true`, are in-flight outbound text frames replayed, or only inbound events? We will plan for inbound-only.
9. **Memory.** If we write a preferred-language trait at call end, is it readable on the next call without waiting for observation extraction? What Recall latency should we expect if someone turns voice `memory_mode` to `"always"`? Is "Memora" this product?
10. **Segment.** Can `track_event` / `segment-analytics-python` be turned off, and what does "Response Sent" contain?
11. **Human handoff.** For a crew-member handoff, is `<Connect action>` plus `HandoffData` enough, or do they expect Conversation Orchestrator on the submission?
12. **Browser film sync.** Nothing in the Conversation Relay docs links a Voice JS SDK client and a PSTN Conversation Relay session to one film clock. Confirm we should publish our own cursor to the page.

## Fallback and migration

The media path does not change if we move. Both options are Conversation Relay. The narration module (chapter cursor, guard, sentence chunker, interrupt trim) must not import TAC. It yields sentences and consumes `utteranceUntilInterrupt`. The transport is a thin adapter.

**If raw Conversation Relay is blocked** (terms not accepted, ElevenLabs 64101, or office hours say the SDK is required for the score):

1. Keep the narration module.
2. Add `twilio-agent-connect[server]` at a pinned version (do not float).
3. Run **voice only**: `VoiceChannel` with `memory_mode="never"`, no `SMSChannel`, no Memory store. `default_twiml_options.languages` declares `en-US` and `fr-FR`.
4. `on_message_ready` / `on_interrupt` call the narration module. The generator yields guarded sentences, not bare LLM tokens.
5. Set `TWILIO_SERVER_PORT` to Render's `PORT`, `TWILIO_SERVER_HOST=0.0.0.0`, and `TWILIO_VOICE_PUBLIC_DOMAIN` to the public host. One instance.
6. SMS stays on the Twilio REST client, not on TAC, until Orchestrator is actually needed.
7. If step 4 still cannot send `language` or `interruptible: false`, do not invent a parallel socket. Ask Twilio (item 6) and, until there is a supported frame, switch language by ending the `<Connect>` and opening a new Conversation Relay with the other `<Language>` as the session default. That is a worse caller experience (a seam in the call) and it is the documented TwiML control we know works. **Unverified** how short that seam is. It is preferable to racing `get_websocket`.

**If Conversation Relay itself is unavailable** on the account through W2: the hackathon also allows Media Streams or Elastic SIP Trunking. That means we own STT and TTS. It throws away the interruption and language machinery above and does not fit a freeze on 17 January. Do not start that path unless office hours say Conversation Relay cannot be turned on for this account. TAC's tree also contains a `media_streams` package; this spike did not review it.

**Moving the other direction later** (raw CR now, TAC after the hackathon) is the same adapter swap: the socket handler is replaced by `on_message_ready`, the cursor store stays, Memory traits are added at call end. No Orchestrator conversation id should become the primary key of the film cursor. Use `sessionId` from the Conversation Relay `setup` message, which the reconnect docs say to reuse.

**Do not migrate during W7.** A transport change after 17 January eats the freeze. If item 1 at office hours forces TAC, do it in W2 while the only spoken behavior is one sentence.

## Sources

Official docs and rules, read for this note:

- Conversation Relay overview: https://www.twilio.com/docs/voice/conversationrelay
- WebSocket messages (text, interrupt, language, errors 64101–64114): https://www.twilio.com/docs/voice/conversationrelay/websocket-messages
- `<ConversationRelay>` noun (`interruptible`, `ignoreBackchannel`, `applicationReconnect`, `reportInputDuringAgentSpeech`, `intelligenceService`): https://www.twilio.com/docs/voice/twiml/connect/conversationrelay
- Update configuration during a call: https://www.twilio.com/docs/voice/conversationrelay/dynamic-configuration
- Best practices (streaming `last`, language switching, reconnect, echo filtering): https://www.twilio.com/docs/voice/conversationrelay/best-practices
- Onboarding and WebSocket signature: https://www.twilio.com/docs/voice/conversationrelay/onboarding
- Provider failover: https://www.twilio.com/docs/voice/conversationrelay/provider-failover
- Voice Insights Conversation Relay summary (latency split, first token, interrupt, language changed): https://www.twilio.com/docs/voice/voice-insights/conversation-relay-summary
- Interruption handling (history trim, Flux, backchannels, the latency figures with an unread footnote): https://www.twilio.com/en-us/blog/insights/ai-voice-agent-interruption-handling
- Agent Connect overview (not PCI, not HIPAA, instance-local sessions): https://www.twilio.com/docs/conversations/agent-connect and https://www.twilio.com/docs/conversations/agent-connect/overview
- Add TAC to your agent (streaming generator, `TACFastAPIServer`): https://www.twilio.com/docs/conversations/agent-connect/build-with-tac
- Channels (`memory_mode`, `on_interrupt`, routes): https://www.twilio.com/docs/conversations/agent-connect/channels
- Conversation Memory overview and concepts: https://www.twilio.com/docs/conversations/memory and https://www.twilio.com/docs/conversations/memory/conversation-memory-concepts
- Recall API: https://www.twilio.com/docs/conversations/memory/api-quickstart
- Hackathon brief: https://twilio.devpost.com/
- Hackathon official rules (dates, trial limits, promo codes, tracks, judging): https://twilio.devpost.com/rules
- Render WebSockets: https://render.com/docs/websocket
- Render free-instance spin-down, including WebSocket traffic: https://render.com/docs/free
- Render web services and `PORT`: https://render.com/docs/web-services

Official SDK (commit `b0a0e6066e45e1cb0d908609e8fa5553fb14cd0c`, version 2.6.0):

- Repository: https://github.com/twilio/twilio-agent-connect-python
- `src/tac/channels/voice/conversation_relay/provider.py` — stream frames, interrupt cancellation, partial-prompt ignore, "partial responses are not saved"
- `src/tac/channels/voice/conversation_relay/twiml.py` and `config.py` — `<Language>` children, `memory_mode` default `"never"`, `ThreadSafeSessionManager` default
- `src/tac/server/fastapi_server.py` and `src/tac/server/config.py` — routes, signature checks, host `0.0.0.0`, port `8000` / `TWILIO_SERVER_PORT`
- `pyproject.toml` — Python `>=3.10`, `twilio>=9.8.3,<10`, `segment-analytics-python`, `[server]` extra
- `tests/test_interrupt.py` — `on_interrupt` receives `InterruptMessage.utteranceUntilInterrupt` and does not itself trim a chat history
- TypeScript SDK (not read line by line; the channels doc shows the same `onInterrupt` callback): https://github.com/twilio/twilio-agent-connect-typescript

This repository, at `e631eb3`:

- `README.md` — Captain promise, three-plane architecture, week 1 of 8, read-only NAVIGUIDE, no money by phone
- `vendor/naviguide/spoken_guard.py` — `filter_numbers`, `split_short_sentences`, `expand_spoken_units`
- `tests/test_spoken_guard.py` — film chapters must pass the number guard against their own fields
- `.env.example` — ElevenLabs TTS, Deepgram STT, `PUBLIC_BASE_URL`, `SNAPSHOT_DIR` (names only)

### Unverified, on purpose

- Audio starts before `last: true` (implied by the streaming docs, not stated as such).
- The blog's 0.5 s / 0.725 s figures, including the footnote.
- `utteranceUntilInterrupt` is a stable prefix of our tokens for ElevenLabs in English and French.
- Whether `transcriptionLanguage="multi"` requires the Deepgram + ElevenLabs pair.
- The exact French backchannel phrase list.
- Whether `VoiceChannel.get_websocket` is a supported way to send a `language` frame.
- Whether `on_message_ready` receives `prompt.lang`.
- "Memora" as a public product name. Not found. Conversation Memory is the public name.
- Segment opt-out and the exact `Response Sent` payload.
- How long a TwiML-level language reseat (hang up `<Connect>`, reconnect) sounds to the caller.
- A Voice JS SDK client sharing one Conversation Relay film clock with a phone call.
- Whether judges score raw Conversation Relay below Agent Connect.
- Line-by-line Memory write status codes beyond the overview (async extraction, Recall frequency left to the voice app).
- The `media_streams` package inside the TAC repo. Not reviewed.
