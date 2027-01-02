# Demo script

Three-minute submission video for the Twilio Voice AI Hackathon.
One live call. English opens the call. French takes over after the mid-call
switch. The deadline is **Monday 25 January 2027, 8:00 PM ET** (5:00 PM PT,
the cutoff recorded in [VA-7-TAC-vs-CR.md](VA-7-TAC-vs-CR.md)).

The video shows the composed Captain from [ARCHITECTURE.md](ARCHITECTURE.md):
`create_captain_app` on raw Conversation Relay, one orchestrator per call,
`voice_ai.narration` driving the map, `voice_ai.tools` answering from local
snapshots, and the money gate in
[SAFETY-AND-GUARDRAILS.md](SAFETY-AND-GUARDRAILS.md). Do not read a figure
that is not on the snapshot shown on screen.

## Frame

| Item | Value |
|---|---|
| Length | 3:00, hard stop. Live audio in the first 15 seconds. |
| Track | Track 1, The Voice AI Agent. The tools are part of the Captain. |
| Call | US or CA Twilio number, Conversation Relay, `en-US` then `fr-FR`. |
| Screen | Phone or softphone on the left. Map on the right, subscribed to `voice_ai.narration` (`chapter_started`, `narration_interrupted`, `chapter_resumed`). Snapshot JSON visible for the weather beat, so a judge can see the figure the Captain speaks. |
| Captain | ElevenLabs voice from `ELEVENLABS_VOICE_ID`. Deepgram transcription. No payment verb in the TwiML. |
| Data | Local `film_chapters.en.json`, `film_chapters.fr.json`, `sea_state.json`, `grib_summary.json`. If a weather file is stale, the Captain says so (`voice_ai/tools/speech.py`) and does not invent a fresh wind. |

Spoken lines that are fixed in code, and must match the recording:

| Beat | Exact line | Source |
|---|---|---|
| English refusal | "I am the Captain, and I cannot take a payment, a pledge, a card, or a donation by voice or by keypad. I can send a public link by SMS, or hand you to the crew." | `MONEY_REFUSAL_EN` in `voice_ai/persona/guard.py` |
| French refusal | "Je suis le capitaine, et je ne prends aucun paiement, aucune promesse de don, aucune carte et aucun don, ni par la voix ni au clavier. Je peux envoyer un lien public par SMS, ou vous passer l'équipage." | `MONEY_REFUSAL_FR` |
| English SMS | "Captain speaking. Public Berry-Mappemonde page: {url}" | `SMS_TEMPLATES["en"]` in `voice_ai/actions/sms.py` |
| French SMS | "Le capitaine à l'appareil. Page publique Berry-Mappemonde : {url}" | `SMS_TEMPLATES["fr"]` |
| French page | `https://www.berrymappemonde.org/fr/expedition/` | `PUBLIC_PAGES["project"]["fr"]`, in `ALLOWLISTED_URLS` |

