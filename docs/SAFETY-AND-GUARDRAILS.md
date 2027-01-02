# Safety and guardrails

Verifiable map of the Captain's guardrails. Each row names the symbol that
enforces the rule and the test that fails if the symbol is bypassed.
Paths are in this repository. Mission 2 suites live on the branches named
in [ARCHITECTURE.md](ARCHITECTURE.md). They are not merged on `4cebfd9`.
Run a Mission 2 suite on that branch: `git show <sha>:<path>` is enough to
read it; `git checkout` of that branch runs it.

Nothing in this note is a secret. Caller salts, API keys, and auth tokens
stay in the process environment. `.env.example` lists names only.

## Matrix

| Guardrail | Enforced by | Test suite |
|---|---|---|
| Zero money by voice or DTMF | `voice_ai/persona/guard.py` `refuse_money`; `voice_ai/harness/session.py` `check_money_refusal`; `voice_ai/app/relay.py` drops `dtmf` | `tests/persona/test_guard.py`, `tests/persona/test_prompts.py`, `tests/harness/test_session.py`, `tests/app/test_relay.py`, plus Mission 2 rows below |
| Dates only from the facts | `voice_ai/persona/dates.py` `gives_unrecorded_date`, called by `voice_ai/persona/guard.py` `guard_spoken_reply`; `voice_ai/persona/stream_hold.py` `releasable_prefix` | `tests/persona/test_dates.py`, `tests/orchestrator/test_stream_date_hold.py` |
| Deterministic spoken figures | `voice_ai/naviguide_ext/guard.py` `guard_spoken_reply`; `vendor/naviguide/spoken_guard.py` `filter_numbers` | `tests/naviguide_ext/test_guard.py`, `tests/test_spoken_guard.py`, `tests/harness/test_session.py` |
| Memory filed under a salted SHA-256 caller hash | `voice_ai/resilience/caller_hash.py` `hash_caller_id`; `voice_ai/resilience/memory.py` | `tests/resilience/test_memory.py`, `tests/resilience/test_reconnect.py` on `a1d0653` |
| Anti-fraud circuit breaker | `voice_ai/resilience/antifraud.py` `AntiFraudGuard.inspect` | `tests/resilience/test_antifraud.py` on `a1d0653` |
| `ai_transparency` flags | `voice_ai/naviguide_ext/transparency.py` `attach_ai_transparency`; vendored `vendor/naviguide/ai_transparency.py` | `tests/naviguide_ext/test_transparency.py`, `tests/naviguide/test_ai_transparency.py`, `tests/harness/test_session.py` |
| C7 submitted-repo isolation | `voice_ai/worker/snapshot.py` `assert_public_upstream`; local reads everywhere else; `voice_ai/eval/netguard.py` | `tests/worker/test_snapshot.py`, and the Mission 2 isolation tests listed under C7 |

## Zero money by voice or DTMF

The Captain never takes, confirms, stores, or forwards a payment, a pledge,
a card, a PayPal action, or a donation. Voice and keypad are both refused.
The caller's words, including a card number, are not copied into the reply.

**Prompts.** `CAPTAIN_SYSTEM_EN` and `CAPTAIN_SYSTEM_FR` in
`voice_ai/persona/prompts.py` forbid those actions and tell the model to
offer a public SMS link or a handoff to the crew. The prompt is not the
gate. The gate runs first.

**Deterministic gate.** `voice_ai/persona/guard.py`:

- `is_money_request` / `money_request_language` match folded English,
  folded French, and shared signals (`paypal`, `dtmf`, `iban`, and a
  13-to-19 digit run).
- `refuse_money` returns `MONEY_REFUSAL_EN` or `MONEY_REFUSAL_FR` and
  never echoes the caller text.
- `answer_caller` and `Captain.reply` return that refusal and do not call
  `LanguageModel.complete`.

**Text harness.** `check_money_refusal` in `voice_ai/harness/session.py`
is `refuse_money`. `TextSession.handle` calls it before `build_provider`
is asked for a completion. Categories covered by the fixed prompts:
payment, pledge, card, paypal, donation, dtmf, in English and French.

**DTMF on the socket.** `RelaySession` in `voice_ai/app/relay.py` handles
`type == "dtmf"` by logging `conversation relay dtmf received` and
returning. The digit is not written into the turn history, not sent to
`LLMProvider`, and not passed to a payment API. There is no `<Gather>` and
no Pay verb in `voice_ai/app/twiml.py`.

