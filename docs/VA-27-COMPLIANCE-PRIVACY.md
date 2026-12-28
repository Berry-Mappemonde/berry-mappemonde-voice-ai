# VA-27 — Caller AI-transparency, privacy consent, and opt-out

Offline compliance pack for hackathon judges. `voice_ai/compliance/` tells a caller they are speaking with an AI voice assistant, accepts a forget-me request in English, French, or DTMF `9`, and deletes that caller's memory by hash. The pack does not open a socket, call an API, or take a payment. An audit line carries a 64-character SHA-256 caller hash and never a raw phone number, a name, or the caller's words.

This file is an engineering map. It is not a legal opinion, a GDPR record of processing, or an FCC filing.

The live call uses part of this pack. `voice_ai/orchestrator/relay.py` calls `detect_opt_out` on each finished sentence and each key press, before the menu, the crew transfer, the payment check, the texts and the model. On a match, `CaptainOrchestrator.forget_caller` deletes what the app holds about the caller, and the Captain says whether that worked. `tests/orchestrator/test_forget_me.py` checks it.

The live call does not use `ConsentPolicyManager`, `opening_disclosure` or `handle_opt_out`. Its greeting is in `voice_ai/app/twiml.py`: it says that the Captain is an AI and that the call is transcribed. It does not mention "forget me" or 9.

## Official expedition facts (P0-3)

The spoken disclosure uses the official voyage, not the film calendar.

| Fact | Value in the disclosure |
| --- | --- |
| Departure | 15 May 2027 (`2027-05-15`) |
| Route | 38,747 nautical miles (`38747`) |
| Crew | 6 |
| 2026 film | virtual simulation, not the official departure |

French says « 15 mai 2027 », « 38 747 milles nautiques », « un équipage de 6 », and « le film de 2026 est une simulation virtuelle ». Constants live in `voice_ai/compliance/consent.py` (`DEPARTURE_DATE`, `ROUTE_NM`, `CREW_COUNT`, `FILM_YEAR`). They match `voice_ai/tools/catalog.py`.

## How to run

From the repository root, so Python imports the package from the source tree:

```bash
python -m voice_ai.compliance --check
python -m voice_ai.compliance --check --format json
```

| Exit code | Meaning |
| --- | --- |
| 0 | Every offline check passed. |
| 1 | A check failed. |
| 2 | The command line was rejected. `--check` is required. |

Stdout is the text summary, or one JSON document when `--format json` is set. `network_calls` is 0. `payment_by_voice` is false. The process does not call `naviguide.fr`, `escales.naviguide.fr`, or `blueintelligence.online`.

## Controls

### AI transparency

EU AI Act Article 50 requires that a person who interacts with an AI system is told they are interacting with an AI. The FCC's 8 February 2024 declaratory ruling treats an AI-generated voice as an artificial voice under the Telephone Consumer Protection Act, so a call should identify that voice at the start.

`ConsentPolicyManager.opening_disclosure` returns a fixed English or French line. The line says the caller is speaking with an AI voice assistant for Berry-Mappemonde, not with a person. The same object carries `ai_transparency`:

| Field | Value | Why |
| --- | --- | --- |
| `ai_generated` | `true` | The caller is speaking with an AI voice assistant. |
| `ai_source` | `consent-disclosure` | The line is the opening notice. |
| `ai_model` | `null` | The sentence is a fixed template, not a live model completion. |
| `notice` | `caller_is_speaking_with_an_ai` | Stable machine-readable label. |

Frozen film narration elsewhere in the repo stays `ai_generated: false`. That flag means "this sentence was not produced by a live model." The disclosure flag means "the caller has been told this call is with an AI." Both can be true of different sentences on the same call.

### Consent and opt-out

GDPR Articles 7, 17, and 21 are the consent, erasure, and objection hooks this pack implements in code. A caller can leave by voice or by keypad. `detect_opt_out` returns an `OptOutDecision` and does not copy the utterance into that decision.

