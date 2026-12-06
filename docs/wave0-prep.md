# Wave 0, avant le 9 décembre

Notes de lecture seulement. Aucune branche de la PR #61 ni de la PR #19 n'a été modifiée. Les PR ouvertes #66 et #67 non plus.

La fenêtre : office hours Twilio le 8 décembre, puis le gel Wave 0 le 9 décembre. Ce document dit où en est `/twiml`, ce que montrent #61 et #19, et les questions à poser le 8.

## `/twiml`

`GET` et `POST /twiml` sont dans `voice_ai/orchestrator/app.py` (`twiml_endpoint`).

1. La signature Twilio est obligatoire. Sans `TWILIO_AUTH_TOKEN`, ou avec une signature absente ou fausse, la route répond 403. Le numéro de l'appelant n'est pas écrit dans ce journal.
2. L'admission passe ensuite par `admission_block_reason`. Un refus renvoie le TwiML d'indisponibilité (`Say` en anglais, `Say` en français, `Hangup`), sans jeton et sans `ConversationRelay`. Les motifs sont : `KILL_SWITCH`, garde de coût absente, garde déjà enclenchée, plafond à zéro, état illisible, usage d'appel non configuré, ou plafond quotidien / concurrence déjà atteint.
3. Sinon la route lit `lang`, `mode` et `duration`, émet un jeton à usage unique, et construit le TwiML `ConversationRelay`.
4. Le WebSocket `/ws` reprend les mêmes motifs d'arrêt sur un appel déjà ouvert. Le minuteur par défaut est maintenant 900 secondes. La garde de coût et `KILL_SWITCH` peuvent couper avant ce délai. Aucun appel Twilio réel n'a été passé pour le vérifier.

À déployer avec cette branche : `MAX_CALL_SECONDS=900` dans le blueprint. Le film français fait 742 secondes. Le plafond dur reste 922 secondes (film + marge questions). Le plancher de 900 secondes ne désarme pas la garde.

## PR #61, appel navigateur

Fusionnée le 5 décembre 2026 dans `dev/voice-ai` (`feat/webrtc`, 12 fichiers). Relue sur le code déjà dans `dev/voice-ai`, pas sur la branche.

- `WEBRTC_ENABLED` vaut `false` par défaut. Tant qu'il reste faux, `/call` et `/webrtc/token` répondent 404.
- L'ordre des contrôles sur `/webrtc/token` : blocage d'appel (kill switch, garde de coût) avant la signature, liste d'origines, 5 requêtes par minute, Turnstile optionnel, puis signature locale HS256. Le jeton est sortant seulement, lié au TwiML App, identité `web_<hex>`.
- Le plafond de débit lit la dernière entrée de `X-Forwarded-For`, et seulement si le pair TCP est dans `WEBRTC_TRUSTED_PROXY_CIDRS`.
- Le code actuel lit `TURNSTILE_SECRET_KEY`. La description de la PR parlait encore de `TURNSTILE_SECRET`, et d'un jeton de cinq minutes. Le TTL réel est la durée maximale d'appel plus 120 secondes, plafonné à 1200 secondes.
- Un appelant `client:` n'envoie pas de SMS, n'ouvre pas de ticket d'équipage, et n'écrit pas de mémoire d'appelant (`captain.py`).
- Avant d'allumer la page : clé API Twilio, secret, SID du TwiML App, `WEBRTC_ALLOWED_ORIGINS`, puis `WEBRTC_ENABLED=true`. L'audio réel n'a pas été vérifié contre Twilio.

## PR #19, carte

Fermée le 5 décembre 2026, non fusionnée. Tête `feat/va-16-live-map-ui`, base enregistrée `dev/voice-ai`, 153 fichiers, environ +23569 / −33. GitHub la marque mergeable. Ce n'est pas une raison de la fusionner : la description dit qu'elle empile encore #18, et le diff reste celui d'une carte entière.

Ce que la PR décrit, sans que cette branche l'ait repris :

- `GET /ui` et `GET /` : une page HTML, CSS, SVG et JS inline. Pas de CDN.
- `GET /api/expedition` lit la route, les ports et les chapitres depuis les fichiers locaux.
- La carte suit `MapSyncProtocol` sur `EventSource('/events')`.
- Les faits restent ceux du P0-3 : départ 2027-05-15, 38 747 milles, équipage de 6. Le film 2026 est la simulation virtuelle, pas la télémétrie du bateau.
- Pas d'action de paiement. L'essai Chrome cité dans la PR était local.

Avant toute réouverture : rebaser sur `dev/voice-ai` actuel et relire le diff réel. Ne pas la fusionner telle quelle pour le 9 décembre.

## Questions pour l'office hour du 8 décembre

À poser en anglais.

1. Conversation Relay: is there a platform session limit below 15 minutes? Our hangup is 900 seconds so a 742-second French film can finish. If the edge closes the websocket earlier, what is the limit and the close code?
2. Usage triggers: our price webhook latches a cost guard and we then close an active Conversation Relay socket ourselves. Is the trigger delivered during the call or only after it, and what is the supported way to stop media spend on the call that is already up?
3. One TwiML App serves PSTN and the browser Voice SDK. When `From` is `client:web_…`, is `POST /twiml` still a signed webhook, and which parameters must we echo for the call to stay up for 15 minutes?
4. Access Token TTL: we sign an outgoing-only grant for the longest call plus 120 seconds, capped at 1200 seconds. If `exp` passes while Conversation Relay is connected, does the Voice SDK or the TwiML App tear the call down?
5. `<ConversationRelay>` custom parameters (`lang`, `mode`, `duration`): what is the size cap, and do they survive a reconnect on the same CallSid? We reschedule the hangup from `duration` after `setup`.
6. On Render, is the client IP always the last `X-Forwarded-For` entry? We trust that entry only when the socket peer is in an explicit proxy list. Twilio's own webhook path must not be given the same rule.
7. For a 12-minute narration, should we stream `text` tokens continuously, and is there a maximum utterance length or a silence timeout that would drop the call while the caller listens?
8. When `/twiml` returns `Say` plus `Hangup` because the cost guard is latched, is that the supported refusal before Conversation Relay connects, and does that refusal still bill a voice minute?
