# VA-23 — Public upstream marine and weather snapshots

Offline adapter and cache verifier for the two public Open-Meteo endpoints the voice plane already stores as `sea_state.json` and `grib_summary.json`. Importing `voice_ai.upstream` does not open a socket. The default command does not open a socket.

This package does not schedule itself and it does not replace `voice_ai.worker`. The worker remains the process that writes the Render snapshot disk. VA-23 parses the same public JSON, enforces the same six-hour GFS budget, and checks a directory the worker (or this adapter) already wrote.

## Snapshot schema

Both files use the voice-plane envelope:

| Field | Meaning |
| --- | --- |
| `source` | HTTPS GET URL of the public endpoint. Query may include the boat position. |
| `fetched_at` | UTC timestamp `YYYY-MM-DDTHH:MM:SSZ` |
| `naviguide_cycle` | UTC start of the GFS cycle that contains `fetched_at` |
| `cycle` | Same instant as `naviguide_cycle` |
| `stale` | `false` after a parsed success, `true` when the previous payload was kept |
| `payload` | Compact sea state or wind summary. Hourly grids are dropped. |

`sea_state.json` payload:

| Open-Meteo `current` | Stored field | Normalized unit |
| --- | --- | --- |
| `wave_height` | `wave.height_m` | metres (`m`, `ft`, `cm`, `mm`) |
| `wave_direction` | `wave.direction_deg` | degrees (`°`, `deg`, `rad`), wrapped into `[0, 360)` |
| `wave_period` | `wave.period_s` | seconds |
| `ocean_current_velocity` | `current.speed_kmh` and `current.speed_knots` | km/h and knots |
| `ocean_current_direction` | `current.direction_deg` | degrees |
| `time` | `time` | UTC `YYYY-MM-DDTHH:MM:SSZ` |

`grib_summary.json` payload (Open-Meteo forecast, not a GRIB file):

| Open-Meteo `current` | Stored field | Normalized unit |
| --- | --- | --- |
| `wind_speed_10m` | `wind.speed_kn` | knots |
| `wind_direction_10m` | `wind.direction_deg` | degrees |
| `wind_gusts_10m` | `wind.gusts_kn` | knots |
| `pressure_msl` | `pressure_hpa` | hectopascals |
| `precipitation` | `precipitation_mm` | millimetres |
| `time` | `time` | UTC `YYYY-MM-DDTHH:MM:SSZ` |

`provider` is `open-meteo-marine` or `open-meteo-forecast`. `position.latitude` and `position.longitude` are the normalized boat position (longitude folded with `wrap_lon` into `[-180, 180]`). `spoken.en` and `spoken.fr` use the same sentences as the snapshot worker, with `nm` expanded.

Wind speeds requested live use `wind_speed_unit=kn`. Recorded payloads may still arrive in `km/h` (the public default when the unit is omitted), `m/s`, `mph`, or `kn`. Current speed defaults to `km/h`. A naive timestamp is local to `utc_offset_seconds`; a `Z` or numeric offset is converted to UTC. A named zone that is not GMT/UTC and claims offset 0 is rejected.

`hourly`, `gridDump`, and any other grid blob are not copied into the payload.

## Six-hour GFS budget

Cycles start at 00:00, 06:00, 12:00, and 18:00 UTC. `gfs_cycle_id` is that start, written as `YYYY-MM-DDTHH:MM:SSZ`. It matches `voice_ai.worker.snapshot.gfs_cycle_id`.

`gfs_cycle.json` in the snapshot directory records `naviguide_cycle`, `cycle`, `fetched_at`, and `status`. One successful or failed live pass consumes the cycle. A second `store` or `fetch_live` in that cycle does not rewrite the snapshots and does not call the client. The next cycle (six hours later) may write again.

The ledger is the durable budget. It survives a new process. The circuit breaker does not.

## Circuit breaker

`CircuitBreakerConfig` defaults:

| Setting | Default |
| --- | --- |
| `failure_threshold` | 3 |
| `reset_seconds` | 300 |
| `max_attempts` | 3 |
| `backoff_base_seconds` | 1 |
| `backoff_factor` | 2 |
| `backoff_max_seconds` | 30 |

Backoff after the first failure is 1s, then 2s, then 4s, capped at 30s. The breaker lives in the process. Three failures open it. While it is open, `fetch_live` returns `blocked`, does not call the client, and does not consume the cycle. After `reset_seconds`, one half-open probe is allowed. A probe failure opens the circuit again. A success closes it.

