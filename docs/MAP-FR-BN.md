# Basse-Normandie (FR-BN): the trial build behind the France proposal

A map set for three French départements (Calvados, Manche, Orne) with all seven layers and an index of street
addresses, built from redistributable sources by one command and kept in its own folder. It is the trial build whose
figures [REGIONS-FR.md](REGIONS-FR.md) quotes, made repeatable. The file formats are those of [MAPS.md](MAPS.md).

`FR-BN` is a trial area, not one of the 18 regions that document proposes: the three départements are the former region
of Basse-Normandie, three of the five départements of today's Normandie. The map set and its address index are named
`FR-BN`, in the regional id shape discussed in #31, and the index names its spelling rule in its `meta` table
(`norm = fr-1`), as Berlin's says `norm = de-1`.

The builders in `tools/` and their checks are the data half, as for Berlin and Madeira; they import nothing from the
app, and their only change in `web/` is the colours of the four French crops in the map's click lookup. The app reads
the address index the French way: `engine/address_search.py` searches an index whose `meta` says `norm = fr-1` with the
French rule, as it searches `norm = de-1` with the German one and every other index with the US rule, and `server.py`
sends a postcode with its commune to the place finder. Both halves share the query cases in
`app/tests/fixtures/fr_bn_queries.json`. Showing a region outside the US in its own words and in metric is not part of
either half (see "Limits").

## Build it

```sh
python3 tools/build_region_fr_bn.py fetch    # downloads the sources, about 2.4 GB, into derived/regions/FR-BN/source/
python3 tools/build_region_fr_bn.py build    # unpacks them (about 12 GB) and writes derived/regions/FR-BN/data/
python3 tools/build_region_fr_bn.py check    # validates it; exits non-zero on any failure
python3 tools/build_region_fr_bn.py demo     # adds an empty library beside it for trying the map alone
python3 server.py --data derived/regions/FR-BN/demo --no-index
```

Python 3.11, with numpy, pyosmium and tifffile as the US map tools need, and either `py7zr` or a 7z program (`7zz`,
`7z`, `7za`) to unpack the IGN archives. None of these ships with the app. `fetch` is the only step that uses the
network. Everything is written under `derived/regions/FR-BN/`, so no existing map set changes. `build.json` there
records every source (URL, licence, size, SHA-256) and every output (size, SHA-256).

`build` reads exactly the sources `build.json` records: it stops if one has changed since `fetch`, and an archive
replaced under the same name is unpacked again rather than read from the old folder. It builds into `data.next/` and
runs every check of `check` there; only a build that passes them all takes the place of `data/` and its receipt in
`build.json`. A failed build leaves both as they were, and itself in `data.next/` to look at. The new receipt is
written beside the old one as `build.json.next`, and renaming it over `build.json` is the last step: until then the
previous map set, moved aside to `data.previous/`, and its receipt are the ones in force. A build that fails or stops
before that step puts the previous map set back in `data/`, at once or at the start of the next `build`.

The IGN archives are dated editions: `fetch` and `build` refuse one whose SHA-256 is not the one written in the tool.
The Geofabrik, BAN and ROE files are the publishers' latest, so a later build holds newer data and slightly different
counts. `check` allows for that: counts have floors, and a sample address must stay within about 300 m under the same
street key.

## Sources

| What | Source | Licence | Attribution |
|---|---|---|---|
| Streets, land use, railways, named places, help points | OpenStreetMap via Geofabrik, `basse-normandie-latest-free.gpkg.zip` | ODbL 1.0 | © OpenStreetMap contributors |
| Coastline and sea | OpenStreetMap via Geofabrik, `basse-normandie-latest.osm.pbf` and `guernsey-jersey-latest.osm.pbf` | ODbL 1.0 | © OpenStreetMap contributors |
| Street addresses | Base Adresse Nationale, `adresses-14`, `-50`, `-61.csv.gz` | Licence Ouverte 2.0 | Base Adresse Nationale |
| Buildings and heights, place names, lakes, ponds, springs, rivers | IGN BD TOPO 3.5, edition 2026-09-15, one GeoPackage per département | Licence Ouverte 2.0 | IGN |
| Elevation | IGN BD ALTI 25 m, one archive per département | Licence Ouverte 2.0 | IGN |
| Orchards and other perennial crops | IGN and ASP, Registre parcellaire graphique 2025, Normandie | Licence Ouverte 2.0 | IGN, ASP |
| Dams and weirs | Sandre ROE, WFS layer `ObstEcoul_FXX`, filtered by département | Licence Ouverte 2.0 | Sandre, OFB |

