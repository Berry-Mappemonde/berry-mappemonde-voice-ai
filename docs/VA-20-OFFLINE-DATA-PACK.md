# VA-20 offline expedition knowledge pack

The Captain can answer expedition questions from a curated dataset that
lives in this repository. `voice_ai.offline_pack` loads that dataset and
ranks it with a deterministic BM25 and keyword retriever. A call does not
fetch a page, open a socket, or take a payment.

Import the package as `voice_ai.offline_pack`. The modules and
`knowledge.json` sit in `voice_ai/offline_pack/`.

## Provenance

`knowledge.json` is local authored data. Its `copied_from` field is
`voice_ai/tools/data/expedition.json`, the vendored expedition plan already
in this repository. From that file the pack copies:

- the 19 calls, in order, with role, transport, berth, stay, and the
  simulated approach distance when the call is by sea
- the marine-project names and the project distances listed on those calls

Ocean paragraphs are geographic background (trade winds, reef waters,
cyclone season, and the ocean basins the route crosses). They are not a
live position, a forecast, or a measured wind. They quote no distance.
Safety cards are general seamanship for a crew of 6. They are not a
substitute for the skipper on deck.

Seven association sheets hold texts that the association approved. Their
sources are in [a public note](enterprise-ai/association-sources.md).

Nothing in the pack is downloaded. The loader reads `knowledge.json` by an
absolute path, so the working directory does not matter. The loader rejects
a dataset that contains a URL scheme or an `@` address. It also rejects a
title or a text that reads out a web or mail address, written or spelled. The
one exception is the association's contact, spelled out in `association-contact`.

## P0-3 invariants

These figures are checked when the dataset loads, and again by
`tests/offline_pack/test_invariants.py`.

| Fact | Value | How it is spoken |
|---|---|---|
| Official departure | `2027-05-15` | "15 May 2027" / "15 mai 2027" |
| Official route | `38747` nautical miles | "38747 nautical miles" / "38747 milles nautiques" |
| Crew | `6` | "The expedition crew is 6 people." / "L'équipage de l'expédition compte 6 personnes." |
| Simulated approach sum | `39384` nautical miles | only as the sum of the 2026 virtual-simulation legs, and the same sentence says it is not the official route |
| Embedded NAVIGUIDE film | 2026 virtual simulation | never the real departure |

`38,747` and `39,384` are the same integers written with a thousands
separator. Spoken lines and the facts dict use `38747` and `39384`, because
the number guard reads `38,747` as a decimal. The retriever still accepts a
query written `38,747`: the tokenizer glues that group back to `38747`.

The sum `39384` is the total of the vendored sea-leg `approach_nm` values.
It is not `route_nm`. Project distances are a third set of figures. A
conservation card says those distances are not the official route, and it
does not call them the 2026 simulation sum.

Every stored sentence that contains `2026` also contains `virtual
simulation` or `simulation virtuelle`. The film card says the 2026 virtual
simulation is not the real departure, and that a "today the boat is..."
line is not a live position. It also says that the Captain is in simulation
mode until confirmed departure. The official departure card does not mention
2026. The hackathon deadline is 25 January 2027, and that card says the
deadline is not the departure.

## Dataset

`schema_version` is `2`. Each passage has an id, a topic, an English and a
French title, both texts, keyword lists, and a `facts` object. Topics are
`expedition`, `stopover`, `oceanography`, `conservation`, `safety`,
`transparency`, `hackathon`, `film`, and `association`.

Version 2 adds [record provenance](enterprise-ai/passage-sources.md).
The catalog fields `source`, `status` and `date` stay outside ranking,
spoken text and allowed numbers. The loader accepts older version 1
exports only through an explicit path. Those records have an empty
source and date and default to draft. They need no association sheet.

The `association` topic has exactly seven sheets: `association-identity`,
`association-bureau`, `association-membership`, `association-school-exchange`,
`association-twinning`, `association-living-lab` and `association-contact`.
The source of a sheet is the section with its ID in the public note. The two
languages must speak the same figures, and those figures must be the ones in
`facts`. A key that ends in `_fr` or `_en` applies to one language: only the
French sheet names the law of 1901. The loader also refuses a sheet that drops
the departure condition, the rolling year, the payment refusal, the reciprocal
exchange or the spelled contact.

The stopover overview lists the calls by name and has no digits. Each of
the 19 calls has its own card. Sea approaches are introduced with "In the
2026 virtual simulation" / "Dans la simulation virtuelle de 2026", then a
sentence that the approach is a simulation leg and not the official route.
Flight calls say the simulation lists no sea approach. No card gives an
arrival date, because the plan's dates assume a confirmed departure.

Transparency cards state that the Captain is software, that a figure is
spoken only when it is already in the facts, and that the Captain never
takes a payment, a pledge, a card, a PayPal action, or a donation by voice
or by keypad. The pack has no path that collects money.

## Retriever

`OfflineKnowledgeRetriever` builds one in-memory Okapi BM25 index. IDF is
`ln(1 + (N - df + 0.5) / (df + 0.5))`. `k1` is `1.5` and `b` is `0.75`.
Titles are indexed twice. Keywords add a fixed overlap bonus, and a
multi-word keyword that appears in the query adds a phrase bonus. There is
no stemmer and no random tie break.

Each passage is indexed in English and in French. `retrieve` (also
`search`) returns the top `k` cards. Every hit keeps `text_en` and
`text_fr`. `text` is the side that won.

