# R5 — Moteur de condensation narrative

Le paquet `voice_ai.narrative` prépare le film parlé sans appel réseau. Il
raccourcit un texte déjà écrit, le met en cache sur disque, et aligne le film
de 2026 sur le calendrier officiel de 2027.

## Deux distances, deux calendriers

| Fait | Valeur | Rôle |
|---|---|---|
| Départ officiel | `2027-05-15` (15 mai 2027) | expédition réelle |
| Route officielle | `38747` milles nautiques | un seul total, non découpé |
| Équipage | `6` | expédition officielle |
| Film | simulation virtuelle de 2026 | 18 chapitres |
| Somme des approches simulées | `39384` milles nautiques | ce n'est pas la route officielle |

Le texte intégral se termine par la phrase encadrée : dans la simulation
virtuelle de 2026, aujourd'hui, le bateau est à La Rochelle. Une date de 2026
dans un chapitre est cette simulation. L'horloge du film est l'horloge
officielle reculée d'un an : le départ simulé est le 15 mai 2026, le départ
officiel reste le 15 mai 2027.

Les 18 chapitres (`leg-0` à `leg-17`) sont lus dans
`voice_ai/tools/data/expedition.json`. Chaque mille prononcé est un
`approach_nm` de ce fichier, ou une date qui s'y trouve. Le moteur n'ajoute
pas de vitesse, de durée de mer ni de distance absente du fichier. Les étapes
en avion n'ont pas de mille.

## Vingt étapes officielles de 2027

Le voyage part de Saint-Maur et y revient, en vingt étapes. L'association
Berry-Mappemonde a confirmé cette liste le 25 décembre 2026. Les étapes ne
reçoivent pas une part de `38747`, et la somme officielle reste à part.

| Étape | De | À | Transport | Chapitre simulé |
|---|---|---|---|---|
| `2027-01` | Saint-Maur | La Rochelle | route | aucun |
| `2027-02` | La Rochelle | Ajaccio | mer | `leg-0` |
| `2027-03` | Ajaccio | Fort-de-France | mer | `leg-1` |
| `2027-04` | Fort-de-France | Pointe-à-Pitre | mer | `leg-2` |
| `2027-05` | Pointe-à-Pitre | Gustavia | mer | `leg-3` |
| `2027-06` | Gustavia | Marigot | mer | `leg-4` |
| `2027-07` | Marigot | Cayenne | mer | `leg-5` |
| `2027-08` | Cayenne | Halifax | avion | `leg-6` |
| `2027-09` | Halifax | Saint-Pierre | mer | `leg-7` |
| `2027-10` | Saint-Pierre | Halifax | mer | `leg-8` |
| `2027-11` | Halifax | Cayenne | avion | `leg-9` |
| `2027-12` | Cayenne | Papeete | mer | `leg-10` |
| `2027-13` | Papeete | Mata-Utu | mer | `leg-11` |
| `2027-14` | Mata-Utu | Nouméa | mer | `leg-12` |
| `2027-15` | Nouméa | Dzaoudzi | mer | `leg-13` |
| `2027-16` | Dzaoudzi | Tromelin | mer | `leg-14` |
| `2027-17` | Tromelin | Saint-Gilles | mer | `leg-15` |
| `2027-18` | Saint-Gilles | Europa | mer | `leg-16` |
| `2027-19` | Europa | La Rochelle | mer | `leg-17` |
| `2027-20` | La Rochelle | Saint-Maur | route | aucun |

Les deux étapes par la route n'ont pas leur propre chapitre. La simulation
raconte la route jusqu'à La Rochelle au début de `leg-0`, et elle s'arrête à
La Rochelle. La distance et l'heure d'arrivée de ces deux étapes restent
vides, faute de source.

## Durées

`film_char_budget` compte 15 caractères par seconde. `2`, `3`, `5` et `10`
sont les minutes `120`, `180`, `300` et `600`. `150` reste 150 secondes.
`full` et `0` sont le récit intégral, sans plafond.

`condense_written_plan` retire des phrases entières, puis des chapitres du
milieu, jusqu'au plafond. La première phrase de chaque chapitre et la phrase
finale « le bateau est à La Rochelle » sont conservées. Aucun chiffre n'est
réécrit. Si le texte intégral tient déjà dans `5` ou `10` minutes, il n'est
pas allongé.

`pregenerate_plan(lang, seconds)` construit le français ou l'anglais.

## Cache

Le répertoire préféré est `/var/data/narrative_cache`.
`VOICE_AI_NARRATIVE_CACHE_DIR` le remplace. Si le dossier n'est pas inscriptible,
le cache passe par un répertoire temporaire, puis par la mémoire. Les fichiers
portent un condensé du nom de clé, pas la clé elle-même.

## Aides reprises de la révision film

* `norm_stop` retire les parenthèses et les accents (NFD). `Nouméa` et
  `Noumea` sont la même escale.
* `same_stop` compare ces formes. `Cannes` n'est pas `Dégrad des Cannes`,
  `Pierre` n'est pas `Saint-Pierre`, `Scotia` n'est pas `Nova Scotia`.
* `spoken_sea_days` refuse les valeurs non finies et zéro. Sous huit jours,
  l'arrondi est `int(jours + 0.5)` : `2.5` fait trois jours. `0.2` fait moins
  d'un jour de mer.
* L'ordre corse suit la trace Calvi, L'Île-Rousse, Bastia, Porto-Vecchio,
  Bonifacio. La forme `rousse` donne `L'Île-Rousse`.
* La règle R3 : à plus de deux degrés de l'équateur, silence. Dans la bande,
  « près de l'équateur », et « à l'équateur » seulement si la trace franchit
  la ligne.
* `legs_from_clock` prend l'écart d'odomètre entre deux marques. Ce chiffre
  n'entre pas dans la somme `39384`.
* Une escale aérienne sans ancre précédente est insérée en tête de liste.
* La Nouvelle-Écosse est le territoire `Nova Scotia` / `Nouvelle-Écosse`,
  adjectif anglais `Nova Scotian`.
* `write_film_chain` rédige le français et l'anglais chacun depuis son brut.
  Il n'appelle pas de traduction.

Le stock figé du 29 octobre 2026, dans `tests/narrative/fixtures/`, porte les
libellés de miles alignés sur cette révision (`497` pour les deux textes
d'Halifax concernés, `6 511` / `6,511` à l'ouverture de Papeete). Ces libellés
décrivent le stock parlé. Ils ne sont pas additionnés à `39384`, et ils ne
sont pas la route `38747`. Le catalogue vendu continue de dire `417` et
`6671` pour ces approches, parce que ce sont les valeurs du fichier
d'expédition qui composent `39384`.

## Limite

Le paquet ne régénère pas le film intégral historique. Il reprend les gardes
vérifiées et les applique à un récit déterministe construit sur le plan
vendu. Les tests `tests/narrative/test_film_frozen_w10.py`,
`test_film_stock_leg_nm.py` et `test_film_integral_parfait.py` sont autonomes.
