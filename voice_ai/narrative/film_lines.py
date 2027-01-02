"""Bilingual frames, each bound to one or more independently sourced facts."""

from __future__ import annotations

from voice_ai.narrative.film_facts import Cue
from voice_ai.narrative.film_routes import Sheet


def candidates(sheet: Sheet) -> tuple[Cue, ...]:
    """Build an ordered bag for this playback. Missing optional facts stay silent."""
    bag: list[Cue] = []
    facts = sheet.facts

    def add(key: str, kind: str, weight: int, fr: str, en: str) -> None:
        cue = Cue(key, kind, weight, fr, en)
        if not set(cue.slots("fr")) <= facts.keys():
            if kind == "route":
                raise ValueError(f"Missing route facts in {sheet.id}")
            return
        cue.check(sheet)
        bag.append(cue)

    def route(fr: str, en: str) -> None:
        add("passage", "route", 100, fr, en)

    if sheet.id.startswith("island-"):
        _islands(sheet, route, add)
        return tuple(bag)
    if sheet.transport == "road":
        if "departure" in facts:
            route(
                "Le {departure}, on quitte {origin} par la route pour rejoindre {boat} à {dest}.",
                "On {departure}, we leave {origin} by road to join {boat} in {dest}.",
            )
            add(
                "crew",
                "crew",
                78,
                "À bord, nous serons {crew}.",
                "There will be {crew} of us on board.",
            )
        else:
            route(
                "À {origin}, on range les voiles et on rentre par la route à {dest}.",
                "In {origin}, we stow the sails and take the road home to {dest}.",
            )
        return tuple(bag)

    if sheet.transport == "flight":
        if sheet.at("dest", "fr") == "Halifax":
            route(
                "On laisse {vessel} à {origin} et on s’envole pour {dest}, en {dest_region}.",
                "We leave {vessel} in {origin} and fly to {dest}, in {dest_region}.",
            )
        else:
            route(
                "Le vol d’{origin} nous ramène à {dest}, où nous attend {vessel}.",
                "Back in {origin}, we catch a flight to {dest}, where {vessel} is waiting.",
            )
        add(
            "flight-date",
            "calendar",
            18,
            "L’arrivée est prévue le {arrival}.",
            "We expect to land on {arrival}.",
        )
        return tuple(bag)

    # Use the transport and evidence instead of ordering facts by the length of a string.
    if "strait" in facts:
        route(
            "À {origin}, on hisse les voiles pour {dest}, en {dest_region}.",
            "We hoist the sails in {origin}, bound for {dest} in {dest_region}.",
        )
        add(
            "strait",
            "coast",
            119,
            "Pour y parvenir, il faut franchir {strait}, entre {south} et {north}.",
            "To get there, we have to slip through {strait}, between {south} and {north}.",
        )
        add(
            "whole",
            "scale",
            81,
            "Le parcours officiel totalise {route_nm} milles nautiques.",
            "The full official route covers {route_nm} nautical miles.",
        )
    elif "coastline" in facts:
        route(
            "Quand {origin} disparaît dans le sillage, cap sur {dest}, en {dest_region}.",
            "With {origin} astern, we set out for {dest} in {dest_region}.",
        )
        add(
            "corsica",
            "coast",
            66,
            "Sur la carte, on repère {coastline} le long des côtes de {origin_region}.",
            "The chart shows {coastline} along the coast of {origin_region}.",
        )
        add(
            "trades",
            "wind",
            94,
            "Dans la simulation, les {wind_0} prennent le relais au large.",
            "Offshore, the {wind_0} take over in the simulation.",
        )
    elif "project_damselfish-corals" in facts:
        route(
            "De {origin}, nous gagnons {dest}, en {dest_region}.",
            "From {origin}, our course takes us to {dest} in {dest_region}.",
        )
        add(
            "corals",
            "project",
            96,
            "Un projet sur la route vise à restaurer {reef}.",
            "One project along this passage aims to restore {reef}.",
        )
    elif "project_conch-survey" in facts:
        route(
            "Au départ de {origin}, on vise {dest}, à {dest_region}.",
            "Leaving {origin}, we turn towards {dest} on {dest_region}.",
        )
        add(
            "conch",
            "project",
            43,
            "Au passage, la carte signale un recensement de conques à {conch}.",
            "Along the way, the chart marks a conch survey in {conch}.",
        )
    elif "water_bl" in facts:
        route(
            "De {origin} à {dest}, sur l’île de {dest_region}, la traversée est courte.",
            "We sail out of {origin} for {dest}, on the island of {dest_region}.",
        )
        add(
            "island-hop",
            "scale",
            92,
            "À peine {approach} milles nautiques sur le tracé simulé.",
            "The short hop is just {approach} nautical miles in the simulation.",
        )
    elif "water_gf" in facts:
        route(
            "On fait voile de {origin} vers {dest}, en {dest_region}.",
            "From {origin}, we sail towards {dest} in {dest_region}.",
        )
        add(
            "coast",
            "coast",
            90,
            "Avant l’arrivée, on passe au large de {coast}.",
            "Along the coast, we pass offshore from {coast}.",
        )
    elif "vessel" in facts and sheet.at("origin", "fr") == "Halifax":
        route(
            "À {origin}, on monte à bord d’{vessel} pour rejoindre {dest}.",
            "In {origin}, we board {vessel} to reach {dest}.",
        )
        add(
            "west",
            "wind",
            88,
            "Les {wind_0} nous accompagnent sur le trajet simulé.",
            "The simulation puts us in the {wind_0} on this crossing.",
        )
    elif "vessel" in facts:
        route(
            "À {origin}, on fait demi-tour pour regagner {dest} en {dest_region}.",
            "We sail back from {origin} to {dest}, in {dest_region}.",
        )
    elif "wind_1" in facts and "water_high_seas" not in facts:
        route(
            "À {origin}, {catamaran} reprend la mer pour {dest}.",
            "In {origin}, {catamaran} puts to sea again, bound for {dest}.",
        )
        add(
            "shift",
            "wind",
            99,
            "Sur le parcours simulé, les {wind_0} cèdent la place aux {wind_1}.",
            "In the simulation, the {wind_0} give way to the {wind_1}.",
        )
    elif "water_pf" in facts:
        route(
            "Après {origin}, cap sur {dest}, à {dest_region}.",
            "Leaving {origin}, we set out for {dest} in {dest_region}.",
        )
        add(
            "float",
            "science",
            87,
            "La carte révèle un flotteur du réseau {float} sur notre passage.",
            "A dot on the chart marks a research float in the {float} network.",
        )
        add(
            "islands",
            "coast",
            65,
            "Plus loin, la route passe au large de {coast}.",
            "Farther on, the route takes us past {coast}.",
        )
    elif "water_fj" in facts:
        route(
            "De {origin}, on gagne {dest}, en {dest_region}.",
            "We sail from {origin} to {dest} in {dest_region}.",
        )

    elif "water_id" in facts:
        route(
            "Une longue traversée relie {origin} à {dest}, à {dest_region}.",
            "We cast off in {origin} for the long passage to {dest} in {dest_region}.",
        )
        add(
            "long",
            "scale",
            114,
            "La simulation compte {approach} milles nautiques sur ce seul trajet.",
            "The simulation puts this passage alone at {approach} nautical miles.",
        )
        add(
            "dili",
            "coast",
            76,
            "Bien avant l’arrivée, on passe au large de {coast}.",
            "Long before we arrive, the route takes us past {coast}.",
        )
    elif sheet.at("dest", "fr") == "Tromelin":
        route(
            "On quitte {origin} pour l’île de {dest}.",
            "With {origin} behind us, the next island is {dest}.",
        )
    elif "project_kosa" in facts:
        route(
            "Depuis {origin}, on rejoint {dest}, à {dest_region}.",
            "Leaving {origin}, we make for {dest} on {dest_region}.",
        )
        add(
            "citizens",
            "project",
            91,
            "Ici, la recherche s’ouvre aux habitants avec {citizens}, un projet de sciences participatives.",
            "Here, a citizen science project called {citizens} invites local people into the research.",
        )
    elif "project_iseo" in facts:
        route(
            "Après l’escale à {origin}, cap sur l’île d’{dest}.",
            "After our stop in {origin}, we head for the island of {dest}.",
        )
        add(
            "sentinels",
            "project",
            80,
            "Le projet {study} suit les changements de l’océan depuis {islets}.",
            "The {study} project tracks changes in the ocean from {islets}.",
        )
    elif "boat" in facts:
        route(
            "Depuis {origin}, {boat} fait route vers son port de départ, {dest}.",
            "From {origin}, {boat} heads for home and the port where we set sail, {dest}.",
        )
        add(
            "home-wind",
            "wind",
            88,
            "Dans la simulation, on passe des {wind_0} aux {wind_1} avant de retrouver les {wind_2}.",
            "In the simulation, the {wind_0} give way to the {wind_1}, then the {wind_2}.",
        )
    else:
        route(
            "On quitte {origin} par la mer pour rejoindre {dest}.",
            "We leave {origin} by sea for {dest}.",
        )

    if "water_fj" in facts:
        add(
            "channel",
            "water",
            90,
            "Sur le chemin, on traverse {water_fj}.",
            "On the way, we cross {water_fj}.",
        )
        add(
            "lagoon",
            "project",
            83,
            "À l’approche du port, la carte signale le programme {lagoon}.",
            "As we near the harbour, the chart marks the {lagoon} programme.",
        )
    elif "water_mg" in facts and sheet.at("dest", "fr") == "Tromelin":
        add(
            "offshore",
            "water",
            92,
            "Le tracé simulé traverse {water_mg}.",
            "The simulated passage takes us through {water_mg}.",
        )
    else:
        for key in facts:
            if key.startswith("water_") and key != "water_high_seas":
                add(
                    key,
                    "water",
                    39,
                    "Notre route passe par {" + key + "}.",
                    "Our route takes us through {" + key + "}.",
                )
    if not any(c.kind == "scale" for c in bag):
        add(
            "distance",
            "scale",
            24,
            "Le tracé simulé couvre {approach} milles nautiques.",
            "The simulated track covers {approach} nautical miles.",
        )
    if "boat" in facts:
        add(
            "return",
            "calendar",
            115,
            "Le retour au port est prévu le {arrival}.",
            "We expect to be back in port on {arrival}.",
        )
    else:
        add(
            "calendar",
            "calendar",
            29,
            "On prévoit de toucher terre le {arrival}.",
            "We expect to make landfall on {arrival}.",
        )
    return tuple(bag)


