# Devpost submission draft

> **Track decided:** Clément chose Track 1, The Voice AI Agent, on 6 December 2026. This draft enters Track 1 only.

Draft for the Twilio Voice AI Hackathon form, in English. Paste **Inspiration** through **What's next** into Devpost. If the form has no extra fields, put **Safety and guardrails** and **Expedition facts** at the end of "What it does". The **Technical appendix** is for the repository, not for the form.

This draft was checked against `voice_ai/actions/sms.py`, `voice_ai/orchestrator/app.py`, `voice_ai/orchestrator/captain.py`, `voice_ai/orchestrator/relay.py`, and `render.yaml` in this tree. It does not record a completed live phone call, live film playback, live ElevenLabs utterance, delivered SMS, or browser call. Each of those is marked `[PENDING LIVE DEMO]`. Phone calls carry zero payments. No real SMS is sent until the free Twilio credits are on the account.

| Field | Draft value |
|---|---|
| Project | Captain speaking: Berry-Mappemonde Voice AI |
| Repository | `Berry-Mappemonde/berry-mappemonde-voice-ai` |
| Licence | Apache-2.0, with the vendored MIT notice kept |
| Track | Track 1, The Voice AI Agent. Tools and the SMS link sit inside the Captain. One track only. |
| Deadline | Monday, 25 January 2027, 8:00 PM ET |
| Phone number on the form | Leave blank until Q1, Q2, and Q3 in the appendix are recorded |

Related notes already in the tree: [ARCHITECTURE.md](ARCHITECTURE.md), [SAFETY-AND-GUARDRAILS.md](SAFETY-AND-GUARDRAILS.md), [DEMO-SCRIPT.md](DEMO-SCRIPT.md), [VA-12-EVAL-GRID.md](VA-12-EVAL-GRID.md), [DEPLOYMENT.md](DEPLOYMENT.md). The judge procedure is [JUDGE-PLAYBOOK.md](JUDGE-PLAYBOOK.md). The merge order is [MERGE-AND-RELEASE-RUNBOOK.md](MERGE-AND-RELEASE-RUNBOOK.md).

## Inspiration

Berry-Mappemonde is a sailing expedition with a crew of 6, on an official route of 38,747 nautical miles. Departure is envisaged from 15 May 2027, once the boat is financed. Its story already exists as a film, a route and a logbook. We wanted anyone to be able to ring the expedition and hear that story from the Captain himself, then cut in with a real question: where is the boat, what is the wind doing, where is the next stop. He should answer from the log he actually holds, in English or in French, and then pick the story up where he left off.

Two things worried us from the start. A phone line is a poor place to handle money, and a voice model is very good at saying a confident number it has just made up. For a voyage with a fixed official route, a fluent sentence with an invented distance is a false log entry. So we set two rules before anything else: the Captain never takes a payment, and he never speaks a figure that is not in the expedition's verified facts.

There was one more wrinkle. The film is the 2026 virtual simulation of the voyage, a rehearsal of the story. It is not the boat's position on the day you call, and it is not the real departure. The Captain has to say so.

## What it does

You call the Captain from a phone, or from a page in your web browser. He answers "Captain speaking. I am an AI, and this call is transcribed. Welcome aboard Berry-Mappemonde." He can tell the expedition's story sentence by sentence, framed as the 2026 virtual simulation.

On the browser page you choose English or French, a free chat or the story, and, for the story, a length: 2, 3, 5 or 10 minutes, or the full story. The shorter versions are made by dropping whole sentences from the written story, never by rewriting it, so no new figure can slip in.

You can interrupt him at any point. Ask about the boat's position and the weather, the next stops, a particular stopover, the expedition's key facts or the current chapter, and he answers from local data. Then he goes back to the story at the sentence you were hearing when you cut in. Ask "Can you speak French?" and he switches language mid-call; the story carries on from the same place in French. Other questions go to a language model, grounded on a small offline knowledge pack about the expedition.

He will not take a payment, a pledge, a card or a donation, by voice or by keypad. In English, the refusal is:

> I am the Captain, and I cannot take a payment, a pledge, a card, or a donation by voice or by keypad. I can send a public link by SMS, or hand you to the crew.

