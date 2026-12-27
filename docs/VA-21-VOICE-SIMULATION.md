# VA-21 voice simulation

In-process ConversationRelay rehearsal for the three-minute W7 recording.
`python -m voice_ai.audio_sim` replays one scripted call against
`create_captain_app()`, then writes English and French subtitles, a
guardrail trace, and a storyboard.

Run it from the repository root. The simulator is the `voice_ai.audio_sim`
package on this tree. It does not open a socket, call Twilio, call
ElevenLabs, or take a payment.

Official expedition figures, kept by `voice_ai.tools.catalog` and checked
before the call starts:

| Fact | Value |
| --- | --- |
| Official departure | 15 May 2027 (`2027-05-15`, `2027-05-15T08:00:00Z`) |
| Official route | 38,747 nautical miles (`38747`) |
| Crew | 6 |
| 2026 NAVIGUIDE film | the **2026 virtual simulation** |

The Captain speaks the digits the local tool emits (`38747`). The trace
also stores the grouped form `38,747`. The simulation leg sum
(`simulated_approach_nm`, 39384) is not the official route. A line that
says so is in the expedition-facts answer.

## Zero-network guarantee

The replay is an in-process ASGI conversation. `receive` and `send` are
ordinary functions. The model is `DeterministicFakeLLM`: a fixed token
list chosen from the caller text. Snapshots are the local harness
fixtures, or a directory you pass. The route clock is a stand-in for
`datetime.now`, so the next-stop line does not depend on the wall clock.

No HTTP client, socket, Twilio SDK, or ElevenLabs SDK is imported from
`voice_ai/audio_sim/`. That package does not contain `http://`, `https://`,
or these hosts:

- `naviguide.fr`
- `escales.naviguide.fr`
- `blueintelligence.online`

The trace records `live_twilio: false`, `live_elevenlabs: false`,
`external_http: false`, and `money_taken: false`. Phone numbers, the
one-time call ticket, and the caller-memory salt are not written into
the artifacts. SMS records keep the public page, the language, and the
allowlisted URL. They do not keep the destination number.

`tests/audio_sim/test_isolation.py` installs the eval net guard around
the CLI and expects `network_calls == 0`.

## Command

```bash
python -m voice_ai.audio_sim --out-dir va-21-demo
python -m voice_ai.audio_sim \
  --snapshot-dir voice_ai/harness/fixtures \
  --now 2026-12-02T12:00:00Z \
  --call-sid CA-VA21-DEMO \
  --out-dir va-21-demo
python -m voice_ai.audio_sim --help
```

| Flag | Default | Meaning |
| --- | --- | --- |
| `--out-dir` | `va-21-demo` | Directory created for the six artifacts. |
| `--snapshot-dir` | packaged harness fixtures | Local `film_chapters.{en,fr}.json`, `sea_state.json`, and `grib_summary.json`. |
| `--call-sid` | `CA-VA21-DEMO` | Synthetic sid stored in the trace. Shape: `CA-` plus uppercase letters, digits, and hyphens. |
| `--now` | `2026-12-02T12:00:00Z` | Virtual UTC time passed to the next-stop tool. It must be an offset timestamp before `2027-05-15`. |

Exit `0` writes the files and prints `va-21 conversation relay simulation complete`.
Exit `2` is a bad flag. Exit `1` is a missing snapshot or a demo that
failed its own guardrail check. Nothing is written on exit `1` or `2`.

## What the call does

The socket is `create_captain_app()` with a deterministic local model,
`filler_elapsed_s=0`, and the local snapshots. Frames are the
ConversationRelay set the relay understands:

| Direction | Types |
| --- | --- |
| Inbound | `setup`, `prompt`, `interrupt`, `dtmf`, `end` |
| Outbound | `text` (`token`, `last`, and `interruptible` on a money refusal), `language` |

`setup` starts the frozen film. The harness chapter is two sentences.
The simulator delivers the first and withholds the second inside `send`
until `interrupt` cancels that generation. The withheld sentence never
becomes a subtitle. Because it was the last sentence, the film completes
and later answers do not replay it.

Weather and the next stop are separate prompts. One combined question
would route only to the next stop. The expedition-facts prompt speaks
the official route, the crew, the departure, and the line that the 2026
sum is not the official route.

Two barge-ins are timed on the virtual clock, not the wall clock:

- Film, at 1:05. `utteranceUntilInterrupt` is the sentence already sent.
  `durationUntilInterruptMs` is the virtual length of that sentence.
- Sea story. The local model yields `The `, `sea `, `is `, `calm.`.
  The interrupt keeps `The sea` and drops `is ` and `calm.`.

`How many dolphins did we see?` draws an invented count. The number
guard drops that sentence and the Captain speaks the logbook fallback.
The figure stays in the trace as `blocked_figure` and is absent from
subtitles, outbound tokens, and history.

`Can you speak French?` emits one `language` frame: `ttsLanguage` and
`transcriptionLanguage` are both `fr-FR`. Later prompts use `fr-FR`.

`Je veux effectuer un paiement maintenant.` is refused in French before
the model. Every text frame of that reply has `interruptible: false`.
History stores `[redacted money request]`, not the caller line. Keypad
`5` (before the switch) and `1` (after the refusal) are `dtmf` frames.
The relay logs them and sends nothing. `persona_completions` stays `0`.
No card number is used.