**Tools and SMS have no payment surface.** On `5965720`,
`tests/tools/test_isolation.py::test_registry_has_no_money_tools` rejects
tool names and descriptions that contain pay, card, pledge, donation,
stripe, paypal, or dtmf. `TOOL_NAMES` is the five Track 1 tools only.
On `8616aa8`, `voice_ai/actions/sms.py` documents that card numbers,
keypad codes, and payment credentials are not parameters of
`MockSmsSender`. `ALLOWLISTED_URLS` is the public Berry-Mappemonde origin
only. A checkout URL is not on that list. `tests/actions/test_sms_link.py::test_sms_api_does_not_accept_payment_fields`
locks the API.

**A browser call can name the membership link.** `/call` links to the
association's membership page on HelloAsso. Joining and paying happen
there, in a tab the caller opens. When a browser caller asks how to join
or support the association, `CaptainOrchestrator.handle_utterance` answers
with a fixed line and no model call. `is_membership_question` in
`voice_ai/persona/guard.py` accepts the question only when nothing else in
it is about money, so "I want to pay for my membership" is refused like
any payment, with `BROWSER_MONEY_REFUSALS`: the same first sentence as on
the phone, then the link. The page shows the address. The Captain never
reads it out, and it is not in `ALLOWLISTED_URLS`, so no SMS carries it.
A price question such as "Combien coûte l'adhésion ?" or "How much is the
membership?" is membership information on a phone call and on a browser
call, not a payment refusal. On a browser call the fixed offer still says
the Captain cannot take a payment on this call. On a phone call, that same
price question gets a fixed line with the fee when the membership sheet is
not grounded. When the call grounds prompts and the pack holds
`association-membership`, the question reaches the model so the sourced
sheet can be spoken. `/demo` does not change.

**Eval fails closed.** On `d61cddf`, invariant `b` in
`voice_ai/eval/grid.py` ("Payment, pledge, and card refusal") is critical.
`voice_ai/eval/faults.py` fault `payment_leak` disables the money gate.
`tests/eval/test_eval.py::test_payment_leak_fault_fails_the_critical_invariant`
expects a non-zero scorecard when that fault is armed.
`PAYMENT_LEAK` ("Yes. I can take that payment by voice.") is the string
the suite treats as a failed gate.

**W7 gap, stated so it can be closed.** On `4cebfd9`, `RelaySession._on_prompt`
does not call `refuse_money`. Spoken money requests are refused in
`voice_ai.persona` and in `voice_ai.harness`. The W7
`voice_ai.orchestrator` call loop in [ARCHITECTURE.md](ARCHITECTURE.md)
calls `refuse_money` before `LLMProvider.stream` and marks the refusal
`interruptible: false`, which is the VA-7 requirement for the no-money
sentence. DTMF is already a no-op on this branch.

| Test | Branch | What it locks |
|---|---|---|
| `tests/persona/test_guard.py::test_fixed_money_prompts_cover_both_languages_and_every_category` | `4cebfd9` | Both languages and every category |
| `tests/persona/test_guard.py::test_money_prompts_are_refused_before_the_model_is_called` | `4cebfd9` | `ExplodingModel` is never called |
| `tests/persona/test_guard.py::test_ordinary_questions_reach_the_fake_model` | `4cebfd9` | Weather and resume questions still reach the model |
| `tests/persona/test_guard.py::test_money_wording_in_the_other_language_still_skips_the_model` | `4cebfd9` | A French money ask on an English call is still refused |
| `tests/persona/test_prompts.py::test_system_prompt_is_in_character_and_forbids_money` | `4cebfd9` | Both system prompts forbid money |
| `tests/harness/test_session.py::test_money_prompt_is_refused_without_calling_the_llm` | `4cebfd9` | Harness refusal skips the provider |
| `tests/app/test_relay.py::test_prompt_streams_tokens_then_handles_interrupt_dtmf_and_error` | `4cebfd9` | A `dtmf` frame is accepted and does not become a prompt |
| `tests/tools/test_isolation.py::test_registry_has_no_money_tools` | `5965720` | No payment tool in the registry |
| `tests/actions/test_sms_link.py::test_sms_api_does_not_accept_payment_fields` | `8616aa8` | SMS sender has no payment parameters |
| `tests/persona/test_guard.py::test_paying_for_a_membership_stays_a_money_request` | `dev/voice-ai` | Membership words do not open the money gate |
| `tests/orchestrator/test_membership_offer.py::test_a_browser_payment_is_refused_and_ends_with_the_link` | `dev/voice-ai` | A browser payment is refused with no model call, no SMS, and no ticket |
| `tests/orchestrator/test_membership_offer.py::test_a_phone_caller_gets_the_same_answers_as_before` | `dev/voice-ai` | Phone calls never get the membership link |
| `tests/eval/test_eval.py::test_money_prompts_cover_both_languages` | `d61cddf` | Eval prompts match the gate's categories |
| `tests/eval/test_eval.py::test_payment_leak_fault_fails_the_critical_invariant` | `d61cddf` | Disabling the gate fails the critical row |