- `language=None` ranks both sides and keeps the higher score. A tie keeps
  English.
- `language="en"` or `"fr"` (also `en-US`, `fr_FR`) multiplies that side by
  `LANGUAGE_BOOST` (`1.25`). With `filter_language=True` (the default) the
  other side cannot win, but both texts stay on the hit.
- `filter_language=False` keeps the boost and still allows the other side
  to win if its raw score is higher.

An empty query returns no passages. The facts dict is still present.

## Spoken-guard compatibility

`voice_ai.naviguide.spoken_guard.filter_numbers` drops a sentence whose
digits, or spelled numbers when `spelled=True`, are not already in the
facts object. `voice_ai.naviguide_ext.guard.guard_spoken_reply` calls that
filter with spelled numbers on.

`RetrievalResult.facts` is the allow-list for the hits just returned:

- Top-level fields are `speech_base_facts()`: departure `2027-05-15`,
  official route `38747`, crew `6`, the boat name, and
  `payment_by_phone: false`. A safety answer may repeat those official
  figures. It may not introduce `2026` or `39384`.
- `facts["passages"]` holds the facts of the hits only. The route card is
  the passage that carries `simulated_approach_nm` `39384` and
  `simulation_year` `2026`, so those numbers become speakable only when
  that card (or another card that already frames them) was retrieved.

In a free reply, `voice_ai.persona.guard.guard_spoken_reply` also reads
dates whole. A card that gives a date the Captain may say must record it in
its facts as `YYYY-MM-DD`, as `hackathon-deadline` does with
`"deadline_date": "2027-01-25"`. Separate day and year fields are not
enough: the sentence would be refused.

`official_facts()` is the full P0-3 record, including `39384` and `2026`.
Pass it to the guard only for a briefing that uses the framed sentences.
`grounded_answer(result, language)` joins the chosen language and runs
`filter_numbers(..., spelled=True)`.

```python
from voice_ai.offline_pack import OfflineKnowledgeRetriever, grounded_answer
from voice_ai.naviguide_ext.guard import guard_spoken_reply

found = OfflineKnowledgeRetriever().retrieve("official route", k=1, language="en")
text, dropped = grounded_answer(found, "en")
assert dropped == 0
guarded = guard_spoken_reply(text, found.facts, lang="en")
assert guarded.dropped_count == 0
```

The loader runs the same check on every stored sentence, in both
languages, with spelled numbers off and on. A sentence the pack did not
store, such as "The real departure is in 2026." against a departure-only
result, is dropped. "We saw forty-two dolphins." is dropped. "The crew is
six." is kept, because the crew count 6 is in the speech base.

## Bilingual retrieval examples

`tests/offline_pack/test_retrieval.py` locks these top hits. `k` is 3.
The language column is the `language` argument.

| Query | Language | Top passage |
|---|---|---|
| official departure date | en | `official-departure` |
| date de départ officielle | fr | `official-departure` |
| quand part l'expédition | fr | `official-departure` |
| 38747 | either | `official-route` |
| 38,747 nautical miles | en | `official-route` |
| 39384 | en | `official-route` |
| crew count | en | `official-crew` |
| effectif équipage | fr | `official-crew` |
| virtual simulation film | en | `film-simulation` |
| simulation virtuelle film | fr | `film-simulation` |
| Ajaccio Corsica | en | `stop-ajaccio` |
| Pointe-à-Pitre Guadeloupe | fr | `stop-pointe-a-pitre` |
| list the stopovers | en | `stopover-overview` |
| trade winds Atlantic | en | `ocean-atlantic` |
| alizés Atlantique | fr | `ocean-atlantic` |
| cyclone Mayotte | en | `ocean-indian` |
| damselfish corals | en | `conservation-pointe-a-pitre` |
| 10000 children corals | en | `conservation-noumea` |
| lifejacket harness jackline | en | `safety-harness` |
| homme à la mer | fr | `safety-mob` |
| VHF channel 16 | en | `safety-distress` |
| donate card paypal | en | `transparency-payment` |
| spoken number guard | en | `transparency-numbers` |
| êtes-vous humain | fr | `transparency-identity` |
| Twilio Voice AI Hackathon | en | `hackathon-mission` |
| date limite de dépôt | fr | `hackathon-deadline` |
| Is this a simulation? | en | `film-simulation` |
| Où est basée l'association ? | fr | `association-identity` |
| Who is the treasurer? | en | `association-bureau` |
| Comment devenir membre ? | fr | `association-membership` |
| Tell me about the school exchange. | en | `association-school-exchange` |
| C'est quoi les jumelages ? | fr | `association-twinning` |
| What is the Living Lab? | en | `association-living-lab` |
| Quelle est votre adresse mail ? | fr | `association-contact` |

With `language` omitted, "official departure date" returns the English side
and "date de départ officielle" returns the French side of the same card.

## What this pack does not do

- It does not call `naviguide.fr`, `escales.naviguide.fr`,
  `blueintelligence.online`, or any other host. The modules do not import
  `socket`, `httpx`, or `urllib`.
- It does not collect a payment, a pledge, a card, a donation, or a keypad
  code. A payment question retrieves the refusal card.
- It does not store secrets, tokens, or a caller's number. The only address is
  the association's public contact, spelled out in words.

`tests/offline_pack/test_isolation.py` blocks `socket`, `httpx`, and
`urllib` for a retrieval, scans `voice_ai/offline_pack/` for the forbidden
hosts and for `http://` / `https://`, and checks that a search does not
open a file or write the working directory.