An open breaker does not override the ledger: a cycle that is already recorded is `skipped` with zero network calls.

## Host allowlist and denylist

`assert_allowed_url` allows exactly these HTTPS GETs, with no userinfo, no explicit port, and no fragment:

| Host | Path |
| --- | --- |
| `marine-api.open-meteo.com` | `/v1/marine` |
| `api.open-meteo.com` | `/v1/forecast` |

The denylist is explicit, not only "anything else":

| Denied host |
| --- |
| `naviguide.fr` |
| `escales.naviguide.fr` |
| `blueintelligence.online` |

A denied host, a subdomain of one, or a URL that contains one is refused with `UpstreamViolation` code `denied`. Every other scheme, method, host, port, userinfo, or path is code `not_allowlisted`. The exception text is `upstream request refused` and does not include the URL. The check runs before a client is asked to send the request. Redirects are not followed. `trust_env` is false on the opt-in client so a proxy in the environment cannot retarget the call.

## Offline checker

`SnapshotIntegrityChecker` reads only `sea_state.json` and `grib_summary.json`. It does not create the directory and it does not write. `ok` is true only when both files are fresh: the `stale` flag is false, `fetched_at` is younger than the budget (default 6 hours, strictly less than the budget), provenance matches the allowlist, and every number is inside the table below. This checker is an offline tool. On a call, the Captain uses `MAX_REPORT_AGE` in `voice_ai/tools/weather.py` (6 hours 15 minutes), which leaves the worker time to replace a report at the end of its cycle.

| Field | Minimum | Maximum |
| --- | --- | --- |
| `latitude` | -90 | 90 |
| `longitude` | -180 | 180 |
| `wave.height_m` | 0 | 30 |
| `wave.period_s` | 0 | 40 |
| `wave.direction_deg` | 0 | 360 |
| `current.speed_kmh` | 0 | 20 |
| `current.speed_knots` | 0 | 12 |
| `current.direction_deg` | 0 | 360 |
| `wind.speed_kn` | 0 | 120 |
| `wind.gusts_kn` | 0 | 160 |
| `wind.direction_deg` | 0 | 360 |
| `pressure_hpa` | 870 | 1084 |
| `precipitation_mm` | 0 | 500 |

Knots must agree with km/h within 0.15. Gusts may not sit more than 0.05 kn under the wind speed. The report repeats safe provenance (`source_host`, `provider`, timestamps that already match the UTC pattern). It does not repeat a rejected URL, a denied host, or a raw out-of-range value.

Exit codes for `python -m voice_ai.upstream --check-dir DIR`:

| Code | Meaning |
| --- | --- |
| 0 | Both weather files are fresh. |
| 1 | A file is missing, stale, out of bounds, or has bad provenance. |
| 2 | The command line was rejected. |

`--now` fixes the clock. `--max-age-hours` changes the budget. The command does not read `SNAPSHOT_DIR`; pass that path as `--check-dir`.

## Zero-call rule

The default command does not open a socket. `OpenMeteoMarineAdapter.parse_marine`, `parse_forecast`, `build`, and `store` do not take a client. `fetch_live` raises `OfflineModeError` unless `allow_network` is true and the caller passes a client. The only constructor of `httpx.Client` is `voice_ai.upstream.cli._run_live`, and `main` calls it only when `--fetch-live` is set.

`--fetch-live` also requires `--latitude` and `--longitude`. Tests and CI do not pass that flag. They parse the recorded JSON under `tests/upstream/fixtures/` and, where a request is simulated, use an in-memory client. A socket guard fails the test if something tries to connect.

## Offline fallback

When a live pass fails, the previous payload is kept, `stale` is set to true, and the error object stores a short status (`HTTP 503`, `upstream request failed`, `circuit open`) with no response body and no credential-shaped text. The cycle is still recorded, so the public API is not called again until the next GFS cycle. A missing previous payload is stored as `null`. The checker then reports `stale_flag` (and `stale_age` once the budget passes). The voice plane already says a stale log out loud; this package does not invent a replacement wind or wave.

If the breaker is open before the pass starts, nothing is written and the cycle stays free for a later probe.

## What this package does not do

It does not call `naviguide.fr`, `escales.naviguide.fr`, or `blueintelligence.online`. It does not take payment, store a card, or send a checkout URL. It does not read API keys from the snapshot files into the checker report. It does not fetch film chapters. Boat coordinates stay inside the snapshot payload the voice plane already stores; the checker report does not copy them back out.