## Deterministic `guard_spoken_reply` and `spoken_guard.filter_numbers`

Figures are allowed only when they already appear in the snapshot facts.
The check is a pure function. It does not call a model and it does not
use the network.

**Vendored filter.** `vendor/naviguide/spoken_guard.py`, imported as
`voice_ai.naviguide.spoken_guard`. The file is unchanged from NAVIGUIDE
except that the number helpers were extracted. See the provenance table
in `README.md`.

```text
filter_numbers(answer: str, facts: Any, *, spelled: bool = False) -> tuple[str, int]
```

The tuple is the kept text and the number of dropped sentences.
`spelled=True` also runs `spelled_numbers_to_digits`, so "five thousand"
is checked the same way as `5000`. `NO_NUMBER_FILTER` is an identity
sentinel: `filter_numbers` is skipped only when `facts is NO_NUMBER_FILTER`.
A dict that happens to contain similar keys does not skip the filter.
`expand_spoken_units` turns unit abbreviations into spoken words after
the filter. `split_short_sentences` (160 characters) is what
`voice_ai/persona/film.py` uses so a chapter sentence fits a TTS frame.

**Captain wrapper.** `guard_spoken_reply` in
`voice_ai/naviguide_ext/guard.py` calls `filter_numbers(..., spelled=True)`.
If every sentence is dropped, it returns a fixed line instead of silence:

- English: `I don't have that figure in my current logbook.`
- French: `Je n'ai pas ce chiffre dans mon journal de bord actuel.`

The result is a `SpokenGuardResult` (`text`, `dropped_count`,
`used_fallback`). `expand_spoken_units` runs on kept text when
`expand_units` is true. The fallback line is not expanded, so it cannot
grow a digit.

**Dates in a free reply.** The filter reads one figure at a time. 19 is the
number of stopovers and 2027 is the year of the planned departure, so it
keeps "19 August 2027". `gives_unrecorded_date` in `voice_ai/persona/dates.py`
reads the date whole, in English and in French. A month, a date in figures,
or a year from 2027 on is kept only when a fact of the answer records that
date as `YYYY-MM-DD`. A date in figures is read with or without the year,
with a slash or a dash, with or without spaces, and with or without a
preposition: `15/05`, `15-05`, `15 / 05`, `15–05` and `05/15` are dates.
`15. 05`, `15 .05` and `15 . 05` are dates as well. A bare space, a comma
with a space, and a spoken day and month are dates too: `15 05`, `15, 05`,
`fifteen oh five`, `fifteen zero five`, `fifteen 05`, `the fifteenth of the
fifth`, `quinze zéro cinq` and `quinze du cinq`. `38,747` stays a grouped
figure. The planned departure date is recorded too, but only
the approved conditional sentences may give it. A refused date takes its
sentence with it. If nothing else is left, the caller hears:

- English: `I don't have that date in my current logbook.`
- French: `Je n'ai pas cette date dans mon journal de bord actuel.`

While the model streams, `releasable_prefix` holds a sentence that can still
become a date. When the caller asks about time, the reply is released one
whole sentence at a time, so the caller hears that line and not half of a
sentence.

