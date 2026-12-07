# VA-26 — Twilio setup checklist

Offline dry-run for Clément. `voice_ai.twilio_config` prints Conversation Relay
TwiML and a CR/TAC deployment manifest. It does not call Twilio, ElevenLabs,
or any webhook. Hosts in the sample document use the reserved `.invalid` TLD.

Do not attach a phone number while any blocker below is open.

## Official facts

| Fact | Value |
| --- | --- |
| Official departure | 15 May 2027 (`2027-05-15`) |
| Official route | 38,747 nautical miles (`38747`) |
| Crew | 6 |
| 2026 NAVIGUIDE film | The 2026 virtual simulation, not the live voyage |

Spoken lines use `38747` so the voice does not read a thousands separator.
`38,747` is the same integer. The simulator's leg total is not the official route.

## Blockers

### [BLOCKED_ON_CLEMENT Q1] — Twilio account and number

Conversation Relay is not available on a trial account.

- [ ] The account is off trial.
- [ ] In **Voice > Settings > Privacy & Security**, accept the predictive and generative AI/ML addendum. Conversation Relay stays off until this is saved.
- [ ] ElevenLabs is enabled for the account. If it is not, calls fail with error **64101**.
- [ ] A phone number exists. Leave it unassigned until Q2 and Q3 are answered.
- [ ] No `<Pay>` verb, card capture, or PCI voice product is attached to the number or the TwiML App.

### [BLOCKED_ON_CLEMENT Q2] — 8 December 2026, CR or TAC

VA-7 recommends raw Conversation Relay. Agent Connect stays available so the choice is one variable:

```text
TWILIO_INTEGRATION_MODE=cr
TWILIO_INTEGRATION_MODE=tac
```

`cr` is the recommendation. `tac` is the same Conversation Relay media path behind `TACFastAPIServer` (SDK pin 2.6.0, not installed by this package). TAC voice memory mode is `never`. SMS channel, Conversation Memory, and Conversation Orchestrator stay off. Set `TWILIO_SERVER_HOST=0.0.0.0` and `TWILIO_SERVER_PORT` to Render's `PORT` (the SDK default of 8000 will not receive the proxy). Set `TWILIO_VOICE_PUBLIC_DOMAIN` to the public host.

Both modes bind `0.0.0.0:$PORT`.

### [BLOCKED_ON_CLEMENT Q3] — ElevenLabs v4 voice id

The dry-run voice attribute is `ELEVENLABS_VOICE_ID_PLACEHOLDER-v4`. Twilio's v4 form appends `-v4` to the voice id. Replace that placeholder in the dashboard after Q3. Do not commit the real id.

## Console, after the blockers clear

Sample URLs below are the dry-run defaults. Swap `voice-ai.example.invalid` for the public `https` origin. Keep the schemes: `wss://` for the socket, `https://` for every webhook.

1. Create or open a TwiML App. Voice request URL is `POST https://<public host>/twiml`. The dry-run prints `https://voice-ai.example.invalid/twiml`.
2. Call status changes: `POST` the status URL. The dry-run default is `https://voice-ai.example.invalid/twilio/status`. `<Connect>` has `action` and `method` only, so this callback is a console field. The same URL is echoed as `<Parameter name="statusCallbackUrl">` so the dry-run document can be checked. Twilio copies that parameter onto the WebSocket `setup` message. It does not use the parameter as the call-status callback.
3. Do not type the WebSocket URL into the console. The voice webhook returns it. The dry-run socket is `wss://voice-ai.example.invalid/ws`.
4. Point the number's "A call comes in" widget at the TwiML App only after a local dry-run exits 0.
5. Leave `<Pay>`, card entry, and donation prompts out of the document. DTMF is delivered and discarded. It is not a payment path.

`<Connect action="https://voice-ai.example.invalid/twiml/action" method="POST">` is where Twilio posts when the relay session ends. The document also carries a `<Say>` after `</Connect>`. Twilio follows the TwiML returned by `action` when that URL is set, and speaks the sibling `<Say>` when `action` is absent. The action handler, once it exists, must return that same `<Say>` and must check the signature. The `<Say>` is the graceful fallback: an AI disclosure, the official departure, route, and crew, and the 2026 film named as a virtual simulation.

## HMAC

Twilio signs the voice webhook, the `<Connect>` action callback, the call-status callback, and the Conversation Relay WebSocket handshake with `X-Twilio-Signature` (HMAC-SHA1 over the auth token).

- The auth token stays in the dashboard. This repository stores `<set-in-dashboard>`, never the token.
- Compare against the exact URL Twilio requested.
- The live HTTP check for the Captain is `voice_ai/app/signatures.py`. This dry-run does not perform it and does not read `TWILIO_AUTH_TOKEN`.

## Dry-run

From the repository root. Exit 0 means the document passed. Exit 1 means it failed. Exit 2 is a usage error. Nothing is fetched.

```bash
python -m voice_ai.twilio_config --mode cr --lang en --validate
python -m voice_ai.twilio_config --mode tac --lang fr --format json --validate
python -m voice_ai.twilio_config --mode cr --lang en --format twiml --validate
```

`--format twiml` prints the XML. `--format json` prints the manifest with both `cr` and `tac`; `--mode` only sets `selected_mode`. Optional overrides for a negative check: `--websocket-url`, `--action-url`, `--status-url`, `--voice-id`, `--greeting`, `--fallback`.

The validator rejects:

- A WebSocket URL that is not `wss://`, or an action, status, or voice URL that is not `https://`.
- XML that `xml.etree.ElementTree` cannot parse.
- Twilio account SIDs (`AC` plus 32 hex digits), API key SIDs (`SK` plus 32 hex digits), bare 32-hex auth tokens, `Bearer` tokens, and assigned API keys.
- `naviguide.fr`, `escales.naviguide.fr`, and `blueintelligence.online`.
- Payment, pledge, card, PayPal, donation, and `<Pay>` prompts.
- A spoken line that drops the official 15 May 2027 / 38747 / crew of 6 facts, or that treats the 2026 NAVIGUIDE film as the live voyage.

## References

- `<ConversationRelay>`: https://www.twilio.com/docs/voice/twiml/connect/conversationrelay
- `<Connect>` action: https://www.twilio.com/docs/voice/twiml/connect
- Webhook signatures: https://www.twilio.com/docs/usage/webhooks/webhooks-security
- Onboarding: https://www.twilio.com/docs/voice/conversationrelay/onboarding
- VA-7 recommendation: `docs/VA-7-TAC-vs-CR.md`