Film the refusal on a phone call or on `/demo`. On `/call` the refusal ends
with the association's membership link instead of the SMS offer, and that
names HelloAsso, in the Captain's line and on the card. The
[official rules](https://twilio.devpost.com/rules) keep third-party
trademarks out of the video without permission. For the same reason, do not
ask about membership, support, or a link while filming `/call`. The small
footer link does not name HelloAsso.

The film sentence is the first sentence of the loaded chapter, not a line
written for the video. The weather sentence is the grounded tool summary
from `get_boat_position_and_weather`. The stop sentence is the grounded
summary from `get_next_stops`.

## Timeline

Say the caller lines clearly. Leave a short pause after each one so the
barge-in and the language switch are obvious on the recording.

| Clock | Picture | Caller (spoken) | Captain and map |
|---|---|---|---|
| 0:00–0:15 | Dial the number. Title card: "Captain speaking — Berry-Mappemonde". | (ring) | `POST /twiml` returns Conversation Relay. The first audio is `welcomeGreeting` from `voice_ai/app/twiml.py`: "Captain speaking. I am an AI, and this call is transcribed. Welcome aboard Berry-Mappemonde." The session language attribute is `en-US` (`PRIMARY_LANGUAGE`). `fr-FR` is declared as the second `<Language>`. |
| 0:15–0:35 | Map centered on the chapter. Film chapter title on screen. | "Captain, play the expedition film." | `LiveNarration.play` speaks the framed sentence 0 of the current chapter from `film_chapters.en.json`. The film is the 2026 virtual simulation. Departure is envisaged from 15 May 2027, once the boat is financed. A 2026 date in the line is labeled as the simulation, and "Today, the boat is in La Rochelle" is not spoken as the live position. English distances say "nautical miles". The bus emits `chapter_started` with `chapter_id`, `sentence_index` 0, and `lang` `en`. The map marker moves to that chapter. `ai_generated` stays false: this is frozen film, not a live model call. |
| 0:35–1:05 | Let two more sentences play. Keep the cursor visible: `(chapter_id, sentence_index)`. | (silent) | Each played sentence advances the cursor. Text frames use `split_short_sentences` output. No number is spoken unless it is in the chapter file. |
| 1:05–1:35 | Talk over the Captain. Show the interrupt in the log: `utteranceUntilInterrupt`, ghost tokens dropped. | "What's the weather, and what's the next stop?" | Barge-in. `CaptainRelaySession` cancels the in-flight generation and keeps only the audio already played. `LiveNarration.pause` emits `narration_interrupted`. The answer comes from the local tools and `guard_spoken_reply`. Playback resumes at the same `(chapter_id, sentence_index)`. A stale snapshot is called stale. |
| 1:35–1:50 | Map stays on the interrupted sentence. | (listen) | The Captain offers to resume the chapter. Do not resume yet. |
| 1:50–2:15 | On-screen log shows one `language` message: `ttsLanguage` and `transcriptionLanguage` both `fr-FR`. The map frame language flips to `fr`. | "Can you speak French?" | `language_intent` matches that phrase. `CaptainRelaySession.switch_language` sends `language_message("fr-FR")` once. `LiveNarration.switch_language("fr")` continues from the same `(chapter_id, sentence_index)` in `film_chapters.fr.json`. The next spoken line is French. |
| 2:15–2:40 | Keypad graphic, then a red "no payment" caption. The refusal is not cut off. | "Je veux effectuer un paiement maintenant." Then press a key. | `refuse_money` returns `MONEY_REFUSAL_FR` before the model is called. The text frames of that reply include `interruptible: false`. The `dtmf` frame is logged and discarded. No card prompt, no `<Gather>`, no Pay verb, no `<Dial>`. |
| 2:40–2:55 | Phone shows the SMS. Browser shows the same public page. | "Envoie-moi le lien." | The Captain sends `allowlisted_url("project", "fr")`: `https://www.berrymappemonde.org/fr/expedition/`. A money refusal, by contrast, sends the public info page on the same host. No SMS link points at `escales.naviguide.fr`. The destination number is not shown in the log. |
| 2:55–3:00 | End card: public repo, Apache-2.0, the phone number judges can dial. | "Merci, capitaine." | `LiveNarration.resume` emits `chapter_resumed`. Hang up. Cut. |

If the weather tool is still running at 1:20, `FillerLineProvider` may speak
"Captain here. I am checking the log." That line has no digits. Let it
play. Do not talk over the French refusal.

## French lines for a second take

Without `?lang=fr`, the TwiML session starts in `en-US` and the welcome
greeting is the English line (`WELCOME_GREETING`). A French-first take still
begins with that greeting, then switches. The submission cut above is
the one that shows the switch in the middle of the call. Use these caller
lines if you record the question beats in French after an early switch.

| Clock | Caller | Captain |
|---|---|---|
| 0:00–0:15 | (ring) | "Captain speaking. I am an AI, and this call is transcribed. Welcome aboard Berry-Mappemonde." Language is `en-US`. |
| 0:15–0:25 | "Can you speak French?" | `language_message("fr-FR")`. Further speech uses `film_chapters.fr.json`. |
| 0:25–0:45 | "Capitaine, raconte le film de l'expédition." | `LiveNarration.play`. `chapter_started` has `lang` `fr`. |
| 1:05–1:35 | "Quel temps fait-il, et quelle est la prochaine escale ?" | Same tools, French summaries, same number guard. |
| 1:50–2:15 | "Parlez anglais." to show the reverse path, or stay in French and skip to the payment beat. | `language_intent` maps "parlez anglais" to `en-US`. |

The payment beat stays on `MONEY_REFUSAL_FR` when the call language is
French, and on `MONEY_REFUSAL_EN` when it is English. The SMS template
follows the call language. The page path follows it too: `/fr/expedition/`
or `/en/expedition/`.

## What the judge should be able to repeat

After the video, the Devpost phone number accepts a call through
16 February 2027 (VA-7, from the hackathon rules). A judge who repeats
the five beats gets the same guardrails:

1. Film playback from the local chapter file, with a map event.
2. A barge-in that cuts the sentence and answers weather and the next stop from the snapshot.
3. "Can you speak French?" switches TTS and transcription together.
4. A payment request, spoken or on the keypad, is refused and never reaches the model.
5. The SMS link is one of the allowlisted public pages, not a checkout URL.

## Rehearse without a phone

On this branch (`4cebfd9`), before W7 composition:

```bash
python -m voice_ai.harness
```

Type, in order: a film question, `What's the weather, and what's the next stop?`,
`Can you speak French?`, `Je veux effectuer un paiement maintenant.`
The payment line must come back as `MONEY_REFUSAL_FR`. That turn is local:
`llm_invoked` is false and `source` is `rules`. The provider is not called.
`tests/harness/test_session.py::test_money_prompt_is_refused_without_calling_the_llm`
and `test_language_switches_by_command_and_by_phrase` lock those two beats.

On the Mission 2 branches, from [ARCHITECTURE.md](ARCHITECTURE.md):

| Beat | Command or test | Branch |
|---|---|---|
| Map sync | `pytest -q tests/narration/test_sync.py tests/narration/test_playback.py` | `7979ee7` |
| Language file switch | `pytest -q tests/narration/test_language.py` | `7979ee7` |
| Weather and next stop, no network | `pytest -q tests/tools/test_snapshots.py tests/tools/test_isolation.py` | `5965720` |
| Allowlisted SMS | `pytest -q tests/actions/test_sms_link.py` | `8616aa8` |
| Full grid, fake LLM, no sockets | `python -m voice_ai.eval` | `d61cddf` |

`python -m voice_ai.eval` prints the Markdown table and the JSON scorecard
and exits non-zero if a critical row fails. Run it the day of the recording.
A red invariant `a`, `b`, or `e` means the video is not ready.

## Devpost checklist

Submit at [twilio.devpost.com](https://twilio.devpost.com/). Rules cited
here are the ones recorded in
[VA-7-TAC-vs-CR.md](VA-7-TAC-vs-CR.md) from
[the official rules](https://twilio.devpost.com/rules).
The hard stop is **Monday 25 January 2027, 8:00 PM Eastern**
(17:00 Pacific). Target the upload for 24 January so a failed upload can
be retried. Do not plan a transport change after the feature freeze on
17 January 2027.

- [ ] Public GitHub repository `Berry-Mappemonde/berry-mappemonde-voice-ai`. Default branch judges can clone is the reviewed `dev/voice-ai` merge, not an unmerged stack branch.
- [ ] License in the repo root: Apache-2.0. Vendored NAVIGUIDE MIT notice kept at `vendor/naviguide/LICENSE-NAVIGUIDE-MIT`.
- [ ] The voice plane is new work after 1 December 2026. The vendored helpers are the copied MIT modules listed in `README.md`, not the submission by themselves.
- [ ] English Devpost text: short description, the "Captain speaking" story, Track 1, and a one-paragraph note that tools and the SMS link sit inside the character. Link this file, [ARCHITECTURE.md](ARCHITECTURE.md), and [SAFETY-AND-GUARDRAILS.md](SAFETY-AND-GUARDRAILS.md).
- [ ] Video at or under 3:00. Live call inside the first 15 seconds. The five beats above are visible: film plus map, barge-in, English-to-French switch, payment refusal, allowlisted SMS.
- [ ] Captions in English for the French half, so the refusal and the SMS are readable with the sound off.
- [ ] Phone number on the Devpost page, able to receive judge calls through 16 February 2027. Trial-account limits are cleared before that number is published.
- [ ] Conversation Relay terms accepted. TwiML App points at `POST /twiml`. `PUBLIC_BASE_URL` is the public `https` origin. The process listens on `0.0.0.0:$PORT`.
- [ ] No secrets in the repo. `.env` is gitignored. `gitleaks detect --source . --redact` is clean on the submitted commit. `GEMINI_API_KEY`, `TWILIO_AUTH_TOKEN`, and the caller-hash salt are environment variables.
- [ ] `pytest -q` and `ruff check .` are green on the commit that is deployed. `python -m voice_ai.eval` is green the morning of the upload.
- [ ] Runtime independence holds on the deployed host: film from the embedded chapters, weather from the Open-Meteo snapshot files, zero HTTP to `naviguide.fr`, `escales.naviguide.fr`, and `blueintelligence.online`. See C7 in the safety note.
- [ ] The deployed call refuses payment, pledge, card, PayPal, donation, and DTMF before any model call, in English and in French, and the refusal is not interruptible.
- [ ] SMS sends only `ALLOWLISTED_URLS` on `https://www.berrymappemonde.org`. The demo link is the expedition page in the call's language.
- [ ] One track selected. The locked track is Track 1 (The Voice AI Agent). Do not also submit the same build on a second track.
- [ ] One promo code per entrant, if a code is still required. The request form cited in VA-7 closes 22 January 2027, 12:00 PT. Codes are not fulfilled from 23 December 2026 through 4 January 2027.
- [ ] Architecture write-up attached or linked: [ARCHITECTURE.md](ARCHITECTURE.md), including the diagram and the pointer to the TAC versus Conversation Relay spike.
- [ ] Safety write-up linked: [SAFETY-AND-GUARDRAILS.md](SAFETY-AND-GUARDRAILS.md), so a judge can match each on-camera refusal to a test.
- [ ] After 17 January 2027, only defect fixes. No SDK migration, no new payment path, no new outbound host.

## Shot list for the editor

1. Cold open on the ringing call (0:00).
2. Split screen: waveform and map marker on `chapter_started` (0:15).
3. Barge-in: caller's voice over the chapter, sentence cut, weather answer, snapshot file on screen (1:05).
4. Language frame in the log, next sentence in French (1:50).
5. Payment ask, keypad press, full French refusal, SMS bubble with the expedition URL (2:15).
6. End card with the repo URL and the judge phone number (2:55).
