# Offline passage provenance

The [bilingual pack](../../voice_ai/offline_pack/knowledge.json) has 53 records.
Each date is the Git author date of the passage text, 2026-12-02, from
`b2cafd9fa0a794baa5bbd25c053c5d0d9091ba4d`. It conveys no editorial approval.
Update it when the text changes. The catalog has 49 drafts and four superseded
records. No record has been promoted to validated by this change.

## What the source establishes

33 records have a local evidence pointer. Each points to the
[public expedition plan](../../voice_ai/tools/data/expedition.json).
The fragment selects a field or a group by stable identifier.

| Selector | Records | Evidence |
| --- | ---: | --- |
| `#stops/id=<id>` | 19 | One call and its recorded attributes |
| `#projects/stop_id=<id>` | 9 | Projects grouped by approach, with names and distances |
| `#stops` | 1 | Ordered calls for the overview |
| `#boat`, `#crew_count`, `#route_nm`, `#departure_date` | 4 | The primary field for each card, with vessel type and simulation figures in the same plan |

These are sources for the data used in the text. They cannot certify every
sentence or guarantee that a plan is current. Four records containing fixed
departure wording are flagged `superseded` for editorial review:
`official-departure`, `stop-la-rochelle`, `film-simulation` and
`hackathon-deadline`. This flag does not change the voice path. The
current call can still speak that wording.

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
