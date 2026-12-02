# VA-34 chaos fault-injection and cross-caller isolation (W5)

Week 5 suite for the Captain voice plane. `python -m voice_ai.chaos --run` injects three deterministic faults, then runs three interleaved callers through the conversation-memory store. Spoken replies stay in character. The process records zero unhandled exceptions.

The run does not place a live call, does not read a credential, and does not move money. Elapsed time for the slow model is a number on the filler clock. The suite does not sleep, and it does not open a socket.

## How to run

From the repository root:

```bash
python -m voice_ai.chaos --run
python -m voice_ai.chaos --run --format json
```

`--format` accepts `text` (the default) or `json`. Text is a short summary. JSON is one object with sorted keys. Both forms are deterministic. `--run` is required. A missing `--run`, or an unknown `--format`, exits 2.

| Exit code | Meaning |
| --- | --- |
| 0 | Every check passed, with zero network calls and zero unhandled exceptions. |
| 1 | A fault, the isolation check, or the network guard failed. |
| 2 | The command was rejected. |

## Fault modes

The three modes are `websocket_drop`, `tool_failure`, and `slow_llm`. Each one must leave the Captain in character: the spoken line names the Captain and is not a traceback.

### WebSocket mid-sentence drop

A virtual socket streams the next film sentence word by word. Halfway through, the socket closes. `ConnectionError` is handled in the suite. The partial frames are not written into the reconnect snapshot.

The snapshot was taken at the narration cursor for that sentence, before the partial audio. A fresh call restores the snapshot with `restore_session` and speaks the sentence again with `narrate`. The resumed sentence is the full film sentence, once. The sentence that had already finished is not repeated. The caller also hears `Captain speaking. I am back on the line.`

No packet leaves the process. The socket is a list of strings.

### Track 1 tool timeout and status 500

`Where is the boat?` routes to the Track 1 tool `get_boat_position_and_weather`. The injected tool raises `TimeoutError`, and a second call raises a status 500. Both exceptions are handled inside the tool boundary, before they can leave `handle_utterance`.

The tool result is the canned Captain line from `canned_captain_reply`, in English and in French, with empty facts so the spoken-number guard keeps it. The English reply is `Captain speaking. I cannot reach the logbook just now. Please ask me again in a moment.` The model is not called. The filler clock is held at zero, so a slow machine does not insert a filler into this mode.

### Slow model

`How is the passage going?` is not a tool, a film request, a handoff, or a money request, so it reaches the model. The stand-in model raises before its first token. `FallbackLLMProvider` speaks the canned Captain line and labels the source `canned-captain`.

The filler threshold for this mode is 2 seconds. An elapsed time of exactly 2 seconds does not speak a filler and does not advance the filler cursor. An elapsed time of 2.5 seconds speaks `Captain here. I am checking the log.` and then the canned line. The 2.5 seconds are the filler clock (`filler_elapsed_s`). The wall clock does not wait.

The system prompt passed to the model is the Captain prompt for English. The suite records that fact as a boolean. It does not copy the prompt into the report.

## Cross-caller isolation

Three synthetic callers, A, B, and C, share one `JsonMemoryStore`. Keys are salted SHA-256 digests from `hash_caller_id`. The salt is a fixture constant, not a credential. The call order is fixed:

| Step | Caller | What must be true |
| --- | --- | --- |
| 1 | A | No prior memory. Language `en-US`. Film cursor `(departure, 0)`. |
| 2 | B | No prior memory. Language `fr-FR`. Film cursor `(azores, 0)`. |
| 3 | A | Recalls step 1 exactly, then advances to `(departure, 1)`. |
| 4 | C | No prior memory. Language `en-US`. Film cursor `(cape, 0)`. |
| 5 | B | Recalls step 2 exactly, then advances to `(azores, 1)`. |
| 6 | A | Recalls step 3 exactly, including the step 1 summary, then advances to `(departure, 2)`. |
| 7 | C | Recalls step 4 exactly, then advances to `(cape, 1)`. |

Caller A's third summary contains the first and second contacts. It does not contain B's Azores topic or C's cape topic. B's French language stays `fr-FR` after A's English calls. The same script is written to a second store. The two transcripts match, including every summary, language, and cursor.

A further probe asks the Captain to persist a summary that contains a synthetic caller id. `JsonMemoryStore.save` redacts it to `[redacted]` before the file is written. A reconnect snapshot redacts the same id in history. A session id that is the raw id is rejected, and the error text does not echo it. After the probe row is forgotten, the file holds three records, one per caller. The scan looks for the raw ids, their digits, a leading `+`, and an email marker. A passing run stores none of them.

## Network

The suite installs the evaluation network guard for the whole run. TCP connect, URL open, and HTTP client sends are counted and refused. A passing report has `network_calls: 0` and `forbidden_calls: 0`.

Separately, each host in `voice_ai.chaos.hosts.FORBIDDEN_HOSTS` is passed to `assert_public_upstream` for GET and for POST. Those hosts are the submitted domains already named by the evaluation grid. This document does not repeat them. The upstream guard refuses the request before a client exists. The refusal count is two times the number of hosts.

## Tests

`tests/chaos/` covers:

- the three fault modes, including mid-sentence resume, timeout, status 500, the two-second filler boundary, in-character lines, and zero unhandled exceptions;
- Caller A's recall from call 1 to call 2 to call 3;
- interleaving with Caller B and Caller C, and zero cross-caller leakage;
- zero raw caller ids in the memory files and in logs;
- a deterministic replay of the same script;
- CLI text and JSON, a missing `--run`, and zero network calls.

The tests import `voice_ai.chaos` only. They do not import the `tests` package. `pytest -q` is the CI command.

## Sample text report

A passing `python -m voice_ai.chaos --run` prints:

```text
# VA-34 chaos and cross-caller isolation

network_calls: 0
forbidden_calls: 0
unhandled_exceptions: 0
forbidden_hosts_refused: 6

websocket_drop: pass
tool_failure: pass
slow_llm: pass
caller_a_recall: pass
cross_caller_isolation: pass
zero_pii_storage: pass

All checks passed.
```

`python -m voice_ai.chaos --run --format json` prints the same outcome as one JSON object. `passed` is true, `network_calls` is 0, `isolation.caller_a_calls` is 3, and `isolation.cross_caller_leaks` is 0. The object does not contain a raw caller id.