Each layer file names its source and licence in its own `meta` table (`check` verifies it). The Channel Islands'
coastline is read so that the sea west of the Cotentin closes; the islands are drawn as bare land, with no streets.

## What the command builds

Built on 1 December 2026 from OpenStreetMap data of 16 November 2026 and the BAN and ROE files fetched on 17 November.
With the sources fetched and unpacked, `build` took 84 seconds and `check` about one second on a laptop.

| File | Size | Holds | Built by |
|---|---|---|---|
| `derived/geo/national.sqlite` | 129.6 MB | 421,501 road features plus land use, water areas, railways, places and the sea; 13,916 help and supply points, among them 73 hospitals, 397 pharmacies and 386 fuel stations | `tools/build_map.py`, then `tools/build_coast.py` |
| `derived/geo/map.sqlite` | 37 KB | empty, as in a US state map | `tools/build_region_fr_bn.py` |
| `derived/geo/addresses/FR-BN.sqlite` | 132.1 MB | 796,608 addresses, 893,713 rows: an address with a lieu-dit is also stored under it | `tools/build_addresses_ban.py` |
| `derived/geo/buildings.sqlite` | 58.0 MB | 1,539,916 outlines; a height from the BD TOPO for 1,507,939, from a storey count for 3,298, from OpenStreetMap for 172, none for 28,507 | `tools/build_buildings_bdtopo.py` |
| `derived/geo/terrain.sqlite` | 51.0 MB | 1,002 elevation tiles, zoom 4 to 12 | `tools/build_terrain_bdalti.py` |
| `derived/geo/water.sqlite` | 30.4 MB | 158 dams, 218 reservoirs, 272 lakes, 1,391 ponds, 1,283 springs, and the river lines | `tools/build_water_bdtopo.py` |
| `derived/geo/places.sqlite` | 13.3 MB | 86,129 places: 1,352 communes with their population, hamlets, named sites, rivers, and 208 postcodes | `tools/build_places_bdtopo.py` |
| `derived/geo/crops.sqlite` | 1.8 MB | 1,918 blocks of orchards and other perennial crops | `tools/build_crops_rpg.py` |
| `map-set.json` | 421 B | name `FR-BN` and the sizes of the map files; the address index is a sidecar beside them, as in the other regional builds, and is not listed | `tools/build_region_fr_bn.py` |

416.3 MB in all. Full checksums are in `build.json`. They identify one build: the files record their build time, so
two builds of the same sources differ in those bytes, not in content.

The address index has the table and indexes of a US state index. In each row, `num` is the number and its repetition
index (`14bis`), `street` the name as published, `norm` the street key by rule `fr-1` (accents folded, French short
forms expanded, articles dropped: `Place du Général de Gaulle` and `pl gal de gaulle` both give `place general
gaulle`), `city` the commune, with the delegated commune in brackets where there is one (`Cherbourg-en-Cotentin
(Tourlaville)`), `state` `FR-BN` and `zip` the postcode. The rule lives in `tools/build_addresses_ban.py`;
`engine/address_search.py` keeps an identical copy, checked by `app/tests/test_address_search_fr.py`. The builder refuses a region named like a US state: index files are
named after their region, and `ME.sqlite` is Maine's, so the two would replace each other.

The BD TOPO gives one postcode per commune, and the parent's for a delegated commune: Tourlaville, in
Cherbourg-en-Cotentin, shows 50100 there, where the post uses 50110. So each postcode of the address index is a place
of its own, set at the middle of its addresses and naming the communes it serves, the way a US ZIP code is a place.

`tools/build_map.py` and `tools/build_coast.py` gain options for a region outside California (`--source`,
`--data-as-of`, `--bounds`, `--region`, `--no-buildings`, `--no-waterways`; `--box`, `--end-via`, `--start-via`,
`--also`); their defaults are the Southern California values they had. One default did change: `build_map.py` now
also reads fuel stations from Geofabrik's `traffic` tables, where Geofabrik files them, so rebuilt Southern
California, Berlin and Spanish maps gain those points. Madeira's does not change: its builder copies only the tables
it uses, and `traffic` is not one of them.