On a phone call he can text a public Berry-Mappemonde page, and email the crew a callback note once the caller has clearly agreed to share their number. Until the email settings are in place, he says he cannot take a note. The served Captain chooses the text sender at startup from `sms_sender_from_env`. When the account SID, the sender number, and either the auth token or both halves of an API key are set, that sender is `TwilioSmsSender`, which posts to the Twilio Messages API and returns before the POST finishes. When any of those settings is missing, the sender is `MockSmsSender`, which records the same page in memory and opens no connection. `render.yaml` does not cut this choice: those credential keys are `sync: false` placeholders, and `TWILIO_SMS_DAILY_CAP` is the literal `50`. The switches the blueprint does turn off are `WEBRTC_ENABLED` (`false`), `VOICE_AI_ENABLE_DEMO_UI` (`false`), and `autoDeployTrigger` (`off`). None of those three chooses the SMS sender. The sender does not read the Twilio balance. The code queues the POST whenever the credentials are present. No real SMS is sent until the free Twilio credits are on the account. A request for the link sends the expedition page in the call's language. A money refusal sends `/en/` or `/fr/`. The association pages are on the allowlist, and neither of those two paths selects them. Each call can accept at most 3 texts. The daily cap resets at UTC midnight. The Captain says the text is on its way when the sender accepts it, which is before the POST result. A browser call has no phone number, so there he sends neither a text nor a callback, and says so.

The service also protects its budget. When a spending cap or a daily minutes cap is reached, callers hear a short apology in English and French and the call ends. Each call also has a hard time limit, which is 15 minutes on the deployed settings, long enough for the full story and its questions.

## How we built it

Twilio Conversation Relay carries the call. It turns the caller's speech into text with Deepgram and speaks the Captain's replies with ElevenLabs v4 voices, one for English and one for French. Our server runs one Captain per call. For each turn it decides whether this is a money request, a request for the crew, a question one of five local data tools can answer, or a free question for the language model. Weather and sea state come from a background job that fetches public Open-Meteo forecasts every six hours and writes them to disk. During a call, the Captain reads only local files.

Four parts carry most of the weight.

**Barge-in with exact resume.** The story is sent to the voice a little ahead of time, about ten to fifteen seconds of speech, not a whole chapter at once. When you interrupt, Twilio tells us how much of the reply you actually heard. We use that to put the story's bookmark back on the sentence you were hearing: a sentence cut off halfway is replayed, a finished one is not repeated, and anything queued but not yet spoken is put back. After answering, the Captain says a short cue in your language and carries on.

**Numbers only from verified facts.** Every reply, whether it comes from the model, a tool or a fixed line, passes through a number guard before it is spoken. A sentence whose figure, in digits or in words, is not in the verified facts for that turn is dropped. While the model streams, a small buffer holds back half-finished words and figures so that nothing is spoken before it has been checked. If no sentence survives, the Captain says the figure is not in his current logbook.

**The zero-payment rule.** Money is handled by code that runs before the model, not by a line in the prompt. A payment request never reaches the model. The Captain gives a fixed refusal that cannot be talked over, keypad tones never reach the model or a payment service, there is no payment tool, and the instructions Twilio receives for the call contain no payment step. In the phone welcome menu, 1 chooses a chat and 2 chooses the story. On any call, 9 deletes what the app keeps about the caller. If the team sets a crew phone number, the server can also tell Twilio to transfer the call to that number, and to no other. The only thing he can send is a link to a public page.

**Phone and browser on one Captain.** The browser page uses Twilio's Voice SDK to place a call into the same Conversation Relay path as the phone line, so both reach the same Captain, with the same guards, limits and voices. Before the server hands the page a short-lived call token, it checks the page's origin, a Cloudflare Turnstile challenge and a per-address rate limit. Browser calling is built and tested offline. It is switched off on the deployed service until its Twilio and Turnstile keys are set.

Whatever the fixed rules and the local tools do not answer goes to DeepSeek V4 Flash on Microsoft Azure. Nebius is only a reserve, with DeepSeek V4.1 Flash: if Azure has not started answering within three seconds, or fails before its first word, Nebius takes the turn, and if both fail the Captain says a fixed line. Every turn is labelled with whether it was generated and by which model, so a replayed story sentence is never reported as a fresh model reply.

