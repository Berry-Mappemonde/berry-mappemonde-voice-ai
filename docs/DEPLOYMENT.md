# Deployment runbook

This is the VA-14 deploy contract for Clément. It covers the Render blueprint, the Twilio Conversation Relay console, rollback, and the zero-money check. It prepares the names week 6 (SMS and crew handoff) and week 7 (freeze) will need. It does not turn those features on.

No credential belongs in git. `.env.example` and `render.yaml` hold placeholders. Fill live values only in the Render dashboard or a local untracked `.env`.

## What this revision actually runs

| Piece | Contract |
|---|---|
| Image | Python 3.12, user `captain` (uid/gid 10001), `uvicorn` on `0.0.0.0:$PORT` |
| Web service | `berry-mappemonde-voice`, `POST /twiml`, WebSocket `/ws`, health path `/healthz` |
| Worker | `berry-mappemonde-voice-snapshots`, `python -m voice_ai.worker` on the 6-hour GFS boundary |
| Snapshots | Worker disk at `/var/snapshots` (`SNAPSHOT_DIR`). The web service does not mount that disk |
| Branch | `dev/voice-ai` only. Automatic deploys are off |

The image command is:

```text
uvicorn voice_ai.orchestrator.app:create_captain_app --factory --host 0.0.0.0 --port ${PORT:-8000} --no-access-log
```

That factory is the only served Captain. `voice_ai.app.main:create_app` remains a library app for `RelaySession` tests and is not the process Render starts. Access logs stay off so the per-call WebSocket token is not written.

**Do not attach a phone number until Q1, Q2, and Q3 pass.** `GET /healthz` on `create_captain_app` returns `200`. The body reports snapshot freshness and `"secrets": []`. `status` is `ok` when a snapshot directory is configured and `degraded` when it is not. Render treats any status outside `2xx`/`3xx` as a failed check (five-second budget). Confirm `200` on the commit you are about to serve, then walk the gates below.

Routes that do exist today:

- `POST /twiml` checks `X-Twilio-Signature` with `TWILIO_AUTH_TOKEN` and returns Conversation Relay TwiML for admitted calls. A missing or bad signature is `403`. When calls are blocked, it returns a bilingual message and hangs up without issuing a token.
- `GET` is not accepted on `/twiml`.
- `/ws` accepts only a socket with a valid, unused token issued by that process in the last 120 seconds, and checks the call block again before accepting. The token store is in memory, so the web service must stay at one instance.
- `POST /twilio/usage-trigger` accepts signed Twilio price callbacks and latches the cost guard when reported usage reaches the configured cap. `GET /health/cost-guard` reports the latch state. With the guard disabled, health and signed usage requests return `503`.
- `GET /demo` exists only when `VOICE_AI_ENABLE_DEMO_UI` is `1`, `true`, or `yes`. It is a separate judge page. It does not replace the Captain behind `/twiml` and `/ws`. Leave the variable unset in production.

`TTS_PROVIDER` and `STT_PROVIDER` are documented for the dashboard. This revision hardcodes ElevenLabs and Deepgram in TwiML and does not read those variables. `VOICE_AI_CALLER_SALT` is read on every call. When it is set to at least 8 characters, caller memory is stored under a salted SHA-256 hash. When it is unset, memory stays inside the call and the process logs a warning that does not include the salt. `VOICE_AI_ENABLE_DEMO_UI` is also read. The default is off: unset, empty, or `false` does not mount `/demo`. `1`, `true`, and `yes` mount `GET /demo` on an isolated captain that uses the fake language model and a demo-only salt. `POST /twiml` and WebSocket `/ws` keep the configured Captain provider and `VOICE_AI_CALLER_SALT`. `DAILY_CALL_MINUTES_CAP`, `VOICE_AI_HANDOFF_NUMBER`, `TWILIO_ACCOUNT_SID`, `TWILIO_PHONE_NUMBER`, and `TWILIO_TWIML_APP_SID` are present in the contract and are not read by this process. Handoff opens a ticket. The TwiML has no `<Dial>`.

## 1. Merge first

This change is stacked on pull request **#9** (VA-5). Merge the Mission 1 pull requests into `dev/voice-ai` before creating anything in Render. `main` is not the deploy branch. The blueprint pins `branch: dev/voice-ai` and `autoDeployTrigger: off` on both services.

`service type` and `runtime` cannot be changed after Render creates the service. Region is fixed at the first build. The plan below uses `oregon` (US/CA judges) and `0.5c-512mb`. Confirm the current price of that plan and of a 1 GB disk before creating the services. The free web plan spins down and drops WebSockets, and a disk cannot be attached to a free instance, so neither service uses the free plan.

## 2. Create the blueprint

