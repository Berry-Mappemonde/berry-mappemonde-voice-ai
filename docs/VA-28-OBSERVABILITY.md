# VA-28 observability

Zero-PII OpenMetrics for the Captain voice plane. The registry, the text renderer, the JSON snapshot, the mountable router, and the offline SLO report live in `voice_ai/observability/`. They keep counters in memory. They do not open a socket, read an environment variable, write a file, or take a payment.

This change does not mount the router on `create_captain_app`. The served process is unchanged. Judges and operators run the offline report from the repository tree. A later change can mount the router once `voice_ai.observability` is listed in the setuptools packages. That edit is outside this diff.

## Offline self-check

From the repository root:

```bash
python -m voice_ai.observability --sample-report
python -m voice_ai.observability --sample-report --format json
python -m voice_ai.observability --sample-report --format markdown
```

Exit 0 means the sample SLO passed. The text report includes `network_calls: 0`, `pii_labels_rejected: true`, `pii_leaked: false`, and the p50 and p95 of `captain_turn_latency_ms`. The sample latencies are fixed, so the p50 is 225 ms and the p95 is 810 ms. Both sit under the SLO (p50 at most 800 ms, p95 at most 1500 ms). The command does not call Twilio, a model, or any host.

`--format` accepts `text` (the default), `json`, or `markdown`. Omitting `--sample-report` exits 2.

## Metrics

| Name | Type | What it counts |
| --- | --- | --- |
| `captain_active_calls` | gauge | Calls the Captain is handling now |
| `captain_turn_latency_ms` | histogram | Caller turn latency in milliseconds, with p50 and p95 |
| `captain_barge_in_total` | counter | Caller barge-in events |
| `captain_payment_refusal_total` | counter | Money turns the Captain refused. No payment is taken |
| `captain_llm_fallback_total` | counter | Turns answered by the local fallback reply |
| `captain_snapshot_age_seconds` | gauge | Age of a local snapshot, in seconds |
| `captain_number_guard_redactions_total` | counter | Digit runs removed by the spoken-number guard |

`captain_payment_refusal_total` only counts refusals. The package has no checkout, no card charge, and no payment client.

## Labels

Label keys and values are closed sets. A rejected label raises `LabelRejected`. The message is `metric label rejected: phone`, `email`, `label_key`, or `label_value`. The rejected text is not copied into the exception.

Rejected:

- a leading `+`, an E.164 value, or any run of 7 or more digits (separators space, tab, `.`, `(`, `)`, and `-` do not break the run)
- an email, which is any key or value that contains `@`
- a key that is not on the allowlist, including `phone`, `email`, `caller_id`, `msisdn`, `account_sid`, `token`, and `secret`

Allowlist:

| Key | Values |
| --- | --- |
| `language` | `en`, `fr`, `en-US`, `en-GB`, `fr-FR`, `fr-CA` |
| `reason` | `money`, `card`, `pledge`, `donation`, `dtmf` |
| `component` | `actions`, `narration`, `orchestrator`, `persona`, `resilience`, `tools`, `worker` |
| `outcome` | `fallback`, `guarded`, `redacted`, `refused` |
| `snapshot` | `film_chapters.en`, `film_chapters.fr`, `grib_summary`, `sea_state` |
| `provider` | `fallback`, `fake`, `rules` |
| `kind` | `barge_in`, `interrupt` |

`reason=card` names a refusal category. It is not a card number and not a charge.

Recording a safe series looks like this:

```python
registry.inc(
    "captain_payment_refusal_total",
    labels={"language": "en", "reason": "money"},
)
registry.observe("captain_turn_latency_ms", 180, labels={"language": "fr"})
registry.set_gauge("captain_active_calls", 1, labels={"language": "en"})
```

## Histogram

Buckets for `captain_turn_latency_ms`, in milliseconds: 50, 100, 200, 400, 800, 1500, 3000, 5000, and `+Inf`. `+Inf` is the overflow bucket required by OpenMetrics. It is not a phone number.

Bucket counts, the sum, and the count are cumulative for the life of the process. p50 and p95 use linear interpolation on the sorted retained window (`q * (n - 1)`). The window keeps the latest 4096 observations. `/metrics` exposes the buckets. `/metrics.json` and the sample report expose p50 and p95. A Prometheus query can also estimate a quantile from the buckets with `histogram_quantile`.

## Scrape

`create_observability_router(registry)` returns an `APIRouter` with two GET routes:

| Path | Body | Content-Type |
| --- | --- | --- |
| `/metrics` | `# HELP`, `# TYPE`, samples, and a final `# EOF` | `text/plain; version=0.0.4` (charset `utf-8`) |
| `/metrics.json` | JSON snapshot (`schema` `voice-ai.observability.v1`, `pii: false`, `network_calls: 0`, per-series p50 and p95) | `application/json` |

Mount it on a FastAPI app when a later change is allowed to touch the served process:

```python
from fastapi import FastAPI

from voice_ai.observability import MetricsRegistry, create_observability_router

registry = MetricsRegistry()
app = FastAPI()
app.include_router(create_observability_router(registry))
```

The package does not call `bind` and does not read `PORT`. The voice image already serves `uvicorn` on `0.0.0.0:$PORT`. After a future mount, `/metrics` is on that same port. Do not start a second listener.

A local Prometheus scrape, pull only, no remote write from this process:

```yaml
scrape_configs:
  - job_name: berry-mappemonde-voice
    metrics_path: /metrics
    scheme: http
    static_configs:
      - targets:
          - "127.0.0.1:8000"
```

On Render, point the scraper at the voice service URL you already operate. The voice process does not push metrics and does not call the submitted expedition hosts (`naviguide.fr`, `escales.naviguide.fr`, `blueintelligence.online`). Metrics are not written to disk. The Render disk is ephemeral, and a restart or a new deploy starts every counter at zero. That is the intended lifetime of this registry.

`GET /healthz` on the served Captain is unchanged. The VA-28 health check is the offline report: `status: ok` when the sample SLO passes.

## SLO

| Signal | Target on the sample report |
| --- | --- |
| `captain_turn_latency_ms` p50 | at most 800 ms (sample is 225) |
| `captain_turn_latency_ms` p95 | at most 1500 ms (sample is 810) |
| network calls from this package | 0 |
| PII labels | rejected, and the error text does not echo the value |
| payment | refusal counter only |

## Tests

```bash
python -m pytest
ruff check .
ruff format --check .
python -m voice_ai.observability --sample-report
```

`tests/observability/` covers recording, histogram p50 and p95, the OpenMetrics text, both HTTP routes, PII rejection, and the CLI.
