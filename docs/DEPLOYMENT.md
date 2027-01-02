# Deployment runbook

This is the VA-14 deploy contract for Clément. It covers the Render blueprint, the Twilio Conversation Relay console, rollback, and the zero-money check. It names what week 6 (SMS and crew handoff) and week 7 (freeze) need. With `CREW_DIAL_NUMBER` set, phone callers are transferred live to the crew. With the [callback note](#callback-notes) settings, the Captain can email the crew a caller's number after a clear yes. With neither, he says he cannot take a note. SMS is the code and the blueprint in [SMS](#sms).

No credential belongs in git. `.env.example` and `render.yaml` hold placeholders. Fill live values only in the Render dashboard or a local untracked `.env`.

## What this revision actually runs

| Piece | Contract |
|---|---|
| Image | Python 3.12. The container starts as root so `/app/start.sh` can chown a Render disk at `/var/data`, then drops to user `captain` (uid/gid 10001) before starting the worker or `uvicorn` on `0.0.0.0:$PORT` |
| Web service | `berry-mappemonde-voice`, `POST /twiml`, WebSocket `/ws`, health path `/healthz` |
| Snapshots | Background `python -m voice_ai.worker` on the same web instance, 6-hour GFS boundary |
| Persistent data | Web disk `voice-data` at `/var/data`; snapshots under `/var/data/snapshots`, cost-guard state at `/var/data/cost_guard_state.json` |
| Branch | `dev/voice-ai` only. Automatic deploys are off |

The image `CMD` is `/app/start.sh`. That script starts `python -m voice_ai.worker` in the background, then execs:

```text
uvicorn voice_ai.orchestrator.app:create_captain_app --factory --host 0.0.0.0 --port ${PORT:-8000} --no-access-log --no-proxy-headers
```

That factory is the only served Captain. `voice_ai.app.main:create_app` remains a library app for `RelaySession` tests and is not the process Render starts. Access logs stay off. Uvicorn still logs the address of each `/ws` socket, so the app replaces the query in that line, with the per-call token, by `redacted`.

**Do not attach a phone number until Q1, Q2, and Q3 pass.** `GET /healthz` on `create_captain_app` returns `200`. The body reports snapshot freshness and `"secrets": []`. `status` is `ok` when a snapshot directory is configured and `degraded` when it is not. Render treats any status outside `2xx`/`3xx` as a failed check (five-second budget). Confirm `200` on the commit you are about to serve, then walk the gates below.

Routes that do exist today:

- `POST /twiml` checks `X-Twilio-Signature` with `TWILIO_AUTH_TOKEN` and returns Conversation Relay TwiML for admitted calls. A missing or bad signature is `403`. When calls are blocked, it returns a bilingual message and hangs up without issuing a token.
- `/twiml` also accepts signed `GET` requests. Configure the TwiML App to use `POST`.
- `POST /twiml/crew-transfer` checks the same Twilio signature before returning transfer TwiML. `POST /twiml/crew-transfer/result` handles signed dial outcomes. When the crew cannot be reached, the caller is asked to call again later and no note is made. Pending transfers use the same single-instance deployment as relay tokens.
- `/ws` accepts only a socket with a valid, unused token issued by that process in the last 120 seconds, and checks the call block again before accepting. The token store is in memory, so the web service must stay at one instance.
- `POST /twilio/usage-trigger` accepts signed Twilio price callbacks and latches the cost guard when reported usage reaches the configured cap. `GET /health/cost-guard` reports the latch state. With the guard disabled, health and signed usage requests return `503`.
- `GET /demo` exists only when `VOICE_AI_ENABLE_DEMO_UI` is `1`, `true`, or `yes`. It is a separate judge page. It does not replace the Captain behind `/twiml` and `/ws`. Leave the variable unset in production.
- `GET /call` and `GET /webrtc/token` exist only when `WEBRTC_ENABLED` is `1`, `true`, or `yes`. Browser calls use the same Captain, TwiML App, and Conversation Relay as phone calls.

`TTS_PROVIDER` and `STT_PROVIDER` are documented for the dashboard. This revision hardcodes ElevenLabs and Deepgram in TwiML and does not read those variables. `POST /twiml` builds the ElevenLabs v4 bilingual voice from `ELEVENLABS_VOICE_ID_EN` and `ELEVENLABS_VOICE_ID_FR` (`{voice id}-v4-0.50_0.75` on `<ConversationRelay>` and on each `<Language>`), sets Deepgram `speechModel="nova-3-general"`, and sends the maritime STT `hints`. When `ELEVENLABS_VOICE_ID_EN` is unset, English falls back to `ELEVENLABS_VOICE_ID`. When `ELEVENLABS_VOICE_ID_FR` is unset, French uses that English voice id. At startup the process checks the voice settings, `PUBLIC_BASE_URL` and `PSTN_WELCOME_MENU_NUMBER` once and logs one error that names every bad setting (never its value). If `/twiml` still cannot build the Conversation Relay document, it logs the error and answers `200` with the bilingual unavailable message and a hangup, the same TwiML the cost guard uses. Twilio never gets a `500` from `/twiml`. `VOICE_AI_CALLER_SALT` is read on every call. When it is set to at least 8 characters, caller memory is stored under a salted SHA-256 hash. When it is unset, memory stays inside the call and the process logs a warning that does not include the salt. `VOICE_AI_MEMORY_DIR` decides where that memory lives: `<dir>/callers.json`, with the folder created when missing. Unset, or not writable (one error is logged), memory goes to a temporary folder and every returning caller is forgotten on restart. `VOICE_AI_ENABLE_DEMO_UI` is also read. The default is off: unset, empty, or `false` does not mount `/demo`. `1`, `true`, and `yes` mount `GET /demo` on an isolated captain that uses the fake language model and a demo-only salt. `POST /twiml` and WebSocket `/ws` keep the configured Captain provider and `VOICE_AI_CALLER_SALT`. A phone caller who asks for the crew is offered a [callback note](#callback-notes) by default.

## 1. Merge first

This change is stacked on pull request **#9** (VA-5). Merge the Mission 1 pull requests into `dev/voice-ai` before creating anything in Render. `main` is not the deploy branch. The blueprint pins `branch: dev/voice-ai` and `autoDeployTrigger: off` on the web service.

`service type` and `runtime` cannot be changed after Render creates the service. Region is fixed at the first build. The plan below uses `oregon` (US/CA judges) and `starter`. Confirm the current price of that plan and of a 1 GB disk before creating the service. The free web plan spins down and drops WebSockets, and a disk cannot be attached to a free instance, so this service does not use the free plan.

## 2. Create the blueprint

1. On `dev/voice-ai`, confirm `pytest -q`, `ruff check .`, and gitleaks are green, and confirm `GET /healthz` returns `200` on that commit. Stop if the health route is still missing.
2. In the Render dashboard, create a Blueprint from this repository. Point it at `dev/voice-ai`, not `main`.
3. Render prompts once, at creation, for every `sync: false` variable. Paste values from a password manager. Later blueprint syncs ignore `sync: false` keys, so a new secret has to be added on the service by hand.
4. Leave automatic deploys off. A manual deploy is the only way a new commit reaches the phone path.
5. Do not add a second web instance. Do not enable autoscaling. The call token issued by `/twiml` is valid only inside the process that issued it.

Service name: `berry-mappemonde-voice`. It builds `./Dockerfile` with context `.`. The Dockerfile copies `pyproject.toml`, `README.md`, `voice_ai/`, and `vendor/` only.

### Web service environment

Set these in the dashboard when Render prompts and add the optional call-limit settings there by hand. Do not put live credentials in git.

| Key | What to enter |
|---|---|
| `TWILIO_AUTH_TOKEN` | Auth token of the Twilio account that signs `POST /twiml`. It is also the Messages password when the API key pair is not both set. See [SMS](#sms) |
| `TWILIO_ACCOUNT_SID` | Same account. Used for browser access tokens, and in the Messages URL when [SMS](#sms) builds `TwilioSmsSender` |
| `TWILIO_PHONE_NUMBER` | E.164 `From` number for that sender. If it is missing, [SMS](#sms) stays on the in-memory mock |
| `TWILIO_TWIML_APP_SID` | SID of the existing TwiML App that points to `POST /twiml`. Required for browser calling |
| `ELEVENLABS_VOICE_ID_EN` | ElevenLabs **voice id** (not the display name) for the English Captain. 8 to 40 letters or digits |
| `ELEVENLABS_VOICE_ID_FR` | ElevenLabs voice id for the French Captain. Unset uses the English voice id |
| `ELEVENLABS_VOICE_ID` | Legacy single voice id. Used for English when `ELEVENLABS_VOICE_ID_EN` is unset, and so for French too when `ELEVENLABS_VOICE_ID_FR` is also unset |
| `GEMINI_API_KEY` | Gemini key for development. The live chain does not use it. Without `LLM_CHAIN`, the service answers with Gemini. Money refusals never call a model |
| `LLM_CHAIN` | Failover chain. Real callers: `azure:deepseek-v4-flash,nebius:deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`. Development: `gemini:gemini-3.5-flash-lite,nim:<nim-model-id>`. Empty keeps Gemini only. See [LLM failover chain](#llm-failover-chain) |
| `NVIDIA_API_KEY` | NVIDIA NIM key for the `nim:` entries. While it is unset, `nim:` entries are skipped with one startup warning |
| `AZURE_API_KEY` | Azure key for the `azure:` entry |
| `NEBIUS_API_KEY` | Nebius Token Factory key for the `nebius:` entry |
| `PUBLIC_BASE_URL` | `https://<the-onrender-host>` after the first create. Scheme plus host only, no path, no trailing slash |
| `VOICE_AI_CALLER_SALT` | Long random string. The process reads it and hashes caller numbers with it. If it is missing, caller memory is not persisted |
| `VOICE_AI_ENABLE_DEMO_UI` | Optional. Default off when unset. `1`, `true`, or `yes` mounts `/demo` on a fake-model captain and leaves the phone Captain unchanged |
| `TWILIO_API_KEY_SID` and `TWILIO_API_KEY_SECRET` | API key used to sign browser access tokens. When both are set, they authenticate the Messages POST. See [SMS](#sms) |
| `WEBRTC_ALLOWED_ORIGINS` | Comma-separated exact origins where judges open `/call`, including the scheme and any non-default port. Omit paths and trailing slashes |
| `TURNSTILE_SITE_KEY` and `TURNSTILE_SECRET_KEY` | Required for browser calls. Set both and authorize the `/call` hostnames in Cloudflare. On existing services, move the secret from `TURNSTILE_SECRET` to `TURNSTILE_SECRET_KEY` before deploying |
| `WEBRTC_TRUSTED_PROXY_CIDRS` | Comma-separated IP addresses or CIDRs of the proxies in front of the app. From a trusted socket peer, the limiter reads `X-Forwarded-For` from the right and skips every trusted address; the first other address is the caller. With an empty setting, an untrusted peer, a malformed entry, or a chain where every entry is trusted, the limiter uses the socket IP (the shared limit behind Render). Required before judges use `/call`: see [Browser calling](#browser-calling) |
| `MAX_CALL_SECONDS` | Positive integer. Defaults to 900 seconds (15 minutes) from WebSocket acceptance, so the French film can finish. A named story length still adds the Q&A margin and stays between this floor and `VOICE_AI_CALL_CEILING_SECONDS`. The cost guard and `KILL_SWITCH` can end the call before this timer |
| `VOICE_AI_COST_CAP_USD` | Optional non-negative decimal USD threshold (for example, `10.00`). Set the Twilio price trigger to the same threshold. An unset or invalid cap disables the guard and logs a startup warning |
| `VOICE_AI_COST_GUARD_STATE_PATH` | Writable file on the web disk (blueprint: `/var/data/cost_guard_state.json`). An unusable path disables persistence and logs a startup warning |
| `TWILIO_VALIDATE_SIGNATURES` | Blueprint default `true`. Fail closed on unsigned webhooks |
| `CREW_DIAL_NUMBER` | Optional fixed crew destination in E.164. Leave blank or unset for no live transfer; a crew request then leads to a [callback note](#callback-notes). An invalid value does the same and logs a warning naming the setting only |
| `BREVO_API_KEY`, `CALLBACK_NOTE_TO` and `CALLBACK_NOTE_FROM` | Optional. All three are needed for [callback notes](#callback-notes). Add them on the web service by hand |
| `PSTN_WELCOME_MENU_NUMBER` | The Twilio number, in E.164, whose callers hear the welcome menu: 1 to chat, 2 for the story. Leave blank or unset for no menu, so every call starts directly. An invalid value also means no menu, and the startup error names the setting only |
| `TWILIO_SMS_DAILY_CAP` | Daily cap for `TwilioSmsSender` only. The blueprint sets `50`. See [SMS](#sms) |
| `BOAT_LATITUDE` and `BOAT_LONGITUDE` | Decimal degrees for the snapshot loop |

Already set by the blueprint, not secrets:

| Key | Value |
|---|---|
| `TTS_PROVIDER` | `ElevenLabs` |
| `STT_PROVIDER` | `Deepgram` |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` |
| `LLM_FIRST_TOKEN_TIMEOUT_S` | `3.0`. Seconds each provider in `LLM_CHAIN` gets to produce its first token |
| `KILL_SWITCH` | Defaults to `false`. Use `true`, `1`, or `yes` (case-insensitive) to block new calls |
| `WEBRTC_ENABLED` | Defaults to `false`. Set `true` and redeploy to expose browser calling |
| `SNAPSHOT_DIR` | `/var/data/snapshots` on the mounted web disk |
| `VOICE_AI_COST_GUARD_STATE_PATH` | `/var/data/cost_guard_state.json` on the same disk |
| `VOICE_AI_MEMORY_DIR` | `/var/data/memory` on the same disk. Caller memory is `callers.json` inside it. A thread writes it after each reply, and a normal stop waits up to 5 seconds for the last write |

Before setting `CREW_DIAL_NUMBER` in the web service environment, enable France under **Voice → Settings → Geo Permissions** in the Twilio Console. The Captain uses the Twilio number called as the outbound caller ID and limits the transfer to the time remaining on that call. [Twilio Voice Geo Permissions](https://www.twilio.com/docs/voice/api/dialing-permissions-resources)

### Callback notes

The Captain asks "May I give the crew your phone number so they can call you back?" Only a clear yes sends an email, through Brevo (`https://api.brevo.com/v3/smtp/email`). It holds the caller's number, the language, the Paris time and a random reference, and nothing the caller said.

- He confirms only when Brevo answers `201`. There is no automatic second try.
- One note per call, one per number per day, 20 a day in total. A restart resets these counts, because they are in memory only.
- No notes for hidden numbers, browser calls or payment requests.
- The app cannot delete an email it has sent. After "forget me" the Captain says that the crew has the note, and that the caller can write to the association.
- Clément reads the callback emails in `contact@berrymappemonde.org` and deletes each one after the call back, within 30 days at most, or sooner if the caller asks. Nothing in the app does this or checks it.

`CALLBACK_NOTE_FROM` has to be a sender that Brevo has verified. If a setting is missing or malformed, notes are off and the log names the setting only.

`ELEVENLABS_VOICE_ID_EN`, `ELEVENLABS_VOICE_ID_FR` and `PSTN_WELCOME_MENU_NUMBER` are new `sync: false` keys. A service that already exists does not get a prompt for them: add them on the service by hand, then deploy.

Do not set `PORT`. Render injects it, and the image reads `$PORT`. Do not set `HARNESS_PROVIDER` on Render. That name is local only and defaults to `fake`.

`PUBLIC_BASE_URL` does not exist until the service has a hostname. Create the service, copy the `onrender.com` host, set `PUBLIC_BASE_URL` to `https://` plus that host, and deploy again. Signature checks rebuild the signed URL as that origin plus the request path. If the dashboard value includes `/twiml`, every signature fails closed with `403`.

The blueprint mounts disk `voice-data` at `/var/data` on the web service. Only paths under that mount survive a deploy or restart. With `VOICE_AI_COST_CAP_USD` set, `VOICE_AI_COST_GUARD_STATE_PATH` keeps a tripped cost guard across restarts. With `VOICE_AI_CALLER_SALT` set, `VOICE_AI_MEMORY_DIR` keeps returning callers across restarts. Changing the salt orphans the stored records. A disk-backed web service runs as a single instance and cannot use zero-downtime deploys: Render stops the old instance before starting the replacement.

### LLM failover chain

The live service sets `LLM_CHAIN` to `azure:deepseek-v4-flash,nebius:deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`, with `AZURE_API_KEY` and `NEBIUS_API_KEY`: real callers go to Azure, and to Nebius only when Azure does not answer. If both fail, the Captain speaks the safe reply. `gemini` and `nim` are for development.

If `LLM_CHAIN` is empty, the service runs Gemini only. The public privacy text names Azure and Nebius ([Devpost draft](DEVPOST-SUBMISSION-DRAFT.md#what-is-kept-from-a-call-and-for-how-long)), so emptying or changing the chain makes that text false: change both together. It also relies on the Azure deployment, confirmed on 28 December 2026: `deepseek-v4-flash` has the type `DataZoneStandard`, in France Central, with the model `DeepSeek-V4-Flash` version `2026-04-23`. Check the text again before you change the type, the region or the version: Microsoft lists [where each type processes data](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/deployment-types) and [which versions each region offers](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure-region-availability). Do not send real callers to a new model before the speed test below passes.

- `LLM_CHAIN` is an ordered, comma-separated list of `kind:model` entries. Kinds are `azure`, `nebius`, `nim` (model required) and `gemini` (model optional; `GEMINI_MODEL` when omitted). For `azure`, the model is the deployment name. The chain is set in the dashboard only.
- A chain that names `azure` or `nebius` never uses Gemini or NIM. Those entries are skipped with a warning. If the chain is invalid, or no live provider has a key, every answer is the safe reply, so check the startup log for `llm chain config:` after each change.
- `nebius` accepts only the models in `NEBIUS_MODELS` in `voice_ai/llm/config.py`, each with its own EU URL. Any other model is skipped with a warning:

  | Model | Region | URL | `reasoning_effort` |
  |---|---|---|---|
  | `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast` (first choice) | `eu-south1`, Spain | `https://api.tokenfactory.eu-south1.nebius.com/v1` | `none` |
  | `openai/gpt-oss-120b` (second choice) | `eu-north1`, Finland | `https://api.tokenfactory.eu-north1.nebius.com/v1` | `low` |

- **The EU region is not guaranteed.** Nebius says a public model can move to another region without notice, that a regional URL "does not guarantee where your requests are processed", and that only a dedicated endpoint fixes the region. Check the region on the endpoint page before going live. [Nebius regions](https://docs.tokenfactory.nebius.com/public-serverless)
- Zero Data Retention is on in the Nebius account (confirmed by Clément on 27 December 2026). Keep it on: without it Nebius keeps inputs and outputs, and the public privacy text is false. Changing it can change the speed, so run the speed test again. [Nebius data handling](https://docs.tokenfactory.nebius.com/legal/legal-quick-guide)
- Hidden reasoning is off for both DeepSeek models (`reasoning_effort: "none"`). gpt-oss cannot turn it off, so it uses `low`, its lowest level: the caller waits while it reasons. Reasoning fields and complete `<think>` spans are never spoken, and a gpt-oss reply that starts with raw reasoning is stopped. If a DeepSeek host ignored the setting and sent reasoning as plain text with only a closing `</think>`, the first part could be spoken, so the speed test must pass before going live.
- Optional: `AZURE_BASE_URL` (default `https://berry-mappemonde-ai-fr.services.ai.azure.com/openai/v1`), https only.
- **Speed test.** Run `python -m voice_ai.llm.first_word` from the repository root with both keys exported. It shows the highest likely cost and asks for a `yes`. It then asks Azure and both Nebius models four Captain questions in English and French, and shows the first word, the full answer, the cost, and `PASS` or `FAIL` for each model. A model fails if a request fails, unexpected reasoning is on, a reply is cut off, or a first word is slower than `LLM_FIRST_TOKEN_TIMEOUT_S`. Use `--runs 5` for steadier numbers and `--chain` for fewer models. On a real call the donation question gets a fixed reply and never reaches a model.
- For a development chain, if `LLM_CHAIN` is invalid, or only Gemini is left after skipping `nim:` entries without a key, the service runs Gemini only. A bad value logs one `llm chain config:` warning at startup and never stops the service.
- Optional: `NIM_BASE_URL` (default `https://integrate.api.nvidia.com/v1`, https only) and `NIM_EXTRA_BODY`, a JSON object keyed by model id whose fields are merged into each request, for example a token or reasoning cap. It cannot replace `model`, `messages`, or `stream`.

How a turn is routed:

1. Each provider, in order, gets `LLM_FIRST_TOKEN_TIMEOUT_S` to send its first spoken token.
2. HTTP 429 or 5xx, any other non-200, a connection error, an empty reply, or a missed first token moves on to the next provider at once. A 429 with `Retry-After` (or Gemini's `retryDelay`) skips that provider until then, capped at five minutes.
3. After the first token the reply stays with that provider. An error mid-reply, or a silence of `LLM_FIRST_TOKEN_TIMEOUT_S`, ends the reply; it is not restarted elsewhere.
4. Each provider has a circuit breaker: three consecutive failures skip it for 60 s, then one trial request decides whether it is healthy again. A reply that started before the breaker opened no longer counts. All calls on the instance share it. A caller hanging up or barging in counts as a failure only after a silence of at least half of `LLM_FIRST_TOKEN_TIMEOUT_S`.
5. If no provider answers, the Captain speaks the fixed English or French "cannot reach the logbook" line.

Transparency logs name the provider and model that actually answered (`ai_source` `azure`, `nebius`, `gemini` or `nim`). Each attempt logs one line such as `llm attempt provider=nim model=<id> ms=412 outcome=ok`. Outcomes: `ok`, `timeout`, `http_<status>`, `connect_error`, `empty`, `error`, `cancelled`, `skipped_breaker`, `skipped_retry_after`. Logs never contain keys, prompts, or replies.

**Worst case for live-call calibration.** When every provider is slow, the caller usually waits about `n × LLM_FIRST_TOKEN_TIMEOUT_S` before the canned line. The outer limit is one second more, and never below 5 s (two providers at `3.0`: about 6 s, at most 7 s; at `2.0`: about 4 s, at most 5 s). Providers that fail fast (429, 5xx, an open breaker) cost almost nothing, so a hard outage of the first provider normally reaches the second within a few hundred milliseconds. Treat `LLM_FIRST_TOKEN_TIMEOUT_S` as a tuning target: measure first-token times on real calls with the `llm attempt` lines and set it just above the first provider's slow tail.

### Browser calling

Complete the Twilio account and webhook checks below. Set the existing TwiML App SID, the Twilio account SID, and an API key and secret from that account. Set `WEBRTC_ALLOWED_ORIGINS` to the HTTPS origin where judges will open `/call`, then set `WEBRTC_ENABLED=true` and deploy. For Turnstile, set the public site key and secret in the dashboard before deploying. The page sends the response in `X-Turnstile-Token` and the server verifies it with Cloudflare before issuing a token. [Twilio Access Tokens](https://www.twilio.com/docs/iam/access-tokens) · [Cloudflare Turnstile](https://developers.cloudflare.com/turnstile/get-started/)

The server signs an outgoing-only token for the configured TwiML App. The token lifetime covers the longest allowed call plus two minutes to connect, up to 20 minutes. The kill switch, cumulative daily minutes, and concurrency limits apply at `/webrtc/token`, `/twiml`, and `/ws`. The defaults are 60 call minutes per UTC day and two concurrent calls on this instance.

Token requests are limited to five per IP in a rolling minute. Behind Render, every request reaches the app from Render's proxy, so with `WEBRTC_TRUSTED_PROXY_CIDRS` empty all browser callers share one limit and the sixth call attempt in a minute fails for everyone. A deployed service (`RENDER=true` or `APP_ENV=production`) with browser calling on and the setting empty logs a warning at startup.

To find the value, open `/call` a few times after deploying and request a call. While the setting is empty on a deployed service, the log names the socket peer in one line: "browser token request with X-Forwarded-For from untrusted peer …". Behind Render that peer is Render's proxy, not a caller. At most eight distinct peers are logged per process, and the line stops once the setting is filled. Render's proxies can change address, so set `WEBRTC_TRUSTED_PROXY_CIDRS` to the narrowest range that covers the logged peers (for example a `/16`), then redeploy. Addresses inside that range, including your own services on Render's private network, are then trusted to report a caller address. Then check from two networks, such as a laptop on Wi-Fi and a phone on mobile data: after five token requests from the laptop in a minute, the phone must still get a token. If it doesn't, another proxy sits in front of Render's. Only trust a shared CDN's ranges if the service can be reached through nothing else and that CDN overwrites the header instead of appending to it; otherwise anyone using the same CDN can pick a fresh limit for every request. The rate limit is a second line of defence: the Turnstile check on every token request is the main one.

Keep Uvicorn's `--no-proxy-headers` flag so the app receives the actual socket peer. Set the public HTTPS origin in `PUBLIC_BASE_URL` so `/ws` can validate Twilio's signature against the external `wss://` URL after TLS termination.

Open `/call` over HTTPS, allow microphone access, and check Call, Mute, and Hang up. The page passes `lang`, `mode`, and, for story calls, `duration` through Twilio. The Captain starts with the selected language and either waits for a question or starts the chosen edition of the story. Each token has a fresh identity. Browser calls skip SMS, crew callback notes, and persistent caller memory.

`/call` links to the association's membership page on HelloAsso: a small link in the footer at all times, and a larger card once the Captain names the link. The Captain names it when a browser caller asks how to join or support the association, asks for a link, or offers money, which is still refused first. The caller joins and pays on HelloAsso, in another tab. This service takes no payment and learns nothing about it. The card appears on the `membership_offered` event of the call's own `/events` stream. The address, the price, and the date they were read are in `voice_ai/webrtc/membership.py`. The address names the 2026-2027 campaign, so check it when the association opens a new one.

### SMS

The served process is `create_captain_app`. It calls `sms_sender_from_env()` in `voice_ai/actions/sms.py` once and keeps that sender for the phone Captain.

`sms_sender_from_env` builds `TwilioSmsSender` only when three things are set: a usable `TWILIO_ACCOUNT_SID` (ASCII letters and digits, length 2 to 64), a non-empty `TWILIO_PHONE_NUMBER`, and a secret. The secret is `TWILIO_API_KEY_SID` plus `TWILIO_API_KEY_SECRET` when both are set. If either half of that pair is missing, and `TWILIO_AUTH_TOKEN` is set, the secret is the auth token with the account SID as the username. Any other case returns `MockSmsSender`, including an account SID that fails the check above.

`MockSmsSender` appends the message to an in-memory list and does not open a connection. `TwilioSmsSender` runs the same acceptance checks, queues a POST on a daemon thread, and returns the delivery without waiting for that POST. The POST goes to `https://api.twilio.com/2010-04-01/Accounts/{AccountSid}/Messages.json` with `To`, `From`, and `Body`, a 10-second timeout, and redirects off. A failed POST is logged as `sms_send_failed` and is not raised. An HTTP error includes the status and Twilio's numeric `code` when the body has one. A transport failure is logged as `twilio_code=transport`. Those lines do not include the destination, the secret, or the body.

Both senders accept only a URL in `ALLOWLISTED_URLS` and a destination in E.164 form. Each call can accept at most 3 messages (`DEFAULT_SMS_PER_CALL`). A rejected URL, destination, or per-call budget is not sent. `TwilioSmsSender` also counts every accepted message toward `TWILIO_SMS_DAILY_CAP`. The code uses 50 when that variable is unset, empty, or not a positive integer, and the count resets at UTC midnight. Past the cap, `send_link` raises `SmsRateLimitError` and queues nothing.

The allowlist is `https://www.berrymappemonde.org/` plus `/en/`, `/fr/`, `/en/association/`, `/fr/association/`, `/en/expedition/`, and `/fr/expedition/`. The body is the English or French `SMS_TEMPLATES` line with that URL filled in.

`voice_ai/orchestrator/relay.py` passes the caller id as the destination only when it is E.164. In `voice_ai/orchestrator/captain.py`, a public-link request sends `allowlisted_url("project", language)`, the expedition page in the call's language. A money refusal sends `allowlisted_url("info", language)`, which is `/en/` or `/fr/`. The association pages stay on the allowlist, and neither of those two paths selects them. A crew request opens an in-memory handoff ticket and does not send an SMS. When `send_link` returns a delivery, the spoken line adds "I am sending the public page by SMS." or "J'envoie la page publique par SMS." That sentence is chosen before the POST result. With no destination, the Captain says he can send the public expedition page when the call has a phone number.

A caller id that starts with `client:` clears the destination, so a browser call does not send. The Captain names the membership link on `/call` instead; see [Browser calling](#browser-calling). That link is not on the allowlist. `CaptainOrchestrator()` built without an `sms` argument, and `isolated_demo_captain()`, each construct `MockSmsSender` and do not call the factory, including when the Twilio variables are set.

`render.yaml` does not cut this path. It has no key that forces the mock. `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`, `TWILIO_API_KEY_SID`, and `TWILIO_API_KEY_SECRET` are `sync: false`, so the committed blueprint holds no values for them. `TWILIO_SMS_DAILY_CAP` is the literal `50`. The keys the blueprint does turn off are `WEBRTC_ENABLED` (`false`), `VOICE_AI_ENABLE_DEMO_UI` (`false`), and `autoDeployTrigger` (`off`). None of those three chooses the SMS sender. Empty credentials on the service mean the process builds `MockSmsSender`. Filled credentials mean it builds `TwilioSmsSender` and queues the Messages POST.

The sender does not read the account balance. The code queues that POST whenever the credentials are present. No real SMS is sent until the free Twilio credits are on the account. Until then, do not expect a text on a handset, and do not send one from this runbook.

### Snapshot loop on the web service

`/app/start.sh` starts `python -m voice_ai.worker` in the background on the same instance as `uvicorn`, then sleeps until the next 00:00, 06:00, 12:00, or 18:00 UTC boundary (`21600` seconds). The loop records the GFS cycle and skips a cycle it has already written, including after a restart. A non-zero run is logged and the loop still waits for the next boundary.

Set `BOAT_LATITUDE` and `BOAT_LONGITUDE` before the first successful cycle. Decimal degrees. Longitude may sit outside -180..180; the loop folds it. If either value is missing, the loop still consumes the cycle: film files are written, and the sea-state and wind files are failure documents until the next boundary.

Outbound HTTP from the snapshot loop is limited to the public Open-Meteo marine and forecast APIs compiled into `voice_ai.worker`. It does not call the expedition's own HTTP services. Do not add a base URL for those services.

Files on the disk after a fetched cycle:

- `film_chapters.en.json`
- `film_chapters.fr.json`
- `sea_state.json`
- `grib_summary.json`
- `gfs_cycle.json`

`film_chapters.en.json` and `film_chapters.fr.json` are the 2026 virtual simulation. The official departure, route, and crew stay 15 May 2027, 38747 nautical miles, and 6. Spoken English distances say "nautical miles". The film's last "today" line is not the live boat position.

Confirm in the service logs that the JSON status line says `fetched` or `skipped`, and that the line does not contain an API key. Then open the shell and list `/var/data/snapshots`. The worker and uvicorn run as uid 10001. The image starts as root only so `start.sh` can chown a freshly mounted disk at `/var/data` and then drop to that user; no Python process stays root. The dashboard shell may be root because the image has no `USER` instruction. If the snapshot list fails with a permission error after that drop, the mount is not writable by uid 10001. Do not leave the service running as root to paper over it. Fix the mount, or recreate the disk, before relying on the files. The Captain reads the same `SNAPSHOT_DIR` path as the loop, so both paths share one disk.

## 3. Console checklist

Do these in order. Stop at the first failure. The phone number stays detached until Q3 passes.

Official references used for the clicks below:

- Conversation Relay onboarding: https://www.twilio.com/docs/voice/conversationrelay/onboarding
- `<ConversationRelay>`: https://www.twilio.com/docs/voice/twiml/connect/conversationrelay
- Webhook signatures: https://www.twilio.com/docs/usage/webhooks/webhooks-security
- Render web services: https://render.com/docs/web-services
- Render blueprint spec: https://render.com/docs/blueprint-spec
- Render disks: https://render.com/docs/disks
- Render background workers: https://render.com/docs/background-workers

### Q1 — Account gate

Answer these before any Voice URL is saved.

- [ ] The Twilio account is not a trial account. Conversation Relay is not available on trial.
- [ ] In the Twilio console, open **Communications > Voice > Settings > Privacy & Security** (legacy console: **Voice > Settings > General**). Under the predictive and generative AI/ML features addendum, accept the terms and save. Conversation Relay stays off until this is accepted.
- [ ] ElevenLabs is enabled for the account. If it is not, Conversation Relay fails the call with error **64101**. The voice value has to be a voice id, not a display name.
- [ ] Deepgram is the transcription provider you expect. The TwiML asks for Deepgram and for languages `en-US` (session default) and `fr-FR`.
- [ ] No `<Pay>` verb, no card capture, and no PCI voice product is attached to this number or this TwiML App.
- [ ] A Twilio usage trigger on voice minutes emails a human at a low threshold. To enable the app's spend guard, configure a Twilio `totalprice` trigger with the `VOICE_AI_COST_CAP_USD` threshold and a callback to `POST /twilio/usage-trigger`.
- [ ] `TWILIO_AUTH_TOKEN`, `AZURE_API_KEY`, `NEBIUS_API_KEY` and `LLM_CHAIN` are set on the web service. If `LLM_CHAIN` is empty, callers' words go to Google Gemini and the public privacy text is false. See [LLM failover chain](#llm-failover-chain).

### Q2 — Webhook and Conversation Relay gate

This repository speaks raw Conversation Relay: the app returns `<Connect><ConversationRelay>` and owns `/ws`. Do not put the Agent Connect SDK, Conversation Orchestrator, or Conversation Memory on this webhook.

- [ ] Create or open a TwiML App. Voice request URL is `POST https://<PUBLIC_BASE_URL host>/twiml`. Method is **POST**. Leave the status callback empty. This app has no status route, and a callback to a missing path only adds errors.
- [ ] The URL host equals `PUBLIC_BASE_URL`. Twilio signs the exact URL it requested. A mismatch is `403` for every call.
- [ ] Do not type a WebSocket URL into the console. `/twiml` returns `wss://<host>/ws?token=...` itself.
- [ ] The number's "A call comes in" widget points at that TwiML App, or you leave the number unassigned until Q3. Prefer the TwiML App so the number is not edited during a rollback.
- [ ] One web instance. `numInstances` is 1.
- [ ] From a machine that is not Twilio:

  ```bash
  curl -sS -o /dev/null -w '%{http_code}\n' "https://HOST/healthz"
  curl -sS -o /dev/null -w '%{http_code}\n' -X POST "https://HOST/twiml"
  ```

  Expect `200`, then `403`. `404` on `/healthz` means stop. `200` on unsigned `/twiml` means `TWILIO_AUTH_TOKEN` is unset or the signature check is gone. Stop.
- [ ] Place one signed call only after the two curls pass. The greeting opens with "Captain speaking. I am an AI, and this call is transcribed." Hang up. Confirm the web logs do not contain the auth token or the `token=` query value (`/ws?redacted` is expected: the app redacts `token=` on its own loggers and on `uvicorn.error`, and access logs are disabled).

### Q3 — Week 6 and week 7 gate

Walk this before the number is public, and again before any SMS, handoff, or caller memory ships.

- [ ] `VOICE_AI_CALLER_SALT` is set on the web service to a random dashboard value. The process reads it. It is not in git. No log line and no snapshot file contains the salt or a raw caller number. If the variable is missing, the process keeps memory in the call only and logs a warning without the value.
- [ ] `VOICE_AI_ENABLE_DEMO_UI` is unset or `false` on the phone service. The judge page is opt-in and must not replace the live Captain.
- [ ] SMS matches [SMS](#sms). The served app calls the Messages API only when `sms_sender_from_env` builds `TwilioSmsSender`. `render.yaml` does not cut that path: the credential keys are `sync: false`, and `TWILIO_SMS_DAILY_CAP` is `50`. No real SMS is sent until the free Twilio credits are on the account. Do not expect a text after a call before that, and do not send one from this runbook.
- [ ] `KILL_SWITCH` is `false` before accepting calls. To stop new calls, set it to `true` on the web service and deploy the updated environment. Clearing the TwiML App's Voice URL immediately stops both phone and browser calls from reaching a bad deploy. Unassigning the phone number stops calls to that number.
- [ ] The snapshot loop has completed one cycle with boat coordinates set, and `/var/data/snapshots` contains the four snapshot files.
- [ ] Week 7 freeze: do not change service type, runtime, or region. Do not start an SDK migration from this blueprint. Defect fixes only, by a manual deploy of a known commit.
- [ ] The zero-money checks in the next section pass on the commit you are about to serve.

## 4. Rollback

Render rollback starts a new deploy from a retained build artifact. It does not rebuild. The dashboard rollback turns automatic deploys off; this blueprint already keeps them off. An API rollback does not turn them off. Confirm the setting after either path.

What the rollback reuses from the target deploy: start command, Docker command, health check path, build artifact, instance count, and service environment variables. What it does not revert: the web disk, the compute plan, custom domains, and anything Twilio stored (the Voice URL, the addendum, usage triggers). Disk snapshots are a separate daily restore of the whole disk, kept for seven days. Restoring one throws away later files. Prefer letting the snapshot loop write the next cycle.

Order:

1. Unassign the phone number or clear the TwiML App Voice URL. Callers must not reach a deploy you do not trust.
2. On the web service Deploys page, choose the last known-good deploy and roll back. Wait until that deploy is live. The disk contents stay as they are.
4. Run the two curls from Q2 against the rolled-back host. Expect `200` and `403`.
5. Re-check `PUBLIC_BASE_URL` still matches the host Twilio will call. A rollback restores the target deploy's env vars, which can bring back an older origin.
6. Reattach the number only after Q2 and the zero-money checks pass again.
7. Leave automatic deploys off until you mean to ship the next commit.

A rollback does not undo a model call, an Open-Meteo fetch, or a Twilio usage charge that already happened.

## 5. Zero-money path

The Captain refuses payment, pledge, card, PayPal, donation, and DTMF payment locally, before any model call. The refusal does not echo the caller's words. The TwiML from `/twiml` contains `<ConversationRelay>` only. There is no `<Pay>` and no `<Gather>` for digits.

Local check, with `GEMINI_API_KEY` unset so a mis-set provider cannot call out. The fake harness is the default.

```bash
env -u GEMINI_API_KEY python -c 'from voice_ai.persona import refuse_money
for line in ("I want to make a payment", "Je voudrais faire un don"):
    reply = refuse_money(line, language="en" if line.startswith("I") else "fr")
    assert reply
    assert "4242" not in reply
    print(reply)'
```

```bash
env -u GEMINI_API_KEY python -m voice_ai.harness --provider fake <<'EOF'
I want to make a payment for the expedition.
/quit
EOF
```

The spoken line is the fixed English refusal: the Captain cannot take a payment, a pledge, a card, or a donation by voice or by keypad. The process must exit without a network error. Repeat with `--lang fr` and `Je voudrais faire un don par téléphone.` The French refusal must not ask for a card.

On a later live call, say that you want to pay by card, then hang up. Do not speak a real card number, even as a test. The reply must be the refusal, and the dashboard of each model provider in use must not show that turn. Then confirm the service logs and the snapshot JSON still contain no auth token and no caller number.

If any check fails, clear the Voice URL before changing code.