## Challenges we ran into

The film and the real voyage disagree on purpose. The story talks about 2026, and one line puts the boat in La Rochelle "today". Departure is envisaged from 15 May 2027, once the boat is financed. We kept the film text untouched and framed each sentence as it is spoken, so the original stays intact and the caller hears the simulation described as a simulation.

Two route figures are easy to confuse. The official route is 38,747 nautical miles. The legs of the simulation add up to a larger total. A model that "helpfully" rounds either one fails the number guard, because the rounded figure is not in the facts. Shortening the story carried the same risk, which is why the shorter versions only ever remove sentences.

Interruptions were harder than they look. Sending a whole chapter at once meant that, after a barge-in, we no longer knew which sentence the caller had actually heard, and stray words from the cancelled reply could leak into the next one. Pacing the story and trusting Twilio's "heard so far" text fixed that offline. Whether that text lines up with ElevenLabs v4 audio on a real call is still to be measured `[PENDING LIVE DEMO]`.

The system prompt tells the model to refuse money, but that sentence is not the safeguard. The refusal has to run first everywhere: in the text harness, in the test scorecard and on the live call. The keypad was a second way in, so keypad tones never become a prompt.

A public web page that hands out call tokens is an open invitation to run up a bill. We put the origin check, the Turnstile challenge and the rate limit in front of it, and the browser call shares the same spending cap, daily minutes cap and call time limit as the phone line.

Signature checks have to fail closed. A missing Twilio auth token means the call is refused, not waved through as "local". A proxy that changes the public address also fails closed, which is correct, but in the logs it looks very much like a Twilio outage.

## Accomplishments that we're proud of

- One Captain behind both a phone number and a browser page, with the same guards and limits.
- Interrupt the story, ask a question, and resume at the sentence you were hearing, in either language.
- The story in five lengths and two languages, without a single rewritten figure.
- No invented numbers, enforced in code, in digits and in words, in English and in French.
- A money gate that never calls the model. Texts stay on public Berry-Mappemonde pages, with a cap of 3 per call and a daily cap. The served app posts through Twilio only when the account settings are present. No real SMS is sent until the free Twilio credits are on the account.
- An offline scorecard that fails if a critical rule breaks. It runs with a fake model and makes no network calls, and it passes on this commit.
- Cost safety built in: a spending cap, a daily minutes cap, a limit on simultaneous calls, and a time limit on every call.

## What we learned

The prompt is a script; the safeguard is the product. A safety sentence in the system prompt does not stop a bug that skips the money check. The scorecard exists so that such a skip shows up as a failure.

Figures have to be boring. If a number is not in the facts, the sentence does not get spoken. Spelled-out numbers count: "five thousand" is the same bug as an invented digit.

What was sent is not what was heard. The caller's ear is the only reliable bookmark, and resuming the story correctly depended on using it.

A film is a document with a date. Playing it on a phone does not make that date "now". Framing the 2026 virtual simulation in the spoken line, and leaving the film text alone, keeps both the demo and the archive honest.

Failing closed is simpler. Missing signature material is a refusal. An unknown setting is a refusal. An unknown web host is a refusal. The interesting code is the part that speaks.

A public page costs money. Opening the Captain to browsers meant treating every token request as a possible bill.

## What's next

First, the live checks that this draft cannot claim yet: a signed phone call on the deployed service `[PENDING LIVE DEMO]`, that call playing a chapter framed as the 2026 virtual simulation `[PENDING LIVE DEMO]`, and the Captain speaking in the ElevenLabs v4 voice `[PENDING LIVE DEMO]`. We will also confirm a text message arriving on a real handset `[PENDING LIVE DEMO]` and a browser call on the deployed page once browser calling is switched on `[PENDING LIVE DEMO]`. The public judge number goes on the form only after those recordings exist.

Next, we send the crew callback ticket to a real inbox, and let phone callers ask for a story length out loud; the part that understands requests like "the five-minute version" is written but not yet connected to the call. After that, a live map that follows the story as the Captain tells it. The server already publishes the story's position, but the map page itself is not in this repository.