1. On `dev/voice-ai`, confirm `pytest -q`, `ruff check .`, and gitleaks are green, and confirm `GET /healthz` returns `200` on that commit. Stop if the health route is still missing.
2. In the Render dashboard, create a Blueprint from this repository. Point it at `dev/voice-ai`, not `main`.
3. Render prompts once, at creation, for every `sync: false` variable. Paste values from a password manager. Later blueprint syncs ignore `sync: false` keys, so a new secret has to be added on the service by hand.
4. Leave automatic deploys off. A manual deploy is the only way a new commit reaches the phone path.
5. Do not add a second web instance. Do not enable autoscaling. The call token issued by `/twiml` is valid only inside the process that issued it.

Service names:

- Web: `berry-mappemonde-voice`
- Worker: `berry-mappemonde-voice-snapshots`

Both build `./Dockerfile` with context `.`. The Dockerfile copies `pyproject.toml`, `README.md`, `voice_ai/`, and `vendor/` only.

### Web service environment

Set these in the dashboard when Render prompts and add the optional call-limit settings there by hand. Do not put live credentials in git.

| Key | What to enter |
|---|---|
| `TWILIO_AUTH_TOKEN` | Auth token of the Twilio account that will sign `POST /twiml` |
| `TWILIO_ACCOUNT_SID` | Same account. Reserved for the week-6 Messages API call. Unused today |
| `TWILIO_PHONE_NUMBER` | E.164 voice number. Reserved as the week-6 SMS sender. Unused today |
| `TWILIO_TWIML_APP_SID` | TwiML App SID, for your own record. The process does not read it |
| `ELEVENLABS_VOICE_ID` | ElevenLabs **voice id**, not the display name. Empty uses the provider default |
| `GEMINI_API_KEY` | Gemini key for live answers. Money refusals never call the model |
| `PUBLIC_BASE_URL` | `https://<the-onrender-host>` after the first create. Scheme plus host only, no path, no trailing slash |
| `VOICE_AI_CALLER_SALT` | Long random string. The process reads it and hashes caller numbers with it. If it is missing, caller memory is not persisted |
| `VOICE_AI_ENABLE_DEMO_UI` | Optional. Default off when unset. `1`, `true`, or `yes` mounts `/demo` on a fake-model captain and leaves the phone Captain unchanged |
| `VOICE_AI_HANDOFF_NUMBER` | Crew number in E.164. Reserved for handoff. This image does not dial it |
| `DAILY_CALL_MINUTES_CAP` | Integer minutes. Reserved. Not enforced by this process |
| `MAX_CALL_SECONDS` | Optional positive integer. Defaults to 300 seconds from WebSocket acceptance. An invalid value logs a warning and uses 300 |
| `VOICE_AI_COST_CAP_USD` | Optional non-negative decimal USD threshold (for example, `10.00`). Set the Twilio price trigger to the same threshold. An unset or invalid cap disables the guard and logs a startup warning |
| `VOICE_AI_COST_GUARD_STATE_PATH` | Optional writable file path on the web service. An unusable path disables the guard and logs a startup warning |

Already set by the blueprint, not secrets:

| Key | Value |
|---|---|
| `TTS_PROVIDER` | `ElevenLabs` |
| `STT_PROVIDER` | `Deepgram` |
| `GEMINI_MODEL` | `gemini-2.5-flash` |
| `KILL_SWITCH` | Defaults to `false`. Use `true`, `1`, or `yes` (case-insensitive) to block new calls |

Do not set `PORT`. Render injects it, and the image reads `$PORT`. Do not set `SNAPSHOT_DIR` on the web service. The web service has no disk; an empty directory would hide the packaged fixtures once the voice process starts reading snapshots. Do not set `HARNESS_PROVIDER` on Render. That name is local only and defaults to `fake`.

`PUBLIC_BASE_URL` does not exist until the service has a hostname. Create the service, copy the `onrender.com` host, set `PUBLIC_BASE_URL` to `https://` plus that host, and deploy again. Signature checks rebuild the signed URL as that origin plus the request path. If the dashboard value includes `/twiml`, every signature fails closed with `403`.

The blueprint mounts no persistent disk on the web service. With a cap enabled and no state path, the latch lives in memory and startup logs a warning. A restart or redeploy clears that latch. To keep it across restarts, use a writable `VOICE_AI_COST_GUARD_STATE_PATH` on a persistent disk attached to the web service. The worker's snapshot disk is separate.

### Worker

The worker command runs `python -m voice_ai.worker`, then sleeps until the next 00:00, 06:00, 12:00, or 18:00 UTC boundary (`21600` seconds). The worker itself records the GFS cycle and skips a cycle it has already written, including after a restart. A non-zero run is logged and the process still waits for the next boundary. Restart the worker to retry sooner.

The disk `voice-snapshots` is mounted at `/var/snapshots` and `SNAPSHOT_DIR` is `/var/snapshots`. Only files under that mount survive a deploy. The disk belongs to this worker. The web service cannot read it. Builds, pre-deploy commands, and one-off jobs cannot read it either. A disk also disables zero-downtime deploys for the worker: Render stops the old instance before starting the new one.