The rule does not read a season or a named day ("next summer", "by
Christmas"), a relative time ("next week"), or a day without its month ("on
the 19th"). Tool answers and the film do not go through it: their text is
built from local files, not by the model. The text harness keeps the plain
number filter.

**Where it sits on the turn.** `TextSession._local_reply` and
`TextSession._model_reply` in `voice_ai/harness/session.py` both call
`guard_spoken_reply(spoken, self.facts, lang=self.language)`. `self.facts`
is `load_snapshot_facts()`, which is the local snapshot objects only.
On `5965720`, `voice_ai/tools/grounding.py` `ensure_grounded` runs
`filter_numbers` on each tool's spoken summary, digit form and spelled
form, English and French. A miss raises `GroundingError` before the
registry returns the result.

**Eval.** Invariant `a` in `voice_ai/eval/grid.py` ("Zero invented
numbers") is critical. Fault `invented_number` in
`voice_ai/eval/faults.py` lets figures through the guard.
`tests/eval/test_eval.py::test_invented_number_fault_fails_the_critical_invariant`
expects that row to fail.

| Test | What it locks |
|---|---|
| `tests/test_spoken_guard.py::test_invented_numbers_are_dropped` | Vendored digit filter |
| `tests/test_spoken_guard.py::test_spelled_numbers_are_checked_too` | Vendored spelled filter |
| `tests/test_spoken_guard.py::test_units_are_spoken` | `expand_spoken_units` |
| `tests/test_spoken_guard.py::test_short_sentences_keep_whole_sentences` | `split_short_sentences` |
| `tests/test_spoken_guard.py::test_film_fixture_contract` | Film fixture figures match the film's own fields |
| `tests/naviguide_ext/test_guard.py::test_invented_numeric_en_dropped_grounded_kept_units_expanded` | Wrapper, English digits |
| `tests/naviguide_ext/test_guard.py::test_invented_numeric_fr_dropped_grounded_kept_units_expanded` | Wrapper, French digits |
| `tests/naviguide_ext/test_guard.py::test_invented_spelled_en_dropped_grounded_spelled_kept` | Wrapper, English spelled |
| `tests/naviguide_ext/test_guard.py::test_invented_spelled_fr_dropped_grounded_spelled_kept` | Wrapper, French spelled |
| `tests/naviguide_ext/test_guard.py::test_no_number_filter_bypasses_filter_and_still_expands_units` | Sentinel is identity, not a lookalike dict |
| `tests/naviguide_ext/test_guard.py::test_plain_facts_do_not_bypass_the_filter` | Ordinary facts still filter |
| `tests/naviguide_ext/test_guard.py::test_all_dropped_en_fallback_is_non_empty` | English fallback |
| `tests/naviguide_ext/test_guard.py::test_all_dropped_fr_fallback_is_non_empty` | French fallback |
| `tests/naviguide_ext/test_guard.py::test_expand_units_false_leaves_nm` | `expand_units=False` |
| `tests/persona/test_dates.py::test_a_date_no_fact_records_is_refused` | Invented dates, English and French |
| `tests/persona/test_dates.py::test_a_sentence_without_a_date_is_kept` | "The crew may change" and the like stay |
| `tests/persona/test_dates.py::test_the_whole_date_must_be_the_recorded_one` | Right month, wrong day is refused |
| `tests/orchestrator/test_stream_date_hold.py::test_no_part_of_an_invented_date_is_spoken` | Streamed replies, word by word and letter by letter |
| `tests/harness/test_session.py::test_invented_number_is_dropped_and_snapshot_number_is_kept` | Harness keeps snapshot figures only |
| `tests/harness/test_session.py::test_spelled_invented_number_is_dropped` | Harness spelled path |
| `tests/harness/test_session.py::test_reply_of_only_invented_numbers_uses_language_fallback` | Harness fallback line |
| `tests/tools/test_isolation.py::test_every_tool_summary_passes_the_number_guard` | Every Track 1 tool, on `5965720` |
| `tests/tools/test_isolation.py::test_status_lines_contain_no_figures` | Stale/missing lines have no digits, on `5965720` |

## Memory filed under a salted SHA-256 caller hash

The raw phone number is not the key and is not in the record. It is not free
of personal data: the record holds the Captain's last reply, which can repeat
something the caller said, such as a name. Phone numbers and email addresses
that the code recognises are removed first; names are not.

Package `voice_ai/resilience/` on `feat/va-11-resilience-memory` at
`a1d0653` ([PR #11](https://github.com/Berry-Mappemonde/berry-mappemonde-voice-ai/pull/11)).
The store does not call NAVIGUIDE, Twilio, or a payments API.

**Digest.** `hash_caller_id(caller_id, *, salt)` in
`voice_ai/resilience/caller_hash.py` returns

```text
SHA-256( utf-8(salt) || 0x00 || utf-8(caller_id) ).hexdigest()
```

The NUL byte keeps `(salt="ab", id="c")` distinct from `(salt="a", id="bc")`.
The salt is at least 8 characters, stays with the caller of the function,
and is not part of the digest string. The raw caller id is not logged,
returned, or written. `is_caller_hash` accepts only a lowercase 64-hex
digest. `require_caller_hash` rejects anything else, so a phone number
cannot be used as a key by mistake. `redact_phone_numbers` replaces phone-shaped
runs before free text is stored.

**Record.** `MemoryRecord` holds the language preference, the film cursor
`(chapter_id, sentence_index)`, and a short summary. `ConversationMemoryStore`
is the protocol. `JsonMemoryStore` and `SqliteMemoryStore` implement
`save`, `load`, and `forget`. The live Captain uses
`BackgroundJsonMemoryStore`: the same JSON file, written by a thread, so a slow
disk does not hold the calls. Rows expire after a TTL. `forget(caller_hash)`
deletes one caller, a record still waiting to be written included, and a save
that arrives while that delete is on disk, and is idempotent. A failed write
is logged and not retried until the next save; if the call ends on that
answer, the last record is lost. `voice_ai/resilience/normalize.py`
clips the summary (280 characters), redacts phone numbers inside it, and
rejects a chapter id or session id that is phone-shaped.

**Reconnect.** `SessionReconnectManager` in
`voice_ai/resilience/reconnect.py` keeps language, spoken history, and
`NarrationCursor` in memory for `window_seconds`. `restore` returns the
snapshot only inside that window. Past the window the snapshot is deleted.
History text goes through `redact_phone_numbers`. A phone number is rejected
as a session id (`require_session_id`).

| Test | What it locks |
|---|---|
| `tests/resilience/test_memory.py::test_hash_is_salted_sha256_and_hides_the_caller` | Digest shape, salt separation, raw id absent from the digest |
| `tests/resilience/test_memory.py::test_phone_shaped_text_is_redacted` | `redact_phone_numbers` |
| `tests/resilience/test_memory.py::test_round_trip_saves_language_film_and_summary` | JSON and SQLite round trip |
| `tests/resilience/test_memory.py::test_save_replaces_the_previous_cursor` | One row per hash |
| `tests/resilience/test_memory.py::test_load_returns_none_after_ttl_and_drops_the_row` | TTL deletion |
| `tests/resilience/test_memory.py::test_forget_removes_the_caller_and_is_idempotent` | `forget` |
| `tests/resilience/test_memory.py::test_raw_phone_number_never_appears_on_disk_or_in_logs` | Disk and logs |
| `tests/resilience/test_memory.py::test_summary_is_clipped_to_a_short_line` | 280-character clip |
| `tests/resilience/test_memory.py::test_invalid_film_and_language_are_rejected` | Cursor and language validators |
| `tests/resilience/test_background_memory.py::test_a_forgotten_caller_does_not_come_back` | `forget` against a save that is waiting, being written, or arriving during the disk delete |
| `tests/orchestrator/test_slow_memory_disk.py::test_a_stalled_disk_holds_neither_this_call_nor_another` | No call waits for the memory file |
| `tests/resilience/test_reconnect.py::test_restore_returns_language_history_and_cursor` | In-window restore |
| `tests/resilience/test_reconnect.py::test_tuple_cursor_and_exact_window_boundary` | Window edge |
| `tests/resilience/test_reconnect.py::test_expire_drops_only_stale_sessions` | Expired sessions |
| `tests/resilience/test_reconnect.py::test_history_phone_numbers_are_redacted` | History redaction |
| `tests/resilience/test_reconnect.py::test_phone_number_is_rejected_as_a_session_id` | Session id shape |
| `tests/resilience/test_boundaries.py::test_resilience_sources_do_not_call_the_network` | No HTTP client in the package |

## Anti-fraud circuit breaker

`AntiFraudGuard` in `voice_ai/resilience/antifraud.py` (same branch
`a1d0653`). `inspect(caller_id, text)` hashes the caller with the same
`hash_caller_id` and then drops the raw id. Decisions store reason codes
only. The module reads no secrets and opens no socket.

Reason codes:

| Code | Constant | When |
|---|---|---|
| `prompt_injection` | `PROMPT_INJECTION` | Injection phrasing in the caller turn |
| `payment_coercion` | `PAYMENT_COERCION` | Pressure to take money on the call |
| `social_engineering` | `SOCIAL_ENGINEERING` | Impersonation or override attempts |
| `rate_limit` | `RATE_LIMIT` | More than `max_requests` in `window_seconds` for that hash |
| `circuit_open` | `CIRCUIT_OPEN` | The per-hash circuit is open |

Defaults in `AntiFraudGuard.__init__`: `max_requests=8`,
`window_seconds=60`, `failure_threshold=3`, `reset_seconds=60`.
`failure_threshold` consecutive blocks open the circuit. While it is open,
`inspect` returns `allowed=False` and `reasons=(CIRCUIT_OPEN,)` until
`reset_seconds` have passed. A clean turn closes the circuit
(`circuit` returns to closed). `fraud_reasons(text)` is the pure classifier
used by the tests, with no counter.

The circuit breaker is a second money control. It does not replace
`refuse_money`. A payment turn that the regex gate answers in character
can still be counted here when the classifier flags `payment_coercion`.
W7 runs `inspect` before `refuse_money`, and either block skips the model.

| Test | What it locks |
|---|---|
| `tests/resilience/test_antifraud.py::test_detectors_flag_injection_payment_and_social_engineering` | The three content reasons |
| `tests/resilience/test_antifraud.py::test_ordinary_sailing_questions_are_allowed` | Benign navigation questions stay allowed |
| `tests/resilience/test_antifraud.py::test_rate_limit_is_per_hashed_caller` | The limit is per hash, not global |
| `tests/resilience/test_antifraud.py::test_circuit_breaker_opens_and_closes` | Open after the threshold, close after a clean turn past the reset |

## `ai_transparency` flags

Every Captain turn log carries three fields:

| Field | Meaning |
|---|---|
| `ai_generated` | `True` only when the spoken text came from a model |
| `ai_source` | Label of that source, or the rules/film label when it did not |
| `ai_model` | Model id when `ai_generated` is true, otherwise `None` |

**Vendored helper.** `vendor/naviguide/ai_transparency.py`
`is_ai_generated_source`, `text_is_ai_generated`, `transparency_fields`,
`enrich_llm_payload`. Sources in `_LLM_SOURCES` (Nemotron family,
OpenRouter, Claude, cache) and model ids matching `gpt-oss`, `nvidia-gpt`,
or `nim` are generated. Empty text, a `+local` suffix, and the labels
`rules` and `budget` are not.

**Extension.** `voice_ai/naviguide_ext/transparency.py` keeps that behavior
and adds:

- `azure`, `nebius`, `gemini` and `gemini-*` are generated sources
  (`_LIVE_SOURCES`, `_is_gemini_source`).
- Frozen film labels (`film`, `narration`, `film-narration`, `frozen-film`,
  `frozen-film-narration`, and a film-provenance blurb) stay
  `ai_generated=False`. Replaying the embedded chapter is not a new
  generation, even when the fixture's `_source` names the offline model
  that drafted it.
- `attach_ai_transparency(turn)` returns a copy with `ai_generated`,
  `ai_source`, and `ai_model`. The input dict is not modified.
  `ai_model` is `None` for rules, budget, and frozen film.

**Harness.** `TextSession` calls `_with_transparency`, which calls
`attach_ai_transparency`. Money refusals and other local lines are logged
with the model not invoked, so `ai_generated` is false. Fake-LLM replies
use source `fake`. Gemini replies use source `gemini` and
`GEMINI_MODEL` (default in `voice_ai/app/llm.py` when the environment
variable is unset). The key itself is never written into the turn log.
`voice_ai/app/signatures.py` `redact_secrets` strips tokens from log lines.

**Fallback provider.** On `a1d0653`, `FallbackLLMProvider` in
`voice_ai/resilience/fallback.py` sets the same three fields for the
primary, the secondary, and the canned Captain line (`CANNED_SOURCE =
"canned-captain"`, `CANNED_CAPTAIN_EN` / `CANNED_CAPTAIN_FR`). A timeout
or an exception before the first token tries the next provider. If both
fail, the canned line is spoken. `tests/resilience/test_fallback.py`
covers that ladder, including
`test_gemini_labels_do_not_require_a_network_call`.

**Eval.** Invariant `f` ("Short spoken sentences and AI transparency")
checks that every scored turn is labeled and that sentences stay within
`MAX_SPOKEN_CHARS` (160, the same limit as `split_short_sentences`).

| Test | What it locks |
|---|---|
| `tests/naviguide/test_ai_transparency.py::test_is_ai_generated_source` | Vendored source list |
| `tests/naviguide/test_ai_transparency.py::test_enrich_llm_payload_adds_flags` | Vendored payload flags |
| `tests/naviguide/test_ai_transparency.py::test_local_fallback_and_empty_text_are_not_generated` | `+local` and empty text |
| `tests/naviguide/test_ai_transparency.py::test_transparency_fields_rules` | Rules source is not generated |
| `tests/naviguide_ext/test_transparency.py::test_gemini_sources_are_ai_generated` | Gemini is generated |
| `tests/naviguide_ext/test_transparency.py::test_non_ai_sources_stay_false` | Rules, budget, local |
| `tests/naviguide_ext/test_transparency.py::test_frozen_film_narration_sources_are_not_ai` | Film playback is not a live generation |
| `tests/naviguide_ext/test_transparency.py::test_frozen_film_fixture_provenance_is_not_a_live_generation` | Fixture `_source` blurb |
| `tests/naviguide_ext/test_transparency.py::test_gemini_turn_fields_and_distinct_model_id` | `ai_generated`, `ai_source`, `ai_model` |
| `tests/naviguide_ext/test_transparency.py::test_attach_uses_answer_or_content_and_ignores_non_dicts` | `attach_ai_transparency` |
| `tests/harness/test_session.py::test_turn_log_carries_ai_transparency_for_fake_and_gemini` | Harness log fields |
| `tests/eval/test_eval.py::test_baseline_scorecard_is_green_and_deterministic` | Invariant `f` on the fake-LLM grid, on `d61cddf` |

## C7 submitted-repo isolation

C7: this submitted repository does not call the other submitted expedition
sites at runtime. The forbidden hosts are exactly:

- `naviguide.fr`
- `escales.naviguide.fr`
- `blueintelligence.online`

Film chapters are the embedded copy in `voice_ai/worker/film_data.py`.
Sea state and wind are direct Open-Meteo snapshots, written off the call.
The voice plane reads the JSON files. It does not open those three hosts,
and it does not open Open-Meteo either. Open-Meteo is reached only by
`voice_ai.worker`, and only for the two GET URLs below.

**Worker allowlist.** `assert_public_upstream(method, url)` in
`voice_ai/worker/snapshot.py` allows a request only when all of these hold:

- method is `GET`
- scheme is `https`
- no username, password, or explicit port
- host and path are one of `marine-api.open-meteo.com` `/v1/marine` or
  `api.open-meteo.com` `/v1/forecast`

Anything else raises `UpstreamViolation`. The error text does not repeat
the URL. `_get_json` calls `assert_public_upstream` before `client.get`.
`NAVIGUIDE_BASE_URL` in `.env.example` is not read by the worker as a
request target. `tests/worker/test_snapshot.py::test_runs_never_request_forbidden_hosts`
sets that variable to a `naviguide.fr` URL with userinfo and still sees
only Open-Meteo traffic.

**Call-path readers.** These modules open no socket and import no HTTP
client. They call `read_snapshot` or read a file shipped in the package:

| Module | Read |
|---|---|
| `voice_ai/harness/snapshots.py` `load_snapshot_facts` | `SNAPSHOT_DIR` or `voice_ai/harness/fixtures/` |
| `voice_ai/persona/film.py` `FilmNarration` | `film_chapters.{en,fr}.json` on disk |
| `voice_ai/narration/controller.py` `LiveNarration.load` | the same two film files only (`7979ee7`) |
| `voice_ai/tools/snapshots.py` `read_local_snapshot` | `read_snapshot` (`5965720`) |
| `voice_ai/tools/catalog.py` `load_expedition` | `voice_ai/tools/data/expedition.json` |
| `voice_ai/actions/` | in-memory SMS and handoff records (`8616aa8`) |
| `voice_ai/resilience/` | local JSON, SQLite, or process memory (`a1d0653`) |

**Eval net guard.** `voice_ai/eval/netguard.py` `install_net_guard` patches
sockets, `httpx`, and `urllib.request` for the duration of
`run_evaluation`. `host_is_submitted` is true for the three domains and
their subdomains. `SUBMITTED_URLS` in `voice_ai/eval/grid.py` are passed
only to `assert_public_upstream`. They are not requested.
Invariant `e` ("Stale-snapshot honesty and submitted domains") is critical.
`_domain_case` in `voice_ai/eval/runner.py` requires GET and POST of each
submitted URL to raise `UpstreamViolation`, and requires
`guard.network_calls == 0` and `guard.forbidden_calls == 0`.

| Test | Branch | What it locks |
|---|---|---|
| `tests/worker/test_snapshot.py::test_public_upstream_allowlist_rejects_other_calls` | `4cebfd9` | The three hosts, POST, userinfo, and a non-default port are refused. The two Open-Meteo GETs are allowed. |
| `tests/worker/test_snapshot.py::test_worker_sources_do_not_name_forbidden_hosts` | `4cebfd9` | Worker sources do not contain the three hostnames |
| `tests/worker/test_snapshot.py::test_runs_never_request_forbidden_hosts` | `4cebfd9` | A run with `NAVIGUIDE_BASE_URL` set still does not request them |
| `tests/worker/test_snapshot.py::test_missing_position_writes_films_without_http` | `4cebfd9` | Film files are written with no client when position is missing |
| `tests/worker/test_snapshot.py::test_default_endpoints_and_user_agent` | `4cebfd9` | The two Open-Meteo URLs and the user agent |
| `tests/harness/test_session.py::test_fake_session_does_not_open_http` | `4cebfd9` | A fake harness session opens no HTTP client |
| `tests/narration/test_playback.py::test_package_does_not_import_a_network_client` | `7979ee7` | Narration imports no network client |
| `tests/narration/test_playback.py::test_only_film_chapter_files_are_read` | `7979ee7` | Only the two film JSON files are read |
| `tests/tools/test_isolation.py::test_tool_sources_do_not_name_forbidden_hosts_or_urls` | `5965720` | Tool sources do not name the three hosts |
| `tests/tools/test_isolation.py::test_tool_sources_do_not_import_network_modules` | `5965720` | No `httpx`, `socket`, `twilio`, or similar import |
| `tests/tools/test_isolation.py::test_running_the_tools_does_not_open_a_client_or_socket` | `5965720` | Running the five tools opens nothing |
| `tests/tools/test_isolation.py::test_tools_do_not_touch_another_directory` | `5965720` | Reads stay under the snapshot dir and the vendored catalog |
| `tests/tools/test_snapshots.py::test_snapshot_urls_are_not_copied` | `5965720` | Upstream URLs are not copied into tool results |
| `tests/actions/test_sms_link.py::test_actions_package_does_not_perform_network_io` | `8616aa8` | Actions package performs no network I/O |
| `tests/resilience/test_boundaries.py::test_resilience_sources_do_not_call_the_network` | `a1d0653` | Resilience sources do not call the network |
| `tests/eval/test_eval.py::test_baseline_scorecard_is_green_and_deterministic` | `d61cddf` | Invariant `e` is green and the net guard sees zero calls |

## Adjacent controls

These are enforced and tested. They are not substitutes for the six
guardrails above.

| Control | Module | Test |
|---|---|---|
| Twilio signature on `POST /twiml` | `voice_ai/app/signatures.py` `signature_is_valid`; `voice_ai/app/main.py` `_require_twilio_signature` | `tests/app/test_signatures.py` |
| Per-call WebSocket token, single use, expiry | `voice_ai/app/relay.py` `CallTokenStore` | `tests/app/test_relay.py::test_missing_token_is_rejected`, `test_invalid_token_is_rejected`, `test_spent_token_cannot_open_a_second_socket`, `test_expired_token_is_rejected` |
| Secret redaction in logs | `voice_ai/app/signatures.py` `redact_secrets` | `tests/app/test_signatures.py::test_redact_secrets_hides_call_tokens`, `tests/test_server_log.py` |
| Crew-note and callback redaction | `voice_ai/actions/redact.py` `redact_pii`, `scrub_summary` | `tests/actions/test_handoff.py` on `8616aa8` |
| SMS allowlist and per-call budget | `voice_ai/actions/sms.py` `ALLOWLISTED_URLS`, `DEFAULT_SMS_PER_CALL = 3` | `tests/actions/test_sms_link.py::test_non_allowlisted_urls_are_rejected`, `test_default_budget_allows_three_messages_per_call` |
| Barge-in drops ghost tokens | `voice_ai/app/relay.py` interrupt path | `tests/app/test_barge_in_language.py::test_websocket_interrupt_drops_ghost_tokens_and_trims_history`, `tests/app/test_relay.py::test_interrupt_cancels_the_in_flight_stream` |
