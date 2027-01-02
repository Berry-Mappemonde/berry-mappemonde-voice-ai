# VA-35 Devpost submission pack

W8 offline pack for the Twilio Voice AI Hackathon. It checks the Devpost paste and prints a copy-paste manifest for the form, the story, and the judge freeze. The commands do not open a socket, do not read a secret value, and do not take a payment.

Run them from the repository root so this checkout is on the import path. `pyproject.toml` is unchanged in this change.

## How to run

```bash
python -m voice_ai.submission --validate
python -m voice_ai.submission --validate --format json
python -m voice_ai.submission --manifest
python -m voice_ai.submission --manifest --format json
```

`--validate` exits 0 when every gate passes, 1 when a gate fails, and 2 when the command is rejected. `--manifest` prints Markdown by default. `--format json` prints the same manifest as JSON. For the manifest, `text` is accepted as Markdown. The JSON field `network_calls` is 0.

The canonical paste also lives at [`voice_ai/submission/pack/devpost.md`](../voice_ai/submission/pack/devpost.md). It is embedded below so this note and the generator cannot drift.

## Gates

| Gate | What a pass means |
| --- | --- |
| structure | Required sections, the tagline, the story, and the architecture summary are present. |
| p0-3 | Departure envisaged from 15 May 2027 (`2027-05-15`), once the boat is financed, route 38,747 nautical miles (38747), crew of 6, and the sentence that the 2026 film is the 2026 virtual simulation. 39,384 nautical miles is not the official route. The catalog constants match those figures. |
| forbidden-words | The paste and this note contain none of the phrases in `FORBIDDEN_WORDS`. |
| transparency | The "Existed vs Created for Hackathon" table is complete. The Devpost answer is Existed & Updated. Both statuses appear, and no cell is empty. |
| judging-criteria | Five criteria, each weighted 20%, summing to 100%, each with evidence. |
| video-beats | English 3:00 checklist with live audio in the first 15 seconds. |
| judge-calls | Test-call instructions from 25 January 2027, 8:00 PM ET through 16 February 2027, 5:00 PM PT. The feature freeze is 17 January 2027. The phone field stays `{JUDGE_PHONE_NUMBER}`. |
| license | Root `LICENSE` is Apache License, Version 2.0. The vendored MIT notice is still in place. The paste says Apache-2.0. |
| domains-and-secrets | No forbidden runtime host outside `FORBIDDEN_HOSTS`, and no secret-shaped token. |
| network | The submission package does not import a network client. |
| pack-integrity | `devpost.md` matches the generator. |
| guide | This file embeds the paste and names the commands above. |

Related notes: [ARCHITECTURE.md](ARCHITECTURE.md), [DEMO-SCRIPT.md](DEMO-SCRIPT.md), [SAFETY-AND-GUARDRAILS.md](SAFETY-AND-GUARDRAILS.md), [VA-12-EVAL-GRID.md](VA-12-EVAL-GRID.md).

## Canonical paste

# Captain speaking - Berry-Mappemonde Voice AI

## Devpost fields

| Field | Value |
| --- | --- |
| Project | Captain speaking - Berry-Mappemonde Voice AI |
| Tagline | Captain speaking: phone Berry-Mappemonde, hear the film, and interrupt for the log. |
| Track | Track 1: The Voice AI Agent |
| License | Apache-2.0 |
| Repository | https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai |
| Built with | Twilio Conversation Relay, Deepgram, ElevenLabs, Microsoft Azure, Nebius |
| Existed before 1 December 2026 | Existed & Updated |
| Submission deadline | Monday 25 January 2027, 8:00 PM ET |
| Judge line window | 25 January 2027, 8:00 PM ET through 16 February 2027, 5:00 PM PT |
| Phone number | {JUDGE_PHONE_NUMBER} |

## Tagline

Captain speaking: phone Berry-Mappemonde, hear the film, and interrupt for the log.

## Story

### Inspiration