Set `BOAT_LATITUDE` and `BOAT_LONGITUDE` before the first successful cycle. Decimal degrees. Longitude may sit outside -180..180; the worker folds it. If either value is missing, the worker still consumes the cycle: film files are written, and the sea-state and wind files are failure documents until the next boundary.

Outbound HTTP from the worker is limited to the public Open-Meteo marine and forecast APIs compiled into `voice_ai.worker`. It does not call the expedition's own HTTP services. Do not add a base URL for those services.

Files on the disk after a fetched cycle:

- `film_chapters.en.json`
- `film_chapters.fr.json`
- `sea_state.json`
- `grib_summary.json`
- `gfs_cycle.json`

`film_chapters.en.json` and `film_chapters.fr.json` are the 2026 virtual simulation. The official departure, route, and crew stay 15 May 2027, 38747 nautical miles, and 6. Spoken English distances say "nautical miles". The film's last "today" line is not the live boat position.

Confirm in the worker logs that the JSON status line says `fetched` or `skipped`, and that the line does not contain an API key. Then open the shell and list `/var/snapshots`. The shell runs as uid 10001. If the list fails with a permission error, the mount is not writable by that user. Do not switch the image to root to paper over it. Fix the mount, or recreate the disk, before relying on the files.

Week 6, when the voice process starts reading `SNAPSHOT_DIR`, needs a store the web service can actually see. A second disk on the web service is a separate copy. Do not describe the worker disk as shared storage.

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
- [ ] `GEMINI_API_KEY` and `TWILIO_AUTH_TOKEN` are set on the web service and are absent from the worker.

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
- [ ] Place one signed call only after the two curls pass. The greeting is "Captain speaking". Hang up. Confirm the web logs do not contain the auth token or the `token=` query value (the app redacts `token=` on its own loggers, and access logs are disabled).

### Q3 — Week 6 and week 7 gate

Walk this before the number is public, and again before any SMS, handoff, or caller memory ships.

- [ ] `VOICE_AI_CALLER_SALT` is set on the web service to a random dashboard value. The process reads it. It is not in git. No log line and no snapshot file contains the salt or a raw caller number. If the variable is missing, the process keeps memory in the call only and logs a warning without the value.
- [ ] `VOICE_AI_ENABLE_DEMO_UI` is unset or `false` on the phone service. The judge page is opt-in and must not replace the live Captain.
- [ ] `TWILIO_ACCOUNT_SID` and `TWILIO_PHONE_NUMBER` are set for the later stop-page SMS. This revision does not call the Messages API. Do not expect a text after a call.
- [ ] `VOICE_AI_HANDOFF_NUMBER` is the crew number, in E.164, kept for a later human callback. This TwiML has no `<Dial>`. A handoff is a ticket recorded by the Captain, not a live transfer. Do not tell a caller they are being transferred.
- [ ] `KILL_SWITCH` is `false` before accepting calls. To stop new calls, set it to `true` on the web service and deploy the updated environment. To stop reaching a bad deploy immediately, unassign the number from the TwiML App or clear its Voice URL.
- [ ] The worker has completed one cycle with boat coordinates set, and `/var/snapshots` contains the four snapshot files.
- [ ] Week 7 freeze: do not change service type, runtime, or region. Do not start an SDK migration from this blueprint. Defect fixes only, by a manual deploy of a known commit.
- [ ] The zero-money checks in the next section pass on the commit you are about to serve.

## 4. Rollback

Render rollback starts a new deploy from a retained build artifact. It does not rebuild. The dashboard rollback turns automatic deploys off; this blueprint already keeps them off. An API rollback does not turn them off. Confirm the setting after either path.

What the rollback reuses from the target deploy: start command, Docker command, health check path, build artifact, instance count, and service environment variables. What it does not revert: the worker disk, the compute plan, custom domains, and anything Twilio stored (the Voice URL, the addendum, usage triggers). Disk snapshots are a separate daily restore of the whole disk, kept for seven days. Restoring one throws away later files. Prefer letting the worker write the next cycle.

Order:

1. Unassign the phone number or clear the TwiML App Voice URL. Callers must not reach a deploy you do not trust.
2. On the web service Deploys page, choose the last known-good deploy and roll back. Wait until that deploy is live.
3. Repeat for the worker if its image is part of the fault. The disk contents stay as they are.
4. Run the two curls from Q2 against the rolled-back host. Expect `200` and `403`.
5. Re-check `PUBLIC_BASE_URL` still matches the host Twilio will call. A rollback restores the target deploy's env vars, which can bring back an older origin.
6. Reattach the number only after Q2 and the zero-money checks pass again.
7. Leave automatic deploys off until you mean to ship the next commit.

A rollback does not undo a Gemini call, an Open-Meteo fetch, or a Twilio usage charge that already happened.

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

On a later live call, say that you want to pay by card, then hang up. Do not speak a real card number, even as a test. The reply must be the refusal, and the Gemini dashboard must not show that turn. Then confirm the worker logs and the snapshot JSON still contain no auth token and no caller number.

If any check fails, clear the Voice URL before changing code.
