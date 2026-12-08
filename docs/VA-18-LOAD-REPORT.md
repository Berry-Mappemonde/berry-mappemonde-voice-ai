# VA-18 load, barge-in, reconnect, and latency harness

The harness drives simulated callers at the in-process Captain. It uses
`create_captain_app`, a fake language model, and local snapshot files. It does
not bind a port and it does not call `naviguide.fr`, `escales.naviguide.fr`,
`blueintelligence.online`, or any other host.

## Reproduce

From the repository root, with the dev extra installed:

```bash
python -m voice_ai.load
```

That command is the benchmark below. It starts 20 concurrent callers and runs
every scenario. The process prints a Markdown summary, then the sentinel
`<!-- va-18-load-json -->`, then the JSON report. Exit 0 means every scenario
passed and the run refused every network attempt.

Useful flags:

| Flag | Meaning |
| --- | --- |
| `--callers N` | Concurrent callers. Default 20. Allowed range 1 to 48. |
| `--scenario NAME` | Run one scenario. Repeat the flag to run several. |
| `--json PATH` | Also write the JSON report to an existing directory. |
| `--markdown PATH` | Also write the Markdown summary to an existing directory. |

Scenario names: `concurrency`, `barge-in`, `reconnect`, `latency`, `payment`.

The automated suite is smaller so it stays fast in CI:

```bash
pytest -q tests/e2e
```

`tests/e2e/test_va18_load.py` runs the same harness with 12 callers, then a
two-caller CLI process. Twelve callers are enough to prove isolation. The
module finishes well under 10 seconds.

## What each scenario checks

**Concurrency.** English and French callers share one Captain process. Each
caller has its own call sid, salted caller hash, tool question, narration
cursor, and event bus. The film is a local chapter long enough for every cursor
to land on a different sentence. The run asserts that a marker or a tool phrase
from one call never appears in another call's transcript or caller memory, that
the parent captain's history stays empty, that unscoped `GET /events` stays on
the parent bus (no forked-session frame), and that
`GET /events?session_id=<call sid>` for each live forked call receives
`chapter_started`. `GET /healthz` must report four fresh local snapshots
and an empty secret list.

**Barge-in.** The fake model yields one kept token and then waits. Each caller
sends that token back as `utteranceUntilInterrupt` five times while the reply
is still open. A token yielded from the cancellation is a ghost. The history
must be exactly the user turn plus the kept token, and the follow-up prompt
must not be shown the ghost.

**Reconnect.** The socket is closed and opened again with the same call sid,
caller hash, and `connectionType: reconnect`. The checkpoint's cursor, language,
and history must come back. The first film sentence after reconnect is the
sentence at that saved cursor. French calls also observe the live cursor while
the language frame is held, before playback moves it.

**Latency.** After one warmup pass, the run times `read_local_snapshot` for the
four snapshot files (160 samples) and `get_boat_position_and_weather` (40
samples). It also times the fake model's first token and the WebSocket first
text token for every caller. A run fails when any snapshot read or snapshot
tool call reaches 50 ms, or when any fake-model or WebSocket first token
reaches 200 ms.

**Payment.** Every caller asks for a card payment after a private logbook
note. The refusal must be the static Captain line in that caller's language,
the history must store the redacted placeholder rather than the request, and
the fake model must not see the payment turn. Payment frames are not
interruptible.

## Measured local run

The `sse=70` concurrency figure below is from the earlier run, when every
caller published on the parent bus. A later run listens on each forked
session instead. Re-run the command to record a fresh count.

Command: `python -m voice_ai.load` (default `--callers 20`). Result: **PASS**.
Exit code 0. Forbidden-domain attempts: 0. All refused network attempts: 0.

| Scenario | Result | Detail |
| --- | --- | --- |
| concurrency | PASS | leaks=0, cursors=20, hashes=20, sse=70 |
| barge-in | PASS | ghosts=0, exact_trims=20 |
| reconnect | PASS | restored=20, cursor_mismatches=0 |
| latency | PASS | snapshot_p99=0.053 ms, first_token_p99=0.003 ms |
| payment | PASS | refusals=20, llm_calls=20 |

Latency from that same run. The percentile is a linear rank over the samples
collected after warmup. The maximum, not only the percentile, is what the
budget checks.

| Metric | Samples | p50 | p95 | p99 | max | Budget |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Snapshot read | 160 | 0.031 ms | 0.047 ms | 0.053 ms | 0.059 ms | 50 ms |
| Snapshot tool | 40 | 0.633 ms | 0.766 ms | 0.789 ms | 0.802 ms | 50 ms |
| Fake-LLM first token | 20 | 0.001 ms | 0.002 ms | 0.003 ms | 0.003 ms | 200 ms |
| WebSocket first token | 20 | 12.645 ms | 12.728 ms | 12.744 ms | 12.748 ms | 200 ms |

These figures are from one local process on the harness machine. They show
that the budgets have room. They are not a hosted-capacity claim. Run the
command above again to record a fresh report.

## Isolation method

Caller phones stay inside the process. Reports store the salted SHA-256 caller
hash only. Each caller is given a marker token that is not a substring of any
other marker, and a tool question whose expected spoken phrase is checked
against every other transcript. Narration cursors are `(chapter_id,
sentence_index)` pairs and must all differ. Memory rows are read back by caller
hash and must contain that caller's marker and language only.

The network guard patches `socket.socket.connect`, `socket.create_connection`,
`urllib.request.urlopen`, and the httpx client `send` methods for the whole
run. Any attempt is counted and refused. Attempts whose host is one of the
three submitted domains, or a subdomain of one, are counted again as forbidden.
An in-process ASGI call does not trip the guard. A failed run still prints the
report, with exit code 1.