Features freeze on 17 January 2027; after that, only defect fixes, with no new payment path and no new outside service. We aim to upload the video, at most three minutes long, by 24 January 2027, so that a failed upload can be retried before the deadline.

## Safety and guardrails

Each rule is enforced in code, and a test fails if it is skipped. The full map is [SAFETY-AND-GUARDRAILS.md](SAFETY-AND-GUARDRAILS.md).

**AI transparency.** Every turn is logged as generated or not, with its source and model. A replayed story sentence is not a new generation, and a money refusal is local, so it carries no model name.

**No invented numbers.** Any sentence whose digits or spelled-out numbers are not already in the facts is dropped, in English and in French. Tool answers go through the same filter.

**No money on the phone.** The money check runs before the model. The caller's words are not repeated back in the refusal. Keypad tones cannot pay. There is no payment tool. Text messages can only carry public berrymappemonde.org pages.

**Signed webhooks, failing closed.** Twilio signs each request. A missing token, a missing signature or a wrong signature gets a refusal. Tokens and signatures are never logged.

**Spending limits.** A Twilio usage alert can latch a kill switch. Daily call minutes, simultaneous calls and the length of each call are capped. A blocked caller hears a short apology and the call ends.

### What is kept from a call, and for how long

The greeting says that the call is transcribed, and it is. This is what the code does with that text.

**What our app keeps.** The app receives the caller's words as text. It receives no audio, and it does not ask Twilio to record the call. Before it keeps text or sends it to the language model, it looks for email addresses and long numbers, and removes the ones it recognises. It can miss some, such as an email address spelled out in words or a phone number written with commas. It does not remove names or anything else the caller says. On the deployed service, our own log lines contain neither the caller's words nor the phone number.

- **The conversation** is held in the server's memory during the call. Up to 40 messages stay there after the call ends, so that a dropped call can resume. After two minutes they can no longer be used, and they are deleted when the next call ends or reconnects, or when the server restarts.
- **One record per phone number** is saved on the server's disk after each reply: the language, the place in the story, the Captain's last reply (up to 280 characters) and the time. That reply can repeat something the caller said, such as a name. The record is filed under a salted one-way hash of the number, not the number itself. Once it is 24 hours old, it is deleted the next time any caller's record is saved, so it stays longer if nobody calls. The Captain does not use it to recognise a returning caller yet. Without the salt setting, no record is saved. None is saved either when the caller hides their number.
- **The caller's phone number,** as Twilio sends it, is never written to that disk. If the caller asks for the crew, the Captain asks before he shares the number. He sends it only after a clear yes, in one email to the crew through Brevo. That email holds the number, the language, the time and a random reference, and nothing the caller said. The app cannot delete an email it has sent. Until the email settings are in place, he sends nothing and says so. If the call is transferred to a crew phone line instead, the number is held until the transfer ends, at most one minute past the call's time limit.
- **Text messages** pass the number to Twilio, and the last number texted stays in memory until the next text or a restart. When texting is not set up, a test sender keeps the numbers in memory until a restart.
- **To limit abuse,** the hash of the number also stays in memory until a restart. A browser call gives us no phone number, so it leaves no record on disk and no callback note. It does give us an IP address, which is used to limit requests for one minute and is deleted at a later request.

**What other companies may keep.** Our code does not control this, and we have not checked how long each of them keeps data. The two AI providers are described below. Twilio carries the call, so it handles the phone number, the audio and any text message. Through Twilio, Deepgram turns the speech into text and ElevenLabs speaks the replies. Cloudflare checks browser callers and receives their IP address. The browser page also loads files from other companies, such as jsDelivr, which then see the visitor's IP address. Render hosts the server and its disk in Oregon, USA. Their own terms, and the settings of our accounts with them, decide what they keep.

**Which AI providers receive the words.** Whatever our fixed rules and local tools do not answer, such as an open question or a remark, goes to a language model. It is sent with the conversation so far, after the removals described above.