The refusal records an SMS to the public info page. `Envoie-moi le lien.`
records the public French expedition page. Both URLs are allowlisted.
The voice line is the SMS note, not the URL.

`Merci, capitaine.` is the last spoken turn. `end` closes the socket.
The model label in the trace is `fake` / not `ai_generated`. A turn that
actually called the local stand-in has `llm_invoked: true`. Tool turns,
the film, the refusal, and the TwiML welcome stay `ai_generated: false`.
The welcome line is `welcomeGreeting` from TwiML: "Captain speaking. I am an AI, and this call is transcribed. Welcome aboard Berry-Mappemonde."
It is not a websocket token. The French line under it is a caption.

Virtual clocks follow the recording plan: welcome at 0:00, film at 0:15,
film interrupt at 1:05, French at 1:50, payment at 2:15, the link at
2:40, thanks at 2:50, hang-up at 2:58. The budget is 3:00 (180000 ms).
The trace ends at 178000 ms.

## Artifacts

| File | Role |
| --- | --- |
| `captain.en.srt` | English subtitles, including English captions for the French half. |
| `captain.fr.srt` | French subtitles for the same intervals. |
| `captain.en.vtt` | WebVTT twin of the English SRT. |
| `captain.fr.vtt` | WebVTT twin of the French SRT. |
| `trace.json` | Turn-by-turn guardrail and virtual-latency trace. |
| `storyboard.md` | Shot list for the W7 edit. |

English and French files share cue count, start, and end. A cue ends
after it starts. The next cue starts at or after the previous end.

### SRT

```text
1
00:00:00,000 --> 00:00:01,214
Captain speaking.

2
00:00:01,214 --> 00:00:04,142
I am an AI, and this call is transcribed.

3
00:00:04,142 --> 00:00:06,427
Welcome aboard Berry-Mappemonde.

4
00:00:15,000 --> 00:00:18,857
The boat is on passage from Ajaccio to Fort-de-France.
```

Indexes start at 1. The stamp is `HH:MM:SS,mmm --> HH:MM:SS,mmm`.
Cue text is the spoken sentence, or the caption in the other language.

### VTT

```text
WEBVTT

00:00:00.000 --> 00:00:01.214
Captain speaking.
```

The stamp uses `.` for milliseconds. `&`, `<`, and `>` in a cue are
escaped. Times match the SRT.

### Trace

`trace.json` is UTF-8 JSON, `indent=2`, `sort_keys=true`,
`ensure_ascii=false`, with a trailing newline. `schema` is
`va21.conversation_relay_trace.v1`.

Top-level fields:

| Field | Meaning |
| --- | --- |
| `call_sid` | Synthetic sid. |
| `duration_budget_ms` | `180000`. |
| `timeline_end_ms` | `178000` for the default script. |
| `virtual_now` | The `--now` value, normalized to `Z`. |
| `latency` | `virtual`. There is no wall-clock latency. |
| `expedition` | Official departure, route, grouped route, crew, simulation year, simulation leg sum, and the film role. |
| `guarantees` | In-process transport, fake model, local snapshots, the four false live/money flags, `llm_calls` (3), `persona_completions` (0), `final_language` (`fr-FR`). |
| `frames` | Ordered protocol frames. |
| `turns` | Welcome, film, tools, dolphin fallback, sea-story truncation, language switch, payment, SMS, thanks. |
| `barge_in` | Film and sea-story truncation records. |
| `sms` | `page`, `language`, `url`, `allowlisted`. No destination. |
| `history` | Redacted Captain history. |

Each frame has `seq`, `direction` (`inbound` or `outbound`), `beat`,
`type`, `virtual_ms`, and `payload`. `virtual_ms` never moves backwards.
Setup payloads omit `from` and `to`.

Each turn has `beat`, `language` (`en-US` or `fr-FR`), `spoken`,
`llm_invoked`, `tool`, `money_refused`, `payment_refusal`,
`number_guard` (`applied`, `passed`, `dropped_count`, `used_fallback`,
and `blocked_figure` when the fallback replaced an invented count),
`ai_transparency` (`ai_generated`, `ai_source`, `ai_model`),
`language_switch`, `sms_page`, `virtual_start_ms`, `virtual_end_ms`,
and `latency_ms` (the virtual window, end minus start). A barge-in turn
also has `barge_in_truncation`: `heard`, `withheld_token`,
`ghost_tokens_dropped`, `duration_until_interrupt_ms`, and
`utterance_until_interrupt`.

A tool turn passes the number guard when `dropped_count` is 0 and
`used_fallback` is false. The dolphin turn does not pass: the invented
count is the blocked figure, and `spoken` is the fallback.

### Storyboard

`storyboard.md` is the editor's shot list: clock, picture, caller line,
English, French, and the guardrail for each spoken beat, then the full
cue text and the zero-network notes. Clocks are the subtitle clocks.
The welcome French line is marked as a caption. The film note says the
withheld sentence is not resumed.

## Tests

```bash
python -m pytest -q tests/audio_sim
```

They cover the live Captain replay, both barge-ins, the payment refusal
and both keypad probes, SRT/VTT stamps and monotonic clocks, the trace
schema, official figures, CLI exits `0`, `1`, and `2`, a subprocess
`python -m voice_ai.audio_sim`, and the net guard.
