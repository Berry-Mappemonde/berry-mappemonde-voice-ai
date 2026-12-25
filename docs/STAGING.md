# Staging on a Mac

Staging runs the Captain on Hamid's Mac against Hamid's own Twilio account. It reaches Twilio through a free Cloudflare quick tunnel. Production stays on Render with Clément's account and its $20 cost guard. Use staging for the heavy testing: browser calls on `/call`, barge-in, and the speaking-rate check below. Production credit is kept for the demo recording and judges' calls.

Secrets live only in `.env.staging` on the Mac. That file and the `.staging/` folder are git-ignored. `scripts/staging.sh` prints setting names, never their values.

## One-time setup

### Twilio (staging account)

1. Redeem the hackathon promo code: Billing → Overview → Add more funds → Redeem promo code. Conversation Relay doesn't work on a trial account.
2. Voice → Settings → Privacy & Security: accept the predictive and generative AI/ML addendum. Conversation Relay stays off until this is saved.
3. Check ElevenLabs is enabled for the account. A call that fails with error 64101 means it isn't.
4. Buy one US local number.
5. Create a TwiML App. Leave its Voice URL empty for now: the script prints it.
6. For browser calls only: Account → API keys → create a Standard key. Copy the SID (`SK…`) and the secret. The secret is shown once.
7. Clément and Hamid invite each other as Administrator: Account settings → User management.

### This Mac

```bash
brew install cloudflared
cd ~/Developer/berry-mappemonde-voice-ai
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
cp .env.staging.example .env.staging
```

Fill in `.env.staging`:

- the Account SID, auth token, number, TwiML App SID and (for browser calls) API key from the staging account
- the same number as `PSTN_WELCOME_MENU_NUMBER` to hear the welcome menu, or blank to start calls directly
- a Gemini key of your own from Google AI Studio
- the same two ElevenLabs voice IDs production uses

## Each session

```bash
scripts/staging.sh
```

The script:

1. starts the tunnel
2. sets `PUBLIC_BASE_URL` to the tunnel's `https://….trycloudflare.com` address
3. fetches the film and weather once
4. starts the Captain on `127.0.0.1:8000`, logging to `.staging/captain.log`

It prints the URL to paste into the TwiML App's Voice Request URL (HTTP POST). Then point the number's "A call comes in" setting at that TwiML App.

The address changes on every run. To have the script update the TwiML App itself, set `STAGING_UPDATE_TWIML_APP=1` in `.env.staging`. It sends the Account SID and auth token to Twilio's API on curl's standard input, not on its command line.

With `WEBRTC_ENABLED=true`, browser calls work at the printed `/call` address, and the script also checks the TwiML App SID and the API key are filled in. It allows that origin and trusts the tunnel on `127.0.0.1`. Cloudflare's edge adds the caller's address to `X-Forwarded-For`, so each browser gets its own five-a-minute limit. Turnstile is skipped off Render when `WEBRTC_ALLOW_UNVERIFIED_TURNSTILE=1`.

Ctrl-C stops the Captain and the tunnel.

## Speaking-rate check

Two numbers in the code assume how fast the ElevenLabs voice speaks:

- **15 characters a second** (`FILM_ESTIMATE_CPS`) sizes the 2, 3, 5 and 10 minute story editions.
- **150 words a minute** (`DEFAULT_WORDS_PER_MINUTE`) paces the story ahead of playback.

If the real voice is slower, a story runs past its length and the pacer sends too far ahead. If it is faster, the story ends early and there can be gaps between sentences.

Every barge-in logs one line with the language, whether the story was playing, and how many characters and words Twilio had played in how many milliseconds. It never logs the words. To measure:

1. Call staging and ask for the story in English.
2. Cut in at least five times, each partway through a sentence that has been playing for a few seconds. The story goes out one sentence at a time, and Twilio reports what it had played of the current sentence, so cutting in just as a sentence starts gives a sample too short to count.
3. Do the same in French.
4. Run the report:

```bash
.venv/bin/python -m voice_ai.speech_timing .staging/captain.log
```

Log lines from every run are kept in `.staging/captain.log`, so the English and French samples can come from different sessions.

It passes a language when both rates are within ±10 per cent. It exits 0 on pass, 1 on fail, and 2 when there isn't enough data: at least five barge-ins of two seconds or more, and thirty seconds heard in total. It also prints the spread of the per-barge-in rates and how long a full 5-minute edition really plays. Pauses between sentences count as speaking time, which is what an edition's length needs. The characters counted are the spoken text, with dates and numbers already written out as words.

Twilio's documentation doesn't define exactly what `durationUntilInterruptMs` measures from, so check the method once before trusting it. Time one 5-minute edition by ear from start to finish, and compare it with the report's estimate. If the two disagree, or the spread is wide, don't change anything on the report alone.

A confirmed fail means the constant should move to the measured value. That changes how long every edition plays, so agree it with Clément first.

## Costs

The staging `.env` example keeps calls short: 300 s per call, 30 minutes a day, one call at a time, and a $10 cost cap.

On a US number, inbound minutes, Conversation Relay and ElevenLabs are all billed per minute. Check Twilio's pricing pages before a long session. A crew transfer to a French mobile costs more per minute, so `CREW_DIAL_NUMBER` stays empty unless that is what you are testing.
