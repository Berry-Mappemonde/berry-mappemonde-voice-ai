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
module takes about 30 seconds.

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
samples). It then plays five rounds. In each round every caller asks at the
same moment, and the run times the fake model's first token and the WebSocket
first text token. The callers share one event loop, so each of them waits for
the whole round. A round therefore counts as one sample: its slowest caller.

A run fails when any snapshot read or snapshot tool call reaches 50 ms, when
any fake-model first token reaches 200 ms, or when the median round reaches
200 ms on the WebSocket. One round slowed by a stall of the machine is ignored.
Answers ten times slower fail the run, and a test checks that they do. Caller
memory stays in RAM during these rounds, so the disk is not part of the figure.

**Payment.** Every caller asks for a card payment after a private logbook
note. The refusal must be the static Captain line in that caller's language,
the history must store the redacted placeholder rather than the request, and
the fake model must not see the payment turn. Payment frames are not
interruptible.

## Measured local run

Recorded on 28 December 2026 on a 4-core cloud machine (Intel Xeon, 2.10 GHz)
with Python 3.12.13.

Command: `python -m voice_ai.load` (default `--callers 20`). Result: **PASS**.
Exit code 0. Forbidden-domain attempts: 0. All refused network attempts: 0.

| Scenario | Result | Detail |
| --- | --- | --- |
| concurrency | PASS | leaks=0, cursors=20, hashes=20, sse=30 |
| barge-in | PASS | ghosts=0, exact_trims=20 |
| reconnect | PASS | restored=20, cursor_mismatches=0 |
| latency | PASS | snapshot_p99=0.076 ms, first_token_p99=0.003 ms |
| payment | PASS | refusals=20, llm_calls=20 |

Latency from that same run. The percentile is a linear rank over the samples
collected after warmup. The budget column names the figure it checks: the
maximum, except for the WebSocket first token, where it is the median round.

| Metric | Samples | p50 | p95 | p99 | max | Budget |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Snapshot read | 160 | 0.037 ms | 0.068 ms | 0.076 ms | 0.088 ms | 50 ms (max) |
| Snapshot tool | 40 | 0.970 ms | 1.018 ms | 1.034 ms | 1.036 ms | 50 ms (max) |
| Fake-LLM first token | 100 | 0.001 ms | 0.003 ms | 0.003 ms | 0.011 ms | 200 ms (max) |
| WebSocket first token | 5 | 115.967 ms | 122.753 ms | 123.725 ms | 123.968 ms | 200 ms (p50) |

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
