# VA-32 Cost guard, usage-trigger kill switch, and geo-permission validator

W5 freeze guard for the Captain voice plane. The package lives in
`voice_ai/cost_guard/`. It watches a signed Twilio Usage Trigger callback,
latches an automatic shut-off when spend hits the configured cap, and can
render a bilingual unavailable reply. A separate validator keeps inbound
voice permissions inside an ISO-2 allowlist and rejects outbound dialing.

This package does not open a socket, does not place a call, and does not
call Twilio. Console steps below are marked
`[BLOCKED_ON_CLEMENT Q1]` because they are done by hand in the Twilio
Console. The running process only checks signatures locally.

The served Captain process is unchanged by this package. Mount the router
when that process should expose the routes:

```python
from voice_ai.cost_guard import KillSwitchStore, build_router

application.include_router(build_router(KillSwitchStore.from_env()))
```

`create_cost_guard_app()` builds a standalone FastAPI app with the same
routes. Tests use that app. It does not bind a port by itself.

## Environment variable names

Values are never committed. `.env` stays git-ignored. Only the names are
part of this package.

| Name | Role |
|---|---|
| `TWILIO_AUTH_TOKEN` | HMAC-SHA1 key for `X-Twilio-Signature`. Read on each callback. |
| `VOICE_AI_COST_CAP_USD` | Non-negative decimal cap in USD. The source of truth for the shut-off. |
| `VOICE_AI_COST_GUARD_STATE_PATH` | Optional file path for the kill-switch record. Unset means in-memory only. |
| `PUBLIC_BASE_URL` | Public origin Twilio used when it signed the callback. No path. |
| `VOICE_AI_GEO_ALLOWLIST` | Optional comma-separated ISO-2 codes added to the built-in inbound allowlist. |

`VOICE_AI_COST_CAP_USD` accepts a decimal string such as `10` or `10.50`.
The guard quantizes amounts to cents with half-up rounding. A missing cap
refuses to build a store. A cap of `0.00` trips on any non-negative current
value, including zero.

## HMAC verification

`POST /twilio/usage-trigger` accepts `application/x-www-form-urlencoded`
only. The signature is the same HMAC-SHA1 construction used for other
Twilio form callbacks in this repository:

1. Start from the public URL: `PUBLIC_BASE_URL` with one trailing slash
   removed, then the request path `/twilio/usage-trigger`.
2. Append each form field in sorted name order, as the name immediately
   followed by the value. Duplicate fields are rejected.
3. Compute HMAC-SHA1 with the value of `TWILIO_AUTH_TOKEN` as the key.
4. Base64-encode the digest and compare it to the `X-Twilio-Signature`
   header with a constant-time compare.

The callback is refused with HTTP 403 when any of the following is true:

- `TWILIO_AUTH_TOKEN` is unset or blank
- `PUBLIC_BASE_URL` is unset or blank
- the header is missing
- the digest does not match
- the body is not UTF-8 form data, is larger than 16 KiB, or repeats a field

The token, the header, and the raw form are not written to the log and are
not stored. A mismatch and a missing header return the same HTTP 403 body,
so the response does not say which check failed.

A signature computed for the internal socket URL is not accepted while
`PUBLIC_BASE_URL` is set. The public origin is the string Twilio signed.

## Kill switch

The record has exactly four public fields:

| Field | Meaning |
|---|---|
| `active` | `true` after a qualifying callback until an admin reset. |
| `cap_usd` | Configured cap as a two-decimal string, for example `10.00`. |
| `last_triggered_at` | UTC timestamp `YYYY-MM-DDTHH:MM:SSZ`, or `null` before the first trip. |
| `trigger_count` | How many qualifying callbacks have been applied. |

`GET /health/cost-guard` returns that object and nothing else. There is no
account identifier, no caller number, and no token. The response sends
`Cache-Control: no-store`.

Only a JSON body with `"active": false` means the shut-off is clear. HTTP
503 means the record is unreadable. Treat 503, a transport failure, and
`"active": true` as shut off.

### When a callback trips the switch

After the signature check, the guard reads:

- `CurrentValue` (required) — the number compared with `VOICE_AI_COST_CAP_USD`
- `TriggerBy` — when present and non-blank, must be `price`
- `UsageCategory` — when present and non-blank, must be `totalprice`
- `DateFired` — optional RFC 2822 or ISO-8601 timestamp