| Channel | What matches | Intent |
| --- | --- | --- |
| Voice, English | A clear request said on its own: `forget me`, `delete my data`, `erase my history`, and close variants (`erase my data`, `delete my number`, `opt out`, `I have a right to be forgotten`). A question also needs "please". `stop calling me` does not match | `forget_me`, `delete_data`, `erase_history`, or `opt_out` |
| Voice, French | A clear request said on its own: `oublie-moi`, `supprime mes données`, `efface mes données`, `efface mon historique`, `droit à l'oubli`. A question also needs « s'il vous plaît ». `ne m'appelez plus` does not match | same family |
| DTMF | A press of the `9` key only. A spoken "press 9" or "appuyez sur 9" deletes nothing: the Captain says how to ask | `dtmf_9` |

`don't forget me` and `n'oublie pas` are not opt-outs. Digits other than `9` are not opt-outs. Accents and apostrophes are folded before matching, so `Oubliez-moi` and `SUPPRIME MES DONNÉES` match.

`handle_opt_out(caller_hash, store)` is the erasure hook. It accepts only a lowercase 64-character SHA-256 digest, calls `ForgettableStore.forget`, and logs an `OptOutAuditEvent`. A raw phone number is rejected before the store sees it. The rejection log has no identifier. `deleted` means a row was removed. `absent` means the hash was valid and nothing remained. Both are successful erasures.

`InMemoryForgettableStore` is the reference adapter. Keys are hashes. The allowlisted fields are `language`, `chapter_id`, `sentence_index`, and `summary`. A `name` or `phone` field is dropped. Phone-shaped numbers and email addresses inside a summary are replaced with `[redacted]` before the row is stored. Rows expire after `ttl_seconds` (default 86,400, the same 24-hour window as the Captain memory default).

### Callback notes

The caller's number goes to the crew only after a clear yes to a direct question. The email holds the number, the language, the time and a random reference. The app keeps a salted hash of the number in memory for the daily limit, until someone next talks to the Captain on a later day, or a restart, and deletes it on "forget me". It cannot delete the email: the Captain says so, and that the caller can write to the association.

One named person deletes each callback email after the call back, within 30 days at most, or sooner if the caller asks. This person has not been chosen yet. Choose them before the callback settings are added to the service. It is a rule for people: nothing in the app does this or checks it.

### Data retention

GDPR Article 5(1)(e) is the storage-limitation rule. The report publishes `ttl_seconds`. The reference store drops a row when `updated_at <= now - ttl_seconds`, and `recall` then returns `None`. The gate builds a ten-second store, moves the clock to the boundary, and fails if the row is still readable.

### Hashed caller, zero PII

GDPR Articles 5(1)(c) and 32 are the minimization and security rules this pack enforces. `require_caller_hash` raises a fixed `ValueError` that does not include the rejected text. `redact_pii` strips email addresses and phone-shaped numbers from logs and from stored strings. A 64-character caller hash is preserved, so the audit digest is not eaten by the redactor. Official figures stay readable: `2027-05-15` is eight digits, and `38747` is five, both under the phone threshold.

The production digest callers should pass in is `voice_ai.resilience.caller_hash.hash_caller_id`. This package does not hash a raw phone number itself, so the salt never has to live here.

### Zero payment by voice

The opening line says no payment or donation is taken over the phone, in English and in French. `payment_by_voice_enabled()` is `False`. The package does not import a payment client and has no charge, pledge, or card function. That matches the Captain money gate documented in `docs/SAFETY-AND-GUARDRAILS.md`. This change does not weaken that gate: it does not edit it.

### No outbound calls

`source_is_offline` reads the local `voice_ai/compliance/*.py` files. The gate fails if a file embeds `http://` or `https://`, names `naviguide.fr`, `escales.naviguide.fr`, or `blueintelligence.online`, or imports an outbound or payment client. The JSON summary sets `network_calls` to 0. Tests also patch sockets for the in-process gate and expect no connection attempt.

## Map

| Requirement | Code | Test |
| --- | --- | --- |
| EN/FR AI opening disclosure, with `ai_transparency` | `voice_ai/compliance/consent.py` `opening_disclosure`, `DISCLOSURE_EN`, `DISCLOSURE_FR` | `tests/compliance/test_disclosure.py` |
| P0-3 departure, distance, crew, 2026 virtual simulation | `DEPARTURE_DATE`, `ROUTE_NM`, `CREW_COUNT`, `FILM_YEAR` | `tests/compliance/test_disclosure.py` |
| Voice opt-out, EN and FR | `detect_opt_out`, `OPT_OUT_PHRASES` | `tests/compliance/test_opt_out.py` |
| DTMF `9` | `detect_opt_out(..., dtmf="9")` | `tests/compliance/test_opt_out.py` |
| Negated forget-me is not an opt-out | `find_request`, `_DONT_FORGET_ME` | `tests/compliance/test_opt_out.py` |
| Decision does not echo the utterance | `OptOutDecision.to_dict` | `tests/compliance/test_opt_out.py` |
| `ForgettableStore` deletion by hash | `ForgettableStore`, `InMemoryForgettableStore.forget`, `handle_opt_out` | `tests/compliance/test_forget.py` |
| Retention TTL | `InMemoryForgettableStore` | `tests/compliance/test_forget.py` |
| Raw phone never stored, logged, or returned | `require_caller_hash`, `redact_pii`, `PiiRedactionFilter` | `tests/compliance/test_forget.py`, `tests/compliance/test_redact.py` |
| Text and JSON audit summary | `ComplianceReportGenerator` | `tests/compliance/test_report.py` |
| CLI `--check --format text` and `--format json` | `voice_ai/compliance/__main__.py`, `cli.main` | `tests/compliance/test_cli.py` |
| Zero network calls | `source_is_offline`, `network_calls` | `tests/compliance/test_cli.py` |

## Audit event

A successful erasure looks like this. The digest below is synthetic. It is not a hash of a real phone number.

```json
{
  "caller_hash": "cdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcd",
  "ok": true,
  "outcome": "deleted",
  "removed": true
}
```

A rejected identifier has `outcome` `rejected`, `ok` false, and no `caller_hash` field. The log line is `opt-out audit outcome=rejected removed=False`.