## Open it

`demo` puts an empty library beside the data and prints the command above. With the app as it is, the map draws the
three départements offline with their layers (streets, buildings, water, terrain, crops, help points), and the place
finder answers communes, hamlets and postcodes (`Caen`, `Granville`, `14000`). Go to Caen with
`http://127.0.0.1:8890/#/map?lat=49.1833&lon=-0.37&z=14&layers=hospital,pharmacy`.

With only this map set installed:

| Search | Result |
|---|---|
| `3 rue Arthur Le Duc 14000 Caen`, `45, rue de Bernières Caen`, `58 r st michel pont l'eveque` | the house, named the French way (`3 Rue Arthur le Duc`, `14000 Caen`) and credited to the Base Adresse Nationale |
| `10 place napoleon cherbourg octeville`, `6 rue Amiral Touraille 50500 Carentan-les-Marais` | the house in its delegated commune (`Cherbourg-Octeville, 50100 Cherbourg-en-Cotentin`), by either name |
| `24 bis rue Robert Fossorier Deauville`, `24bis …`, `24 BIS, …` | `24 bis Rue Robert Fossorier`; `24 ter` finds nothing, never 24 bis |
| `2 La Mairie Biéville-Beuville` | the house that lieu-dit names, `2 Rue du Général de Gaulle` |
| `1 place de la République Bellême`, `2 ruelle de Laleu Ri` | the French house, although `me` and `ri` read as Maine and Rhode Island once accents are dropped |
| `14000 Caen`, `50100 Cherbourg`, `Caen`, `14000` | the place: a postcode with its commune is a place, as on an envelope, not house 14000 |
| `12, rue Granville` (comma after the number, no such house) | the place finder, which answers the town of Granville, as before French search |
| `99999 rue Arthur Le Duc 14000 Caen`, `12 rue Inconnue Caen` | nothing, as for an unknown US house |
| `1 Main St`, `1 Park St`, `100 Main` | nothing: a street that does not start with a French street word must be a stored street or lieu-dit in full |

A number-first query asks the US indexes first, then the German ones, then the French ones: a French index answers
only what the US and German indexes leave empty, so every US and German answer stays as it was with this map set
installed. A query written with the comma (`12, rue Saint-Pierre`) is not number-first; the German indexes, then the
French ones, are asked, and with no house it goes on to the place finder.

## Checks

`check` reads only the built files, with SQL, and imports nothing from the app, so it says nothing about how the app
searches them. It verifies: every file's size and SHA-256 against `build.json`; SQLite `quick_check` on each database;
that `derived/geo` holds nothing but map set files; the region name and bounds in `national.sqlite`; `norm = fr-1` and
`region = FR-BN` in the address index, and that `map-set.json`, named `FR-BN`, leaves it out; a floor for each layer's
count; that every help point is inside the bounds; that each layer names its source and licence; that no built file
holds a path of the computer that built it; and:

- that every street key in the address index is `normalize_fr(street)`, except the extra rows of addresses that name a
  lieu-dit, whose number the index's `meta` gives;
- six public buildings (a prefecture, the administrative court, three town halls, and the Manche's council for
  architecture and planning, CAUE), at the address the Annuaire de l'administration (service-public.fr) gives for
  each: each in the index exactly once under its street key, number and postcode, in the same commune and within about
  300 m of where the trial build had it;
- five postcodes through the place finder's own statement, two of them a delegated commune's own (`50110` names
  Tourlaville, `50460` Querqueville), a postcode with its commune as on an envelope (`50100 Cherbourg`, `14000 Caen`),
  and three place names.

`app/tests/test_address_search_fr.py` runs every query of the fixture against the app's search, on an index built
from the fixture's rows, with invented houses for what public buildings cannot show (the same house in two delegated
communes of Cherbourg-en-Cotentin, a lieu-dit that is also a street, a number with a letter); it checks that
`normalize_fr` is the builder's, and runs US and Berlin queries through the engine of `main` (`fb4a90a`, read from git)
and through this one, with and without this index, requiring the same answers. Without git history that comparison is
skipped.