`TriggerValue` is not the cap. A callback whose `CurrentValue` is below
`VOICE_AI_COST_CAP_USD` does not trip, even if `TriggerValue` is lower.
A callback whose `CurrentValue` is at or above the configured cap trips,
even if `TriggerValue` is higher. Count-style callbacks (`TriggerBy` other
than `price`, or a category other than `totalprice`) return HTTP 400 and
do not change the record.

On a trip the store sets `active` to true, stores `DateFired` as UTC (or
the process clock when `DateFired` is absent), and increments
`trigger_count` by one. The HTTP status is 200. The body is the unavailable
TwiML below, with `Content-Type: text/xml`.

The latch stays set when a later callback is under the cap. While `active`
is true, a valid callback still returns the unavailable TwiML and status
200. Fields other than the four listed above are ignored after the
signature check. A callback cannot reset the switch.

A signed callback that is not a usable price total returns HTTP 400 and
leaves the record unchanged.

### Admin reset

Reset is a method on the store. It is not an HTTP route.

```python
from voice_ai.cost_guard import KillSwitchStore

store = KillSwitchStore.from_env()
store.reset()
```

`reset()` sets `active` back to false. `trigger_count` and
`last_triggered_at` stay so the health report still shows that a trip
happened. The same method works for an in-memory store and a file store.

Pass a path to keep the record across processes:

```python
store = KillSwitchStore("10.00", path="/var/lib/voice-ai/cost-guard.json")
```