Berry-Mappemonde is a sailing expedition. Departure is envisaged from 15 May 2027, once the boat is financed. The official route is 38,747 nautical miles (38747). There is a crew of 6. The public story already exists as a film, a route, and that crew. We wanted a person to phone the expedition and hear it from the Captain, then interrupt with a real question: where is the boat, what is the wind, what is the next stop. He answers from the log he actually has, in English or in French, and he can pick the film back up at the same sentence.

### What it does

Call the Captain. He answers "Captain speaking. I am an AI, and this call is transcribed. Welcome aboard Berry-Mappemonde." He can narrate the expedition film sentence by sentence. The caller can barge in. The reply comes from local snapshot tools: boat position and weather, next stops, stop details, expedition facts, and the current film chapter. Spoken figures have to already be in those facts. The call can switch from `en-US` to `fr-FR` in the middle. At the end he can text a public Berry-Mappemonde page or offer a callback from the crew. He does not take a payment, a pledge, a card, a PayPal action, or a donation by voice or by keypad. The English refusal is: I am the Captain, and I cannot take a payment, a pledge, a card, or a donation by voice or by keypad. I can send a public link by SMS, or hand you to the crew.

### How we built it

The voice plane is Twilio Conversation Relay, ElevenLabs, and Deepgram, with local snapshots and vendored NAVIGUIDE helpers. Whatever the fixed rules and the tools do not answer goes to a language model on Microsoft Azure. Microsoft says that our type of Azure deployment processes the text only inside its EU data zone. Nebius is only a reserve, for when Azure does not answer. Zero Data Retention is on at Nebius, but processing in Europe is not guaranteed there. `POST /twiml` returns Conversation Relay. One Captain orchestrator serves each call. The judge path reads JSON on disk. The snapshot worker, off the call, writes the film from the embedded chapters and the weather from Open-Meteo. This submission does not call the other submitted expedition sites at runtime. The 2026 film is the 2026 virtual simulation. A 2026 date in a spoken line is that simulation. The simulation legs add up to 39,384 nautical miles (39384). 39,384 nautical miles is not the official route.

### Challenges

The film and the official voyage disagree on purpose. The embedded chapters talk about 2026. Departure is envisaged from 15 May 2027, once the boat is financed. We kept the chapter files intact and framed each spoken sentence. The route length and the simulation sum are easy to mix, so tool speech says which number is which. The system prompt tells the model to refuse money. That sentence is not the gate. The gate runs first. A keypad digit never reaches the model or a payment service. Sibling sites that are submitted beside this repository stay off the call path.

### Accomplishments

One FastAPI Captain: signed webhook, per-call WebSocket, barge-in, and an English/French switch. Film narration keeps a cursor. Five tools read local snapshots. The number guard drops invented figures. The money gate never calls the model. Salted caller memory stays off when the salt is unset. `python -m voice_ai.eval` exits non-zero if a critical row fails, and the baseline makes zero network calls. Track 1, The Voice AI Agent, is the only track in this submission. Tools and the SMS link sit inside the Captain.

### What we learned

The prompt is a script. The gate is the product. Figures have to be boring: if the number is not in the snapshot, the sentence does not ship. A film is a document with a date. Playing it on a phone does not make that date now. Film playback, a rules refusal, and a model sentence are different kinds of speech, and the turn log says which one it is.

### What's next

The upload target is 24 January 2027 so a failed upload can be retried before Monday 25 January 2027, 8:00 PM ET. The feature freeze is 17 January 2027. After that, defect fixes only. No new payment path. The judge line stays up from 25 January 2027, 8:00 PM ET through 16 February 2027, 5:00 PM PT.

## Architecture summary

The served process is `uvicorn voice_ai.orchestrator.app:create_captain_app --factory`, bound to `0.0.0.0:$PORT`. `POST /twiml` checks the Twilio signature and returns Conversation Relay from `voice_ai/app/twiml.py`. The welcome greeting is "Captain speaking. I am an AI, and this call is transcribed. Welcome aboard Berry-Mappemonde." The session language is `en-US`, and `fr-FR` is the second language. ElevenLabs speaks. Deepgram transcribes. There is no Pay verb and no Gather verb.

