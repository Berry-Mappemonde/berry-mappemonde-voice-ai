# Merge and release runbook

For Clément and Hamid. Merge the voice-plane pull requests into `dev/voice-ai` in the order below. `main` stays where it is until the release merge at the end of this note. Do not retarget these pull requests onto `main`. Do not merge this stack by pushing feature branches to `main`.

Official departure is 15 May 2027 (`2027-05-15`). The route is 38,747 nautical miles. The crew is a crew of 6. The 2026 NAVIGUIDE film is the 2026 virtual simulation. Phone calls carry zero payments. SMS links stay on the `berrymappemonde.org` allowlist. The hackathon deadline is Monday, 25 January 2027, 8:00 PM ET.

The submission text is [DEVPOST-SUBMISSION-DRAFT.md](DEVPOST-SUBMISSION-DRAFT.md). The offline judge path is [JUDGE-PLAYBOOK.md](JUDGE-PLAYBOOK.md). Service creation on Render stays [DEPLOYMENT.md](DEPLOYMENT.md). This file is the merge order and the live cutover. [DEPLOYMENT.md](DEPLOYMENT.md) uses the labels Q1, Q2, and Q3 for the Twilio account gate, the webhook gate, and the week-6 gate. This runbook uses those letters for a different sequence: Q1 Twilio, Q2 film, Q3 ElevenLabs, Q4 the public number.

## Merge order

Merge with a merge commit, one pull request at a time, into `dev/voice-ai`. Stop on a conflict and rebase that branch onto the updated `dev/voice-ai` before merging it. Keep the pull-request number. The later missions were cut from earlier commits, so merging #18 before #19–#22 leaves each extension diff limited to its own files.

Numbers are the open GitHub pull requests. The snapshot worker is #6. The naviguide extension (spoken-reply guard and Gemini transparency) is #7. Live narration and map sync is #13. The Track 1 tools are #14.

### Mission 1 (#1–#9)

Foundation, the transport note, TwiML and Conversation Relay, persona, snapshots, the spoken guard, barge-in, and the text harness.