- **Microsoft Azure comes first.** Microsoft describes how it handles text for the [models it sells on Azure](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/data-privacy), and [DeepSeek V4 Flash is one of them](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure). It says that the model itself stores no text, that the text is not available to the company that made the model, and that it is not used to train AI models without our permission. Its [abuse checks](https://learn.microsoft.com/en-us/azure/foundry/openai/concepts/abuse-monitoring) are automatic and can use AI. Authorised Microsoft staff may read text that these checks flag, and Microsoft can store text for that review. We found no time limit for this storage on those pages.
- **Nebius is only a reserve.** It receives the same text when Azure does not start answering in time, fails before its first word, or is being skipped after errors or too many requests (up to five minutes at a time). Zero Data Retention is on in our Nebius account (confirmed on 27 December 2026). With that setting, [Nebius says](https://docs.tokenfactory.nebius.com/legal/legal-quick-guide) that it does not store the questions or the answers once each request is processed.
- **Where Azure processes the text.** We use a "Data Zone Standard" deployment in the France Central region. For this type, [Microsoft says](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/deployment-types) that Azure processes the text only inside its EU data zone. That zone can include Norway and Switzerland as well as EU countries.
- **Where Azure stores text.** This is a separate question. If Microsoft stores text for the review above, [it says](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/data-privacy) that the text stays in the Azure geography of our resource, which is in France.
- **We do not guarantee that Nebius processes the text in Europe.** Nebius [gives no regional guarantee](https://docs.tokenfactory.nebius.com/public-serverless) for the kind of access we use.
**"Forget me".** At any moment of a call, the caller can say "forget me" or "oubliez-moi", or press 9 on a phone. The app then deletes the conversation, the saved record, the last number texted, any text to that number that is still waiting to be sent, and the counters under the hash of the number. It saves nothing about the caller for the rest of the call, and the Captain says whether the deletion worked. If the number is hidden, or in the browser, only what belongs to that call can be found and deleted. If the crew already has a callback email, the Captain says so, and that the caller can write to the association to have it deleted. The greeting does not tell callers about this option yet.

**What other companies may keep.** Our code does not control this, and we have not checked how long each of them keeps data. Twilio carries the call, so it handles the phone number, the audio and any text message. Through Twilio, Deepgram turns the speech into text and ElevenLabs speaks the replies. Brevo delivers the callback email, so it handles the number in it. Google Gemini receives open questions with the conversation so far, after the removals described above. If the fallback is switched on, NVIDIA can receive the same text when Gemini is slow or fails. Cloudflare checks browser callers and receives their IP address. The browser page also loads files from other companies, such as jsDelivr, which then see the visitor's IP address. Render hosts the server and its disk in Oregon, USA. Their own terms, and the settings of our accounts with them, decide what they keep.

## Expedition facts

These figures are the official expedition. They are the only ones the draft uses for the voyage itself.

| Fact | Value |
|---|---|
| Departure | Envisaged from 15 May 2027 (`2027-05-15`), once the boat is financed |
| Official route | 38,747 nautical miles |
| Crew | crew of 6 |
| 2026 NAVIGUIDE film | the 2026 virtual simulation |
| Money on the phone | zero payments; SMS only to the `berrymappemonde.org` allowlist |
| Hackathon deadline | Monday, 25 January 2027, 8:00 PM ET |

## Technical appendix

Not for the Devpost form. File-level detail for the repository and for judges who open it.

### Where things live

| Concern | Code |
|---|---|
| Served app: `POST /twiml`, `WebSocket /ws`, `GET /healthz`, `GET /events` | [app.py](../voice_ai/orchestrator/app.py), `create_captain_app` |
| One Captain per call, turn routing | [captain.py](../voice_ai/orchestrator/captain.py) |
| Barge-in, `utteranceUntilInterrupt` rewind, resume cue | [relay.py](../voice_ai/orchestrator/relay.py), [pacing.py](../voice_ai/narration/pacing.py) (10 to 15 s lookahead) |
| TwiML, `lang` / `mode` / `duration` parameters | [twiml.py](../voice_ai/app/twiml.py): ElevenLabs v4, Deepgram `nova-3-general`, `en-US` and `fr-FR` |
| Story length (2, 3, 5, 10, `integral`) | `condense_chapters` in [anchors.py](../voice_ai/narration/anchors.py); hangup window in [call_budget.py](../voice_ai/cost_guard/call_budget.py) |
| Browser calling: `GET /call`, `GET /webrtc/token` | [router.py](../voice_ai/webrtc/router.py), [token.py](../voice_ai/webrtc/token.py), [page.html](../voice_ai/webrtc/page.html) |
| Microsoft Azure first, Nebius in reserve | [config.py](../voice_ai/llm/config.py), [router.py](../voice_ai/llm/router.py), [openai_compat.py](../voice_ai/llm/openai_compat.py) |
| Canned line when every model fails | [fallback.py](../voice_ai/resilience/fallback.py) |
| Number guard | [spoken_guard.py](../vendor/naviguide/spoken_guard.py), [guard.py](../voice_ai/persona/guard.py), [stream_hold.py](../voice_ai/persona/stream_hold.py) (holds an unfinished figure while the model streams), `SpeechBuffer` in [speech.py](../voice_ai/orchestrator/speech.py) |
| Offline BM25 grounding | [retriever.py](../voice_ai/offline_pack/retriever.py), [knowledge.json](../voice_ai/offline_pack/knowledge.json) |
| Money refusal text | `MONEY_REFUSAL_EN` and `MONEY_REFUSAL_FR` in [guard.py](../voice_ai/persona/guard.py) |
| SMS | `TwilioSmsSender`, `MockSmsSender`, `sms_sender_from_env` in [sms.py](../voice_ai/actions/sms.py) |
| Crew callback note (email) | `CallbackNotes` in [callback_notes.py](../voice_ai/actions/callback_notes.py) |
| Webhook signatures | [signatures.py](../voice_ai/app/signatures.py), [security/signatures.py](../voice_ai/security/signatures.py) |
| Cost guard, kill switch, call usage | [router.py](../voice_ai/cost_guard/router.py) (`POST /twilio/usage-trigger`, `GET /health/cost-guard`), [usage.py](../voice_ai/cost_guard/usage.py), [twiml.py](../voice_ai/cost_guard/twiml.py) (Say and Hangup only) |
| Caller memory | [caller_hash.py](../voice_ai/resilience/caller_hash.py), [memory.py](../voice_ai/resilience/memory.py) |
| Film framing | [framing.py](../voice_ai/persona/framing.py) |
| Expedition facts | [expedition.json](../voice_ai/tools/data/expedition.json), [catalog.py](../voice_ai/tools/catalog.py) |
| Weather worker, Open-Meteo allowlist | [snapshot.py](../voice_ai/worker/snapshot.py) (`assert_public_upstream`) |
| Container start | [start.sh](../scripts/start.sh) and the [Dockerfile](../Dockerfile): the container starts as root, hands the Render disk at `/var/data` to uid 10001, drops to that user, then runs the weather worker every six hours beside `uvicorn` |

### What is switched on

State in [render.yaml](../render.yaml) at this commit.

| Feature | Deployed state | Turned on by |
|---|---|---|
| Real SMS | `create_captain_app` calls `sms_sender_from_env`. `TwilioSmsSender` posts to the Messages API when `TWILIO_ACCOUNT_SID`, `TWILIO_PHONE_NUMBER`, and either `TWILIO_AUTH_TOKEN` or both API key parts are set. Otherwise `MockSmsSender` records the page in memory and opens no connection. The default `CaptainOrchestrator()` and the isolated demo captain stay on the mock even when those settings are set. The sender does not read the balance. The POST is queued whenever the served app has the credentials. No real SMS is sent until the free Twilio credits are on the account | `render.yaml` does not cut this path. The five credential keys are `sync: false`. `TWILIO_SMS_DAILY_CAP` is `50`. The blueprint does turn off `WEBRTC_ENABLED`, `VOICE_AI_ENABLE_DEMO_UI`, and `autoDeployTrigger` |
| Browser calling | Off | `WEBRTC_ENABLED`, `WEBRTC_ALLOWED_ORIGINS`, `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY`, `TWILIO_TWIML_APP_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET` |
| AI providers: Microsoft Azure, then Nebius | On. The values are set in the Render dashboard, not in the file | `LLM_CHAIN`, with `AZURE_API_KEY` and `NEBIUS_API_KEY` |
| `/demo` judge page | Off | `VOICE_AI_ENABLE_DEMO_UI` |
| Webhook signatures | On | `/twiml` always requires a valid signature. `TWILIO_VALIDATE_SIGNATURES` is true for `/ws` |
| Call limits | On | `MAX_CALL_SECONDS` 900, `VOICE_AI_COST_CAP_USD` 20, `KILL_SWITCH` false. `DAILY_CALL_MINUTES_CAP` (default 60) and `MAX_CONCURRENT_CALLS` (default 2) are unset, so the defaults apply |

Limits fixed in code: 3 SMS per call; the daily SMS cap resets at UTC midnight and is 50 when `TWILIO_SMS_DAILY_CAP` is unset or unusable; 5 browser token requests per minute per address; a 3 s first-token timeout per model; a model is skipped for 60 s after 3 consecutive failures. A browser call has no SMS and no crew callback, because its caller id is `client:`. A public-link request sends the expedition page. A money refusal sends `/en/` or `/fr/`. The association pages are allowlisted and are not selected by those two paths. The crew ticket does not send an SMS.

### Offline checks

- `python -m pytest`: the full suite.
- `python -m voice_ai.eval`: the W6 scorecard. It exits non-zero if a critical row fails. Provider `fake`, zero network calls. It passes on this commit.
- `python -m voice_ai.harness`: the same beats as text, without a phone.
- `/demo` (`voice_ai.demo_ui`, off by default) runs five beats on an isolated fake-model Captain: "Captain speaking" and a film chapter; barge-in on weather and a stopover; the EN to FR switch; the payment refusal plus a mock SMS; a crew handoff with the anti-fraud guard.

### Live gates

- Q1 Twilio, a signed Conversation Relay call on the deployed host: `[PENDING LIVE DEMO]`
- Q2 film, that call playing a chapter framed as the 2026 virtual simulation: `[PENDING LIVE DEMO]`
- Q3 ElevenLabs, that call spoken with the v4 voice profile, including whether `utteranceUntilInterrupt` matches the played audio: `[PENDING LIVE DEMO]`
- SMS delivered to a handset through `TwilioSmsSender`: `[PENDING LIVE DEMO]`. No real SMS is sent until the free Twilio credits are on the account. The sender does not read that balance.
- Browser call through `/call` on the deployed host: `[PENDING LIVE DEMO]`

Q4, the public judge number and the Devpost phone field, stays closed until Q1, Q2 and Q3 are recorded. No live production payment exists on this project, and the cutover does not add one. The release merge into `main` waits until `dev/voice-ai` holds the submitted commit. The order is in [MERGE-AND-RELEASE-RUNBOOK.md](MERGE-AND-RELEASE-RUNBOOK.md).

### Eight-week plan, status at this commit

| Week | Intent | Status |
|---|---|---|
| W1 | Bootstrap, vendored guard, package skeleton | Done |
| W2 | Conversation Relay, one English sentence on a real call | Code done; real call is Q1 `[PENDING LIVE DEMO]` |
| W3 | Barge-in, `en-US` and `fr-FR`, number guard before audio | Done and covered offline; live prefix fidelity is Q3 |
| W4 | Chapter cursor and the four snapshot files | Done; weather worker runs every six hours, started by `scripts/start.sh` |
| W5 | Browser follows the narration cursor | `/events` stream done; no map page in this repository |
| W6 | Evaluation grid, SMS link, crew handoff | Scorecard passes. `TwilioSmsSender` and `MockSmsSender` are both in the code. `render.yaml` does not cut the Twilio sender: its credential keys are `sync: false` and the daily cap is `50`. The crew handoff is a callback email, sent after a clear yes once its settings are in place. No real SMS is sent until the free Twilio credits are on the account |
| W7 | One orchestrator, freeze on 17 January 2027 | `voice_ai.orchestrator` serves phone and browser; defect fixes only after the freeze |
| W8 | Devpost text, video of at most 3:00, judge phone line | This draft; video and public number wait on Q1 to Q3; upload target 24 January 2027 |