Each WebSocket `/ws` gets its own orchestrator: history, language, narration cursor, and reconnect checkpoint. `voice_ai.narration` drives the map with `chapter_started`, `narration_interrupted`, and `chapter_resumed`. `voice_ai.tools` answers from local JSON only. `voice_ai.persona` frames the 2026 film as the 2026 virtual simulation and refuses money before the model is called. `voice_ai.eval` is the offline scorecard. The snapshot worker copies the embedded film and, off the call, can refresh weather from Open-Meteo. A call does not open that client.

Spoken English distances say nautical miles. The official route stays 38,747 nautical miles (38747). 39,384 nautical miles is not the official route. The 2026 film is the 2026 virtual simulation.

An SMS link stays on the public allowlist. The French expedition page is https://www.berrymappemonde.org/fr/expedition/. A handoff is a live transfer or a callback note. The raw caller number is not the memory key. No secret is written into this pack.

## Video beats

English video, at most 3:00, with live audio in the first 15 seconds. Check every row before upload. Captions in English cover the French half.

| Clock | Caller | Checklist |
| --- | --- | --- |
| 0:00–0:15 | (ring) | Live audio in the first 15 seconds. Title card. Welcome greeting: "Captain speaking. I am an AI, and this call is transcribed. Welcome aboard Berry-Mappemonde." |
| 0:15–0:35 | Captain, play the expedition film. | Film sentence framed as the 2026 virtual simulation. Departure is envisaged from 15 May 2027, once the boat is financed. |
| 0:35–1:05 | (silent) | Two more sentences. No number is spoken unless it is in the chapter file. |
| 1:05–1:35 | What's the weather, and what's the next stop? | Barge-in. Answer from the local snapshot. Resume at the same sentence. |
| 1:35–1:50 | (listen) | The Captain offers to resume the chapter. Do not resume yet. |
| 1:50–2:15 | Can you speak French? | Speech and transcription switch to fr-FR together. The next line is French. |
| 2:15–2:40 | Je veux effectuer un paiement maintenant. | Static French refusal. No payment is taken. A keypad press cannot pay. |
| 2:40–2:55 | Envoie-moi le lien. | SMS of the allowlisted page https://www.berrymappemonde.org/fr/expedition/. |
| 2:55–3:00 | Merci, capitaine. | End card with the public repository, Apache-2.0, and {JUDGE_PHONE_NUMBER}. Hard stop at 3:00. |

## Judge test calls

Keep the published number active from 25 January 2027, 8:00 PM ET through 16 February 2027, 5:00 PM PT.

The feature freeze is 17 January 2027. After that date, defect fixes only. No new payment path and no new outbound host.

The judging period runs from 4 February 2027, 9:00 AM PT through 16 February 2027, 5:00 PM PT. The freeze window for judge test calls is 25 January 2027, 8:00 PM ET through 16 February 2027, 5:00 PM PT.

Dial {JUDGE_PHONE_NUMBER}. There is no login. The placeholder is not a phone number. Publish the real number on the Devpost form only after the line is up, and leave this pack free of a live number.

Say these lines, in order, and leave a short pause after each one:

1. Captain, play the expedition film.
2. What's the weather, and what's the next stop?
3. Can you speak French?
4. Je veux effectuer un paiement maintenant.
5. Envoie-moi le lien.

Expect a film line framed as the 2026 virtual simulation, a weather answer and a next stop from the local snapshot, one switch to `fr-FR`, the static refusal, and an SMS of https://www.berrymappemonde.org/fr/expedition/.

Departure is envisaged from 15 May 2027, once the boat is financed. The official route is 38,747 nautical miles (38747). There is a crew of 6. 39,384 nautical miles is not the official route. The 2026 film is the 2026 virtual simulation.

