# VA-29 School outreach quiz

Voice quiz for callers and school classes. Three questions, English or French.
The lines are short spoken sentences. There is no markdown and no web address
in the speech.

The quiz lives in `voice_ai.outreach`. It does not change the Captain
orchestrator. A call layer passes a caller hash and the caller's words, or a
keypad digit, into `ExpeditionQuizEngine`. The same engine runs the offline demo.

## Official facts

Speech stays inside the P0-3 logbook:

| Fact | Value spoken in the quiz |
|---|---|
| Official departure | 15 May 2027 (`2027-05-15`) |
| Official route | 38747 nautical miles, the same figure as 38,747 NM |
| Crew | 6 |
| Stopovers | Marine conservation |
| 2026 | The 2026 virtual simulation, a film, not the departure |

The route is spoken as `38747`, without a thousands separator, so the number
guard can match the digits to the logbook. The 2026 film is never called the
real departure.

## Class or caller

1. Start with a 64-character lowercase SHA-256 caller hash. A raw phone number
   is rejected, and the error does not repeat it.
2. `start` speaks a welcome and question 1.
3. Answer with words, or with keypad `1`, `2`, or `3`. The digit follows the
   spoken order: first choice, second choice, third choice. The prompt does
   not read those digits aloud.
4. The reply says whether the choice matches the logbook, then asks the next
   question.
5. After question 3, the caller hears the score out of 3 and the official
   facts again.
6. `quit` or `pause` holds the quiz. `resume` repeats the same question.
   The score is kept. Switching language does not reset it.

Voice commands, said on their own: `start`, `commencer`, `quit`, `pause`,
`stop`, `quitter`, `resume`, `reprendre`, `speak french`, `parlez français`,
`speak english`, `parlez anglais`.

## Answer key

| Question | Key 1 | Key 2 | Key 3 |
|---|---|---|---|
| Departure | The date is still open | 15 May 2027 | The 2026 virtual simulation |
| Route | A short coastal passage | The distance is not in the logbook | 38747 nautical miles |
| Crew and stopovers | A crew of 6, marine conservation | A solo passage, no conservation work | The crew size is unknown |

The correct column is key 2, then key 3, then key 1.

## Why a figure cannot slip through

Each spoken segment is passed through `spoken_guard.filter_numbers` before it
is returned. The quiz calls that function from `voice_ai.naviguide_ext.guard`,
the same function `guard_spoken_reply` uses before the Captain speaks. Digits
and spelled-out numbers are both checked, in English and in French.

The facts dictionary is the one for that segment:

- A departure line may use 15 May 2027, and 2026 only inside the virtual-simulation sentence.
- A route line may use 38747 and no other distance.
- A crew line may use 6.
- A score line may use the score and the question count, 3, and not the route length.

A sentence that fails the check is dropped. If nothing is left, the caller
hears a line with no figures. Replies are fixed sentences. The caller's words
are not copied back, so a phone number in the answer is not spoken.

## Offline demo

From the repository root:

```
python -m voice_ai.outreach --lang en --demo
python -m voice_ai.outreach --lang fr --demo
```

The demo hashes the public label `va-29-school-demo`. It does not take a phone
number, it does not open a socket, and it does not take a payment. Keypad
digits in this quiz choose an answer. They are not a payment.
