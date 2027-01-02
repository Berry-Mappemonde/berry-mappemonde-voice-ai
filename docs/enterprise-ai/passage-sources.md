# Offline passage provenance

The [bilingual pack](../../voice_ai/offline_pack/knowledge.json) has 60 records.
Seven are about the association and have [their own note](association-sources.md).
This page covers the other 53. The date is that of the passage text. It conveys
no editorial approval. Update it when the text changes.

- 31 records carry the Git author date 2026-12-02, from
  `b2cafd9fa0a794baa5bbd25c053c5d0d9091ba4d`.
- Four records were corrected on 2026-12-27 so that the departure stays
  conditional: `official-departure`, `stop-la-rochelle`, `film-simulation` and
  `hackathon-deadline`. The first two have a source and are validated.
- The 18 calls after La Rochelle were revised on 2026-12-28. They give no
  arrival date, because the plan's dates assume a confirmed departure.

The other 51 records are drafts. No record is superseded.

## What the source establishes

33 records have a local evidence pointer. Each points to the
[public expedition plan](../../voice_ai/tools/data/expedition.json).
The fragment selects a field or a group by stable identifier.

| Selector | Records | Evidence |
| --- | ---: | --- |
| `#stops/id=<id>` | 19 | One call and its recorded attributes, except its arrival date |
| `#projects/stop_id=<id>` | 9 | Projects grouped by approach, with names and distances |
| `#stops` | 1 | Ordered calls for the overview |
| `#boat`, `#crew_count`, `#route_nm`, `#departure_date` | 4 | The primary field for each card, with vessel type and simulation figures in the same plan |

These are sources for the data used in the text. They cannot certify every
sentence or guarantee that a plan is current.

## Missing evidence

20 sources are empty. A topic match, the pack's general provenance or an
isolated number in common does not establish where the passage came from.

| Group | Passage IDs |
| --- | --- |
| Simulation | `film-simulation` |
| Ocean background | `ocean-mediterranean`, `ocean-atlantic`, `ocean-caribbean`, `ocean-guiana-north`, `ocean-pacific`, `ocean-indian`, `ocean-return` |
| Safety | `safety-watch`, `safety-harness`, `safety-mob`, `safety-weather`, `safety-fire`, `safety-distress`, `safety-limits` |
| Transparency | `transparency-identity`, `transparency-numbers`, `transparency-payment` |
| Contest | `hackathon-mission`, `hackathon-deadline` |

Run `pytest tests/offline_pack` to check the pointers against the public data,
the list above, the number guard and retrieval behavior. List outstanding IDs
from the repository root with:

```sh
python -c 'from voice_ai.offline_pack import load_knowledge; print(*(p.id for p in load_knowledge().passages if not p.source), sep="\n")'
```

After the contest, the pack, loader and checks can move together to
CAPTAIN-APP. Keep a frozen copy of the submitted public version here.