`app/tests/test_build_region_fr_bn.py` runs offline: the `fr-1` spellings, the address index built from a small BAN
file written by the test, of public buildings and of invented rows on a street that does not exist (columns, indexes, `meta`, lieu-dit rows, the rows it rejects, and the refusal of a US state code),
that the builders import nothing from the app, the consistency of the query fixture, `check` on a small synthetic map
set (it passes as built, and fails on a street key off the rule, a moved or missing house, a file changed after the
build, or another `norm`), `demo`, the pinned IGN checksums, and the refusal of an archive member outside its folder.

`app/tests/fixtures/fr_bn_queries.json` holds 59 queries as people write them, with their answers, 6 that must find no
house, and 6 that are places. Its 27 address rows are copied from the index built above, and each is a public building
or a service open to the public (town halls, a prefecture, the administrative court, public services), at the address
the Annuaire de l'administration gives for it: no private home. Each query states the street key, number, postcode and
commune it is answered by. They cover postcodes before and after the commune, missing accents, short forms
(`58 r st michel pont l'eveque`, `2 pl gal de gaulle st lo`), `bis` written three ways, a comma after the number, a
delegated commune by either name (`10 place napoleon cherbourg octeville`), the start of a longer street name, a
lieu-dit (`2 La Mairie Biéville-Beuville` is 2 Rue du Général de Gaulle, the town hall), and the town halls of the ten
communes whose last word, without accents, is a US state code (`Bellême`, `Ri`, `Bonnœil`). No public building shares
its number and street with one in another delegated commune of the same commune, so that case is left to synthetic
rows in `app/tests/test_address_search_fr.py`.

## Limits

- **Address search** reads ranges (`12-14`), a street split in two or a number written after the street
  (`rue Saint-Pierre 12`) as nothing. Without a French street word first, the street must be written in full:
  `3 Le Rivage 50630 Quettehou` finds `Le Rivage`, not also `Le Rivage Morsalines`.
- **The app's words and credits are American here, as for Berlin.** The map says what was mapped by 25 Oct 2026 (a
  fixed line), the credits under the map and the panel beside it name US datasets, and distances read in miles and feet.
  Every region outside the US needs its own date, credits and metric display from its `meta`; that is a change of its
  own to `server.py` and `web/map.js`, not part of the address search.
- **Setup**: the manifest and the upgrade carry-over accept two-letter address-index ids only
  (`engine/setup/manifest.py`, `engine/setup/install.py`), so the map set is opened with `--data`, not installed.
- **The sea stops at the edge of the data to the east and south-west.** The coast of Haute-Normandie and Bretagne is in
  other extracts. A straight edge shows east of longitude 0 and south of 48.75° N. Whole regions, as REGIONS-FR.md
  proposes, need each neighbour's coastline or a national coastline file.
- **3D view**: the terrain drops like a cliff at the edge of the elevation data.
- **Rivers**: BD TOPO's lines replace OpenStreetMap's, to avoid drawing each river twice; OpenStreetMap lines with no
  BD TOPO twin are lost.
- **Dams**: the ROE gives a drop height for few of them and no stored volume, unlike the US inventory.
- **Help points**: a place mapped in OpenStreetMap as both a point and an outline is counted twice.
- **Crops**: only what farmers declared as orchards, vines or other perennial crops; a grazed orchard declared as
  grassland is absent. The crop names shown were written for this trial and not checked against the RPG's own code
  list.
- **Addresses**: rows whose repetition index holds a flat number instead of `bis` or `ter` are left out (152 in this
  build).
- **Postcode search** also matches a commune's INSEE code, which sits in the same text: `14123` finds Ifs, whose
  postcode it is, and Cairon, whose INSEE code it is. The postcode itself comes first.
- **Names and codes** follow the shape discussed in #31 and used by the Berlin build: `FR-BN` for the region (a trial
  area, not an ISO 3166-2 code), `norm = fr-1` for the index's rule. Both are one line here if the shared contract
  settles otherwise.
- Not tried: the installed app (only `server.py` from source), Windows, and `packaging/scan_pack.py`, which needs a
  sample pack.