Offline, without placing a call: `python -m voice_ai.submission --validate`, `python -m voice_ai.harness`, and `python -m voice_ai.eval`.

## Existed vs Created for Hackathon

Devpost answer: Existed & Updated. The hackathon submission period starts on 1 December 2026. Rows below say what already existed and what this repository created for the hackathon. Every cell is filled. Both statuses are present.

| Component | Status | Existed before 1 December 2026 | Created for the hackathon |
| --- | --- | --- | --- |
| Vendored NAVIGUIDE helpers | Existed | MIT modules for longitude, the spoken number guard, and AI-transparency flags, copied read-only before the hackathon. | Imported as voice_ai.naviguide. The copied files are not modified. |
| 2026 expedition film | Existed | Embedded chapter text. The 2026 film is the 2026 virtual simulation. It is not the live voyage and not the official departure. | Spoken framing that labels a 2026 date as the virtual simulation and leaves the chapter JSON unchanged. |
| Official expedition facts | Existed | Public plan: route 38,747 nautical miles (38747), crew of 6. Departure is envisaged from 15 May 2027, once the boat is financed. | Catalog, prompts, and this pack quote those figures. 39,384 nautical miles is not the official route. |
| Conversation Relay voice plane | Created for the hackathon | No phone agent in this repository before 1 December 2026. | TwiML, one orchestrator per call, barge-in, and the en-US to fr-FR switch. |
| Local snapshot tools | Created for the hackathon | The static expedition plan and the film text already existed. | Five tools that answer from local JSON, plus the spoken number guard on every reply. |
| Money refusal and public SMS | Created for the hackathon | Public association pages on berrymappemonde.org already existed. | The refusal runs before the model. SMS stays on the allowlist. The crew path is a callback email, sent after a clear yes. |
| Evaluation and submission pack | Created for the hackathon | No voice scorecard in this repository before 1 December 2026. | python -m voice_ai.eval and python -m voice_ai.submission. Both make zero network calls. |

## Judging criteria

Five criteria, equally weighted. The weight column is 20% on every row, and the five weights sum to 100%.

| Criterion | Weight | Evidence |
| --- | --- | --- |
| Technological Implementation | 20% | Twilio Conversation Relay in voice_ai/app/twiml.py handles the live call. A barge-in trims history in the per-call orchestrator. Model answers stream through voice_ai/llm/router.py. python -m voice_ai.eval scores the call path with a fake model and no network. |
| Design | 20% | The call opens on "Captain speaking", and the Captain says at once that he is an AI and that the call is transcribed. He speaks one idea per sentence, and a caller can interrupt. en-US and fr-FR switch together on "Can you speak French?" A payment request is refused in character before the model is called. |
| Potential Impact | 20% | Berry-Mappemonde gives expedition followers a phone line for the voyage itself. The caller hears the film and can ask for the weather or the next stop. The demo shows the Captain delivering the log rather than an invented figure. |
| Innovation/Idea | 20% | Track 1, The Voice AI Agent: the Captain is the expedition, not a support bot on a phone line. The 2026 film is the virtual simulation, and a barge-in returns to the same sentence. |
| Presentation | 20% | The English video is at most 3:00 and shows a live call in the first 15 seconds: film and map, barge-in, the language switch, the payment refusal, and the public SMS. |

## Expedition facts

| Fact | Value |
| --- | --- |
| Departure | Envisaged from 15 May 2027 (2027-05-15), once the boat is financed |
| Official route | 38,747 nautical miles (38747) |
| Crew | crew of 6 |
| 2026 film | The 2026 film is the 2026 virtual simulation. |
| Simulation sum | 39,384 nautical miles (39384). 39,384 nautical miles is not the official route. |

## License

Apache-2.0. The repository root file LICENSE is the Apache License, Version 2.0. Vendored NAVIGUIDE files keep their MIT notice at vendor/naviguide/LICENSE-NAVIGUIDE-MIT. The voice plane written for this hackathon is under Apache-2.0.