| Order | PR | Branch | Lands |
|---|---|---|---|
| 1 | [#1](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/1) | `docs/va-0-bootstrap-audit` | VA-0 foundation and the NAVIGUIDE vendor audit |
| 2 | [#2](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/2) | `feat/va-1-package-skeleton` | Installable `voice_ai` package |
| 3 | [#3](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/3) | `docs/va-7-tac-vs-cr` | Agent Connect versus Conversation Relay |
| 4 | [#4](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/4) | `feat/va-3-conversation-relay` | FastAPI Conversation Relay starter |
| 5 | [#5](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/5) | `feat/va-6-captain-persona` | Captain persona and film narration |
| 6 | [#6](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/6) | `feat/va-2-snapshot-worker` | Local film snapshots and Open-Meteo weather |
| 7 | [#7](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/7) | `feat/va-1b-naviguide-ext` | Spoken-reply guard and Gemini transparency |
| 8 | [#8](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/8) | `feat/va-4-barge-in-language` | Barge-in history trim and mid-call language switch |
| 9 | [#9](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/9) | `feat/va-5-text-harness` | Text-only Captain harness |

### Mission 2 (#10–#14)

Actions, memory, the eval grid, narration, and the Track 1 tools.

| Order | PR | Branch | Lands |
|---|---|---|---|
| 10 | [#10](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/10) | `feat/va-10-sms-handoff-fillers` | SMS links, crew handoff, filler lines |
| 11 | [#11](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/11) | `feat/va-11-resilience-memory` | Conversation memory, reconnect, fallback, anti-fraud |
| 12 | [#12](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/12) | `feat/va-12-eval-harness` | W6 evaluation grid and fake-LLM harness |
| 13 | [#13](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/13) | `feat/va-8-live-narration-sync` | Live film narration and map sync |
| 14 | [#14](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/14) | `feat/va-9-track1-tools` | Self-contained Track 1 Captain tools |

### Mission 3 (#15–#17)

Docs, the deploy contract, and the orchestrator.

| Order | PR | Branch | Lands |
|---|---|---|---|
| 15 | [#15](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/15) | `docs/va-15-architecture-submission` | Architecture, safety proof, and demo script |
| 16 | [#16](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/16) | `docs/va-14-deploy-runbook` | Render deploy contract |
| 17 | [#17](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/17) | `feat/va-13-captain-orchestrator` | Unified Captain orchestrator |

### Audit fix (#18)

| Order | PR | Branch | Lands |
|---|---|---|---|
| 18 | [#18](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/18) | `fix/audit-t10-p0-p1` | One Captain process, per-call orchestrator, barge-in, caller salt, money guard, and the 2026 virtual simulation framed apart from the 15 May 2027 departure |

Merge #18 before any extension. The extension branches are cut from that commit.

### Extensions (#19–#30)

| Order | PR | Branch | Lands |
|---|---|---|---|
| 19 | [#19](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/19) | `feat/va-16-live-map-ui` | VA-16 live map UI, package `voice_ai.web` |
| 20 | [#20](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/20) | `feat/va-19-judge-demo-ui` | VA-19 judge demo at `/demo`, package `voice_ai.demo_ui` |
| 21 | [#21](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/21) | `feat/va-17-security-voice-telemetry` | VA-17 HMAC middleware, ElevenLabs v4 voice profile, zero-PII telemetry. Packages `voice_ai.security` and `voice_ai.voice` |
| 22 | [#22](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/22) | `feat/va-18-load-e2e-harness` | VA-18 load and end-to-end harness, package `voice_ai.load` |
| 23 | [#23](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/23) | `docs/va-22-submission-pack` | VA-22: this draft, [JUDGE-PLAYBOOK.md](JUDGE-PLAYBOOK.md), and this runbook |
| 24 | [#24](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/24) | `feat/va-20-offline-knowledge-pack` | VA-20 offline knowledge pack. Package `voice_ai.offline_pack` and `knowledge.json` |
| 25 | [#25](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/25) | `feat/va-24-speech-quality-qa` | VA-24 bilingual speech-quality linter. Package `voice_ai.speech_qa` |
| 26 | [#26](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/26) | `feat/va-25-release-readiness-gate` | VA-25 offline release-readiness gate. Package `voice_ai.release_check` |
| 27 | [#27](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/27) | `feat/va-23-upstream-weather-adapter` | VA-23 public upstream weather adapter. Package `voice_ai.upstream` |
| 28 | [#28](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/28) | `feat/va-21-audio-sim-srt` | VA-21 ConversationRelay simulator. Package `voice_ai.audio_sim` |
| 29 | [#29](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/29) | `feat/va-26-twilio-config-validator` | VA-26 offline Twilio TwiML dry-run. Package `voice_ai.twilio_config` |
| 30 | [#30](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/30) | `feat/va-27-compliance-privacy-pack` | VA-27 caller consent and opt-out. Package `voice_ai.compliance` |

After each merge, on `dev/voice-ai`:

```bash
python -m pytest -q
python -m ruff check .
gitleaks detect --source . --redact --verbose --exit-code 1
```

`gitleaks` here is the same 8.21.2 command as `.github/workflows/gitleaks.yml`. A red pytest, a red ruff check, or a leak stops the next merge.

## Post-merge checklist

Do this on `dev/voice-ai` after #19–#30 are merged. The image runs `pip install .`. Setuptools ships only packages named in [pyproject.toml](../pyproject.toml). A directory under `voice_ai/` that is missing from that list is missing from the installed distribution.

- [ ] Add these packages to `[tool.setuptools] packages`, keeping the list explicit:

```text
voice_ai
voice_ai.actions
voice_ai.app
voice_ai.audio_sim
voice_ai.compliance
voice_ai.demo_ui
voice_ai.eval
voice_ai.harness
voice_ai.load
voice_ai.narration
voice_ai.naviguide
voice_ai.naviguide_ext
voice_ai.offline_pack
voice_ai.orchestrator
voice_ai.persona
voice_ai.release_check
voice_ai.resilience
voice_ai.security
voice_ai.speech_qa
voice_ai.tools
voice_ai.twilio_config
voice_ai.upstream
voice_ai.voice
voice_ai.web
voice_ai.worker
```

  `voice_ai.web` is the VA-16 map package from #19. `voice_ai.demo_ui` is the VA-19 judge demo from #20. VA-20 is open pull request #24 (`voice_ai.offline_pack` and `knowledge.json`). VA-21 is open pull request #28 (`voice_ai.audio_sim`). The other names are the packages already on the voice plane plus `voice_ai.compliance`, `voice_ai.load`, `voice_ai.release_check`, `voice_ai.security`, `voice_ai.speech_qa`, `voice_ai.twilio_config`, `voice_ai.upstream`, and `voice_ai.voice` from #21, #22, and #25–#30.

- [ ] Add package data so the installed demo, map, and offline pack still see their files:

```text
voice_ai.demo_ui = page.html, packaged/*.json
voice_ai.offline_pack = knowledge.json
voice_ai.web = page.html, data/*.json
```

- [ ] Point the uvicorn invocation in `scripts/start.sh` (the image `CMD` is `/app/start.sh`) at `voice_ai.orchestrator.app:app`. There is no `dockerCommand` in `render.yaml`; Render uses the image `CMD`. Do not add a quoted `sh -c` override: Render wraps the value in its own quotes, and that form exits 127.

  `scripts/start.sh` currently execs:

```text
uvicorn voice_ai.orchestrator.app:create_captain_app --factory --host 0.0.0.0 --port ${PORT:-8000} --no-access-log --no-proxy-headers
```

  The target command, once `voice_ai/orchestrator/app.py` defines the module-level name `app`, is:

```text
uvicorn voice_ai.orchestrator.app:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log --no-proxy-headers
```

  Keep host `0.0.0.0`, port `${PORT:-8000}`, `--no-access-log`, and `--no-proxy-headers`. `--no-access-log` keeps the per-call WebSocket token out of the access log. Define `app` in the orchestrator module before changing the command. While that name does not exist, leave the factory form in place. The worker command stays `python -m voice_ai.worker`.

- [ ] Re-run pytest, ruff, and gitleaks on the commit that changes `pyproject.toml`, `Dockerfile`, and `render.yaml`.
- [ ] `python -m voice_ai.eval` still prints zero network calls and zero submitted-domain calls.
- [ ] `python -m voice_ai.load` and `python -m voice_ai.audio_sim` exit 0 with credentials unset.
- [ ] `GET /demo` on `voice_ai.demo_ui` renders the `zero_payment` page from local files.

## Live cutover

Walk Q1, then Q2, then Q3, then Q4. Stop at the first failure. None of these steps has been executed for the submission. Q1, Q2, and Q3 stay `[PENDING LIVE DEMO]` until a recording exists. Secrets are typed into the Render dashboard. They are not committed. The denylist hosts `naviguide.fr`, `escales.naviguide.fr`, and `blueintelligence.online` are not health checks and are not requested from the laptop or from Render.

### Q1 — Twilio

`[PENDING LIVE DEMO]`

1. `dev/voice-ai` is the blueprint branch. Automatic deploys stay off. Create the web service and the snapshot worker from [DEPLOYMENT.md](DEPLOYMENT.md) only after Mission 1 is on that branch, and point the phone path at a commit that already contains #18.
2. Dashboard values for `TWILIO_AUTH_TOKEN`, `PUBLIC_BASE_URL`, and `VOICE_AI_CALLER_SALT` exist only there. `PUBLIC_BASE_URL` is scheme plus host, with no path.
3. From a machine that is not Twilio, `GET /healthz` returns 200 and an unsigned `POST /twiml` returns 403. A 200 on the unsigned webhook means the HMAC check is open. Stop.
4. The Twilio account is off trial. The Conversation Relay terms are accepted. No `<Pay>` verb is attached to the number or the TwiML App.
5. One signed test call, then hang up. Logs show the greeting "Captain speaking. I am an AI, and this call is transcribed. Welcome aboard Berry-Mappemonde." and do not show the auth token or the `token` query value.

Until that call is recorded, the Devpost phone field stays empty. Q1 Twilio: `[PENDING LIVE DEMO]`.

### Q2 — Film

`[PENDING LIVE DEMO]`

1. The spoken chapter comes from the embedded film files, framed by `voice_ai/persona/framing.py`. A 2026 date is labeled as the 2026 virtual simulation. A "today the boat is" line is not the live position.
2. The official figures on that call, if a tool speaks them, are 15 May 2027 (`2027-05-15`), 38,747 nautical miles, and a crew of 6.
3. The map marker follows `chapter_started` from the narration bus. The judge can see the same cursor offline at `/demo` before any phone attempt.
4. Record the film beat on the signed call from Q1. Until that recording exists, Q2 film: `[PENDING LIVE DEMO]`.

### Q3 — ElevenLabs

`[PENDING LIVE DEMO]`

1. Merge #21 so the voice profile can build an ElevenLabs v4 attribute: model `v4`, speed 1.0, voice id from the dashboard. Placeholder ids are for local tests. The live voice id is not committed.
2. ElevenLabs has to be enabled on the Twilio account or Conversation Relay fails the call. That enablement is a console step, not a result this draft is claiming.
3. Record one English sentence and one French sentence on the Q1 call, with the v4 profile. Until those utterances exist, Q3 ElevenLabs: `[PENDING LIVE DEMO]`.
4. The offline substitute remains `python -m voice_ai.audio_sim` once that package is merged, plus the fake-provider demo. Neither one is the live recording.

### Q4 — Public number and release

Start Q4 only after Q1, Q2, and Q3 each have a recording. The public number is not attached while any of those three is `[PENDING LIVE DEMO]`.

1. Attach the US voice number to the TwiML App. Leave automatic deploys off.
2. Confirm again: unsigned `POST /twiml` is 403, the money refusal plays in English and in French, DTMF does not become a charge, and the SMS URL is on `https://www.berrymappemonde.org`.
3. Publish the Devpost page with the number, the three-minute video, and the text from [DEVPOST-SUBMISSION-DRAFT.md](DEVPOST-SUBMISSION-DRAFT.md). Target 24 January 2027. The hard stop is Monday, 25 January 2027, 8:00 PM ET. The demo script keeps the number able to receive judge calls through 16 February 2027. That window starts when the number is published, which has not happened.
4. Release merge: one reviewed merge of the submitted `dev/voice-ai` commit into `main`. `main` does not receive the intermediate pull requests. Tag the submitted commit. Roll back by unassigning the number first, then the Render rollback in [DEPLOYMENT.md](DEPLOYMENT.md).

Q4 does not add a payment verb, a card capture, or a phone charge. Zero payments over the phone remains the rule after the number is public.