Prefer `VOICE_AI_COST_GUARD_STATE_PATH` with `KillSwitchStore.from_env()`
on the host. The file is JSON with the same four fields. Writes replace
the file atomically. A missing file is an idle switch (`active` false,
`trigger_count` 0). A file that is not that record raises, the health
route returns HTTP 503, and `reset()` will not overwrite it. Delete a
corrupt file only after spend has been confirmed stopped; deleting it
creates a fresh idle switch on the next read, unless a trip arrived in the
meantime (see [When the disk refuses a trip](#when-the-disk-refuses-a-trip)).

Changing `VOICE_AI_COST_CAP_USD` does not clear a latch. The new process
reports the new cap and keeps `active` as stored.

### Reading the file during calls

All calls in the Captain process share one event loop, and each call checks
the switch four times a second. While the app is up, a thread reads the file
every quarter of a second, and the calls use the last record it read. A slow
disk therefore does not hold a call.

- A reset, or any other change made by another process, applies at the next
  read.
- An unreadable file blocks new calls and ends the calls in progress.
- So does a disk that has not answered for 10 seconds, until it answers. An
  answer slower than one second is logged.
- A callback that trips the switch is written to the file first, in a worker
  thread, and applies as soon as the disk has accepted or refused it. On a slow
  disk the calls in progress go on until then, for 10 seconds at most.

The Captain app starts and stops this thread with `store.start_watching()` and
`store.stop_watching()`. Without them, `status()` reads the file each time.

### When the disk refuses a trip

A full or read-only disk can refuse the record. The trip still applies, from
memory: the calls in progress end, new calls are refused, and
`GET /health/cost-guard` shows `"active": true`.

- Each later read of the file tries to write the trip again. In the Captain app
  it is written within a quarter of a second once the disk accepts it.
- The log says `cost guard trip not written`. If the process stops before the
  trip is written, the trip is lost. Make room on the disk first, or restart
  with `KILL_SWITCH=true`.
- `reset()` needs the disk as well. If the disk refuses the record, `reset()`
  raises and calls stay blocked.
- A file that cannot be read is never overwritten. A trip that arrives in the
  meantime is written once the file is readable again, or deleted.

### Unavailable TwiML

While the switch is active the package returns this document and no other
verbs:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Say language="en-US">Captain speaking. I have closed the ship's telephone for the moment. Please call again later.</Say>
  <Say language="fr-FR">Ici le capitaine. J'ai fermé le téléphone du bord pour le moment. Rappelez un peu plus tard.</Say>
  <Hangup/>
</Response>
```

English uses `en-US`. French uses `fr-FR`. The document is well-formed XML.
The builder refuses any tag other than `Response`, `Say`, and `Hangup`.

## Geo policy

`GeoPolicyValidator` checks inbound voice geographic permissions before
they are enabled.

Built-in inbound allowlist:

- `US`
- the 27 EU member ISO-2 codes: `AT`, `BE`, `BG`, `CY`, `CZ`, `DE`, `DK`,
  `EE`, `ES`, `FI`, `FR`, `GR`, `HR`, `HU`, `IE`, `IT`, `LT`, `LU`, `LV`,
  `MT`, `NL`, `PL`, `PT`, `RO`, `SE`, `SI`, `SK`

`VOICE_AI_GEO_ALLOWLIST` adds codes. Example: `JP,NO` also permits `JP`
and `NO`. It does not remove `US` or any EU member code. Codes are
normalized to uppercase ISO-2. A token that is not two letters is rejected.

`permits_inbound(iso2)` is true only for that maximum set. `US`, `FR`, and
`DE` are inside the built-in set. `JP` is outside it unless the extra
allowlist names `JP`.

`validate(config)` accepts a mapping with only these fields:

| Field | Rule |
|---|---|
| `channel` | Optional. Must be `voice` when set. Any other channel is rejected. |
| `inbound_countries` | Optional list of ISO-2 codes. Every code must be on the allowlist. A string is not accepted here, so a single code cannot be read character by character. |
| `allow_outbound_dialing` | Optional. Must be false (`false`, `False`, `0`, `no`, or `off`). `true` and any other value are rejected. |

An unknown field is rejected. That includes a list of outbound countries:
the validator does not coerce it to false, and it does not drop the field.
A successful policy always has `allow_outbound_dialing` set to false and
`channel` set to `voice`.

```python
from voice_ai.cost_guard import GeoPolicyValidator

validator = GeoPolicyValidator.from_env()
policy = validator.validate(
    {
        "channel": "voice",
        "inbound_countries": ["US", "FR", "DE"],
        "allow_outbound_dialing": False,
    }
)
assert policy.allow_outbound_dialing is False
```

## CLI

The simulation is offline. It does not read `TWILIO_AUTH_TOKEN`, does not
read the cap from the environment, and does not open a socket.

```bash
python -m voice_ai.cost_guard --simulate-cap
```

The command builds an in-memory store with a sample cap of `5.00`, applies
a `totalprice` / `price` callback whose `CurrentValue` is `5.00`, checks
that the kill switch is active, and checks that the unavailable TwiML is
well-formed. Exit 0 prints `active=true`, `twiml=ok`, `network_calls=0`,
and the XML document. Exit 2 means the flag was omitted. A failed check
exits 1.

Without `--simulate-cap` the process prints usage and exits 2.

## Twilio Usage Trigger setup

Do these steps in the Twilio Console. This repository does not call Twilio
to create the trigger.

1. `[BLOCKED_ON_CLEMENT Q1]` Open the account usage triggers page in the Twilio Console.
2. `[BLOCKED_ON_CLEMENT Q1]` Create a price trigger for usage category `totalprice` whose trigger value is the same decimal as `VOICE_AI_COST_CAP_USD`. Set trigger-by to price.
3. `[BLOCKED_ON_CLEMENT Q1]` Set the callback method to HTTP POST and the callback URL to the public origin in `PUBLIC_BASE_URL` plus `/twilio/usage-trigger`.
4. `[BLOCKED_ON_CLEMENT Q1]` In voice geographic permissions, enable inbound voice only for `US` and the EU member ISO-2 codes listed above, plus any codes in `VOICE_AI_GEO_ALLOWLIST`. Leave outbound dialing disabled. Do not enable a non-voice channel.

After the trigger fires, confirm `GET /health/cost-guard` shows `"active": true`
before relying on the shut-off. Clear it only with `KillSwitchStore.reset()`
once spend is back under the cap.

## Tests

From the repository root, with the dev extra installed:

```bash
python -m pytest
python -m ruff check .
python -m ruff format --check voice_ai/cost_guard tests/cost_guard
python -m voice_ai.cost_guard --simulate-cap
```

`tests/cost_guard/` covers signed and unsigned callbacks, a tampered body,
the cap trip, the latch, admin reset, the file record, bilingual TwiML,
the geo allowlist, `allow_outbound_dialing=False`, the CLI, and the absence
of network clients in this package. The repo gitleaks workflow scans history;
this package contains environment variable names and fixture tokens only.