def _islands(sheet, route, add) -> None:
    """A control passage through seven ports, with seasonal context at the stops."""
    if "start_island" in sheet.facts:
        route(
            "Nous voilà à {origin}, sur l’île de {start_island}, aux {zone}, prêts à rejoindre {dest}.",
            "Our voyage through {zone} starts in {origin}, on {start_island}, bound for {dest}.",
        )
        add(
            "log",
            "context",
            94,
            "Au programme, {calls} ports, de la {marina} jusqu’à {end_port}.",
            "Our log has room for {calls} ports, from {marina} all the way to {end_port}.",
        )
        add(
            "seasons",
            "context",
            100,
            "Avant de larguer les amarres, imaginez ce départ en {jan}, puis en {jul}.",
            "Before we cast off, picture this departure in {jan}, then again in {jul}.",
        )
        add(
            "period",
            "science",
            92,
            "Les relevés de vagues de {years} nous donnent une idée de la différence.",
            "The wave record from {years} gives us a sense of the difference.",
        )
        add(
            "swell",
            "wave",
            97,
            "En {jan}, au large de {start_island}, la hauteur significative médiane atteint {start_jan_p50}, contre {start_jul_p50} en {jul}.",
            "In {jan}, off {start_island}, the median significant wave height reaches {start_jan_p50}, compared with {start_jul_p50} in {jul}.",
        )
        add(
            "limit",
            "context",
            52,
            "Ces archives décrivent des saisons entières, sans prédire la mer le jour du départ de {origin}.",
            "Those records span whole seasons and cannot predict the sea on the day we leave {origin}.",
        )
        add(
            "meaning",
            "context",
            68,
            "Pour chaque mois, {median} des relevés se situe au-dessus de cette valeur, l’autre moitié en dessous.",
            "For each month, {median} the readings lie above that value and the rest below it.",
        )
        add(
            "winter",
            "science",
            45,
            "Quand la mer se creuse en {jan}, cette hauteur peut même dépasser {start_jan_p90}.",
            "In the rougher spells of {jan}, that height can even exceed {start_jan_p90}.",
        )
        add(
            "faial",
            "wind",
            50,
            "Au large de {start_island}, le vent le plus fréquent vient du {start_jan_wind} en {jan}.",
            "Off {start_island}, the most frequent {jan} winds come from the {start_jan_wind}.",
        )
    elif "start_port" in sheet.facts:
        route(
            "On quitte {origin} pour {dest}, toujours sur l’île de {island}.",
            "From {origin} we make for {dest}, still on the island of {island}.",
        )
        add(
            "turn",
            "wind",
            91,
            "Ici, regardez la rose des vents de {jan}, puis celle de {jul}.",
            "Here, look at the wind rose for {jan}, then the one for {jul}.",
        )
        add(
            "climate-record",
            "context",
            59,
            "Au large de {dest}, les relevés de vent couvrent la période de {wind_period}.",
            "Off {dest}, the wind record runs from {wind_period}.",
        )
        add(
            "rose-turn",
            "wind",
            90,
            "Le vent dominant fait volte-face, du {jan_wind} en {jan} au {jul_wind} en {jul}.",
            "The prevailing wind swings right round, from the {jan_wind} in {jan} to the {jul_wind} in {jul}.",
        )
        add(
            "change",
            "wave",
            72,
            "La hauteur médiane des vagues passe de {jan_p50} en {jan} à {jul_p50} en {jul}.",
            "You can read the change in the waves too, with the median height falling from {jan_p50} in {jan} to {jul_p50} in {jul}.",
        )
    elif "ratio" in sheet.facts:
        route(
            "On quitte {origin} pour changer d’île et rejoindre {dest}, sur {island}.",
            "We leave {origin} and head across to another island, {island}, making for {dest}.",
        )
        add(
            "north",
            "wind",
            83,
            "En {jul}, le vent le plus fréquent vient du {jul_wind}, avec près de {jul_pct} pour cent des relevés.",
            "In {jul}, the most frequent winds come from the {jul_wind}, accounting for about {jul_pct} percent of readings.",
        )
        add(
            "summer",
            "wave",
            77,
            "Pour les vagues, la hauteur médiane de {jul} tourne autour de {jul_p50}.",
            "The median wave height in {jul} is around {jul_p50}.",
        )
        add(
            "threshold",
            "wave",
            88,
            "En {jan}, en revanche, la hauteur significative des vagues dépasse {jan_p90} dans environ {ratio}.",
            "In {jan}, by contrast, the significant wave height exceeds {jan_p90} in roughly {ratio}.",
        )
    elif "prev_zone" in sheet.facts:
        route(
            "À {origin}, on quitte {prev_zone} et on met le cap sur {dest}, dans l’archipel de {zone}.",
            "At {origin}, we leave {prev_zone} behind and set a course for {dest} in the {zone} archipelago.",
        )
        add(
            "winter-direction",
            "climate",
            71,
            "Près de {dest}, c’est le vent de {jan_wind} qui domine en {jan}.",
            "Near {dest}, winds from the {jan_wind} are the most frequent in {jan}.",
        )
        add(
            "rose",
            "wind",
            91,
            "En {jul}, le vent vient du {jul_wind} près de {jul_pct} pour cent du temps.",
            "In {jul}, winds from the {jul_wind} account for about {jul_pct} percent of the observations.",
        )
        add(
            "compare-ports",
            "context",
            78,
            "À {origin}, ce même vent de {jul_wind} ne représente que {earlier_wind} pour cent des relevés de {jul}.",
            "Back in {origin}, that same {jul_wind} wind accounts for only {earlier_wind} percent of the {jul} readings.",
        )
        add(
            "open",
            "wave",
            85,
            "Au large de {dest}, la hauteur médiane des vagues atteint {jul_p50} en {jul}.",
            "Off {dest}, the median wave height in {jul} reaches {jul_p50}.",
        )
        add(
            "winter-sea",
            "wave",
            61,
            "En {jan}, cette médiane grimpe à {jan_p50}.",
            "For a {jan} arrival, that same figure climbs to {jan_p50}.",
        )
    elif "role" in sheet.facts:
        route(
            "On appareille de {origin} pour rejoindre le {role} de {dest}.",
            "We sail from {origin} towards the {role} at {dest}.",
        )
        add(
            "trade",
            "coast",
            58,
            "Sur la carte, cherchez le nom de {port}.",
            "On the chart, look for its local name, {port}.",
        )
        add(
            "compare",
            "wind",
            90,
            "Cette fois, le {jul_wind} domine en {jul} comme en {jan}.",
            "This time, winds from the {jul_wind} prevail in {jul} just as they do in {jan}.",
        )
        add(
            "frequency",
            "science",
            89,
            "Ce qui change, c’est sa fréquence, d’environ {jan_pct} pour cent en {jan} à {jul_pct} pour cent en {jul}.",
            "What changes is how often they blow, from about {jan_pct} percent in {jan} to {jul_pct} percent in {jul}.",
        )
        add(
            "height",
            "wave",
            55,
            "Côté vagues, on retrouve en {jul} une hauteur médiane proche de {jul_p50}.",
            "As for the waves, in {jul} the median height is close to {jul_p50}.",
        )
    elif "zone_end" in sheet.facts:
        route(
            "On laisse {origin} dans notre sillage et on met le cap sur {dest}.",
            "We leave {origin} in our wake and turn the bow towards {dest}.",
        )
        add(
            "grid",
            "context",
            90,
            "Sur la carte des vagues, un même carré couvre les abords de {origin} et de {dest}.",
            "On the wave chart, a single square covers the approaches to both {origin} and {dest}.",
        )
        add(
            "final-swell",
            "wave",
            60,
            "Pour ce carré, la hauteur médiane en {jan} est de {jan_p50}.",
            "Across that square, the median wave height in {jan} is {jan_p50}.",
        )
        add(
            "scale",
            "science",
            83,
            "On peut y lire le rythme des saisons, mais le détail de l’entrée de {dest} échappe à cette échelle.",
            "We can read the seasons there, but the entrance to {dest} is too small for the chart to show in detail.",
        )
        add(
            "finish",
            "arrival",
            100,
            "On referme le carnet de bord au {port}, dans l’archipel de {zone_end}.",
            "We close the logbook at {port}, in the {zone_end} archipelago.",
        )
    else:
        raise ValueError("Unknown island passage")
