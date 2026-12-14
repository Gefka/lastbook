# Provence-Alpes-Côte d'Azur (FR-PAC): a whole French region

A map set for the six départements of Provence-Alpes-Côte d'Azur (Alpes-de-Haute-Provence, Hautes-Alpes,
Alpes-Maritimes, Bouches-du-Rhône, Var, Vaucluse) with all seven layers and an index of street addresses, built from
redistributable sources by one command and kept in its own folder. It is built the way
[MAP-FR-BN.md](MAP-FR-BN.md) builds the Basse-Normandie trial, by a copy of that builder with other sources, sea and
samples: `tools/build_region_fr_pac.py`. Unlike `FR-BN`, `FR-PAC` is one of the 18 regions proposed in
[REGIONS-FR.md](REGIONS-FR.md), with that document's code and padded box. The file formats are those of
[MAPS.md](MAPS.md).

The map set and its address index are named `FR-PAC`, and the index names its spelling rule in its `meta` table
(`norm = fr-1`), as `FR-BN`'s does. The app searches it the French way with no change: `engine/address_search.py`
picks the rule from `meta`. Asked of this build through `address_search.find_addresses`, `22 rue Breteuil 13006
Marseille`, `22 rue breteuil marseille`, `8 av docteur romieu 04000 Digne-les-Bains`, `147 bd du mercantour nice`,
`390 avenue des lices toulon` and `52 avenue de saint-just 13004 marseille` each find their one house; a Marseille
house is found with or without its arrondissement.

## Build it

```sh
python3 tools/build_region_fr_pac.py fetch    # downloads the sources, about 3.9 GB, into derived/regions/FR-PAC/source/
python3 tools/build_region_fr_pac.py build    # unpacks them (about 15 GB) and writes derived/regions/FR-PAC/data/
python3 tools/build_region_fr_pac.py check    # validates it; exits non-zero on any failure
python3 tools/build_region_fr_pac.py demo     # adds an empty library beside it for trying the map alone
python3 server.py --data derived/regions/FR-PAC/demo --no-index
```

Same requirements and the same safeguards as `FR-BN`: Python 3.11 with numpy, pyosmium, tifffile and py7zr (or a 7z
program); only `fetch` uses the network; `build` reads exactly the sources `build.json` records, builds into
`data.next/`, runs every check there, and only then takes the place of `data/`; the IGN archives are dated editions
whose SHA-256 is written in the tool. The Python from python.org on macOS has no certificate store: if `fetch` fails
with `CERTIFICATE_VERIFY_FAILED`, install `certifi` and set `SSL_CERT_FILE` to `certifi.where()`, or run its
`Install Certificates.command`.

## Sources

| What | Source | Licence | Attribution |
|---|---|---|---|
| Streets, land use, railways, named places, help points | OpenStreetMap via Geofabrik, `provence-alpes-cote-d-azur-latest-free.gpkg.zip` | ODbL 1.0 | © OpenStreetMap contributors |
| Coastline and sea | OpenStreetMap via Geofabrik, `provence-alpes-cote-d-azur-latest.osm.pbf` and `monaco-latest.osm.pbf` | ODbL 1.0 | © OpenStreetMap contributors |
| Street addresses | Base Adresse Nationale, `adresses-04`, `-05`, `-06`, `-13`, `-83`, `-84.csv.gz` | Licence Ouverte 2.0 | Base Adresse Nationale |
| Buildings and heights, place names, lakes, ponds, springs, rivers | IGN BD TOPO 3.5, edition 2026-09-15, one GeoPackage per département | Licence Ouverte 2.0 | IGN |
| Elevation | IGN BD ALTI 25 m, one archive per département (editions of 2021-08-04 to 2023-08-08) | Licence Ouverte 2.0 | IGN |
| Orchards, vines and other perennial crops | IGN and ASP, Registre parcellaire graphique 2025, region R93 | Licence Ouverte 2.0 | IGN, ASP |
| Dams and weirs | Sandre ROE, WFS layer `ObstEcoul_FXX`, filtered by département | Licence Ouverte 2.0 | Sandre, OFB |

Geofabrik now serves each extract from a folder of its own name
(`europe/france/provence-alpes-cote-d-azur/provence-alpes-cote-d-azur-latest-free.gpkg.zip`); the flat URL that
`tools/build_region_fr_bn.py` still uses for its GeoPackage answers 404, and its `.osm.pbf` URLs redirect. The PACA
builder uses the new paths. Monaco's coastline is read with PACA's so that the coast runs on, unbroken, to the Italian
border at Menton.

Fetched on 14 December 2026: 28 files, 3,859,142,733 bytes (the GeoPackage 677 MB, the `.osm.pbf` 393 MB, the six BD
TOPO archives 2.11 GB, the six BD ALTI archives 245 MB, the RPG 360 MB, the BAN 60 MB, the ROE 8.5 MB). The fetch took
22 minutes, almost all of it Geofabrik at about 1 MB/s.

## What the command builds

Built on 14 December 2026 from OpenStreetMap data of 12 December 2026 (the `.osm.pbf`; the GeoPackage is dated 9
December) and the BAN and ROE files fetched the same day. With the sources fetched and the BD TOPO archives
already unpacked, `build` took 320 seconds (unpacking them takes a few minutes more); `check` takes a few seconds.

| File | Size | Holds | Built by |
|---|---|---|---|
| `derived/geo/national.sqlite` | 305.0 MB | 1,265,230 features, 970,809 of them roads, plus land use, water areas, railways, places, the sea and 389 islands; 39,867 help and supply points, among them 194 hospitals, 1,728 pharmacies and 932 fuel stations | `tools/build_map.py`, then `tools/build_coast.py` |
| `derived/geo/map.sqlite` | 37 KB | empty, as in a US state map | `tools/build_region_fr_pac.py` |
| `derived/geo/addresses/FR-PAC.sqlite` | 265.1 MB | 1,521,106 addresses, 1,785,135 rows: an address with a lieu-dit is also stored under it | `tools/build_addresses_ban.py` |
| `derived/geo/buildings.sqlite` | 117.1 MB | 3,430,387 outlines; a height from the BD TOPO for 3,358,417, from a storey count for 3,640, from OpenStreetMap for 394, none for 67,936 | `tools/build_buildings_bdtopo.py` |
| `derived/geo/terrain.sqlite` | 100.3 MB | 1,306 elevation tiles, zoom 4 to 12 | `tools/build_terrain_bdalti.py` |
| `derived/geo/water.sqlite` | 74.1 MB | 936 dams, 168 reservoirs, 548 lakes, 632 ponds, 4,741 springs, 166 estuaries, and the river lines | `tools/build_water_bdtopo.py` |
| `derived/geo/places.sqlite` | 15.7 MB | 109,952 places: 946 communes with their population, 20 associated or delegated communes, hamlets, named sites, rivers, and 400 postcodes | `tools/build_places_bdtopo.py` |
| `derived/geo/crops.sqlite` | 9.7 MB | 13,856 blocks of orchards, vines and other perennial crops | `tools/build_crops_rpg.py` |
| `map-set.json` | 424 B | name `FR-PAC` and the sizes of the map files; the address index is a sidecar and is not listed | `tools/build_region_fr_pac.py` |

887.0 MB in all, about twice Basse-Normandie's for twice its addresses and buildings. Full checksums are in
`build.json`.

## Changes to the shared tools

Each keeps its old default, so the Basse-Normandie build is unchanged:

- `tools/build_addresses_ban.py` takes `--box west,south,east,north` (the default is the old box around 14, 50 and 61,
  which would have rejected every PACA address). A commune's postcode may now start with any kept département, not only
  its own: Curbans, Claret, Venterol, Pontis and Piégut (04) use Hautes-Alpes postcodes (05110, 05130, 05160) and Riboux
  (83) uses 13780. The old rule dropped their 1,136 addresses as "outside the region".
- `tools/build_places_bdtopo.py` reads a BD TOPO package that has no `commune_associee_ou_deleguee` table (the
  Bouches-du-Rhône and Vaucluse have no associated or delegated commune, and their packages leave the table out), and
  takes `--region-name` for the department places, which said "Normandy" for every region.
- `tools/build_places_bdtopo.py` and `tools/build_water_bdtopo.py` know the names of the six PACA départements.
- The crops step passes `--mask-names` with the six départements as OpenStreetMap names them (one polygon each).

## The sea

The PACA and Monaco coastlines join into one open chain, from the Espiguette (Gard, 4.185° E 43.468° N) to the Italian
border at Menton (7.533° E 43.784° N), plus 389 islands (the Frioul, the Îles d'Hyères, the Lérins and smaller ones).
Both ends stop inside the box, so each is led to the box edge through the sea:

| Setting | Value |
|---|---|
| `--box` | `3.8,42.5,7.95,44.2` |
| `--start-via` | `3.8,43.2;4.18,43.40`: from the west edge, through the Gulf of Lion south of the Hérault and Gard coast, to the chain's start |
| `--end-via` | `7.55,43.765;7.66,43.765;7.78,43.795;7.95,43.82`: from the chain's end, off Ventimiglia, Bordighera and Sanremo, to the east edge |

Points tested in the built polygon before the build: the sea off Marseille, Toulon, Nice, Monaco and the Espiguette,
and the Gulf of Lion, are sea; Marseille, Toulon, Nice, Monaco, Menton, Aix, Arles, Gap, Saintes-Maries-de-la-Mer and
the Étang de Berre are not.

## Open it

`demo` puts an empty library beside the data and prints the command above. The map draws the six départements offline
with their layers. Screenshots of this build (not committed): Marseille's Vieux-Port at zoom 15 with the pharmacies,
the Promenade des Anglais in Nice at zoom 14 (some tiles had not loaded when it was taken: the straight edges of the
sea there are tile edges, not data), Gap at zoom 13 with its contour lines and hospitals, the whole region at
zoom 8, and the two ends of the sea (Menton, the Camargue).

| Go to | URL |
|---|---|
| Marseille | `http://127.0.0.1:8890/#/map?lat=43.2965&lon=5.3698&z=15&layers=hospital,pharmacy` |
| Nice | `http://127.0.0.1:8890/#/map?lat=43.6966&lon=7.27&z=14&layers=hospital,pharmacy` |
| Gap | `http://127.0.0.1:8890/#/map?lat=44.5594&lon=6.0786&z=13&layers=hospital,pharmacy` |

## Checks

`check` runs the checks of `FR-BN` (see [MAP-FR-BN.md](MAP-FR-BN.md#checks)) with PACA's own samples and floors:

- seven public buildings, at their published address as the BAN writes it (looked up in the index, not checked against
  service-public.fr in this build): the
  prefectures of Alpes-de-Haute-Provence (8 Avenue du Docteur Romieu, Digne-les-Bains), Hautes-Alpes (28 Rue Saint-Arey,
  Gap), Alpes-Maritimes (147 Boulevard du Mercantour, Nice) and Vaucluse (2 Avenue de la Folie, Avignon), the councils of
  the Bouches-du-Rhône (52 Avenue de Saint-Just, Marseille 4e) and the Var (390 Avenue des Lices, Toulon), and the
  administrative court of Marseille (22 Rue Breteuil, Marseille 6e). The prefectures of the Bouches-du-Rhône and the Var
  are left out: no house of theirs was found in the index under the street names they are known by;
- six postcodes through the place finder's statement (13001, 06000, 83000, 84000, 04000, 05000), three as on an
  envelope (`06000 Nice`, `83000 Toulon`, `05000 Gap`), and the places Marseille, Nice and Gap;
- count floors at about 85 % of the figures above.

All pass on this build. `app/tests/test_build_region_fr_pac.py` runs offline: the source list (every département has
its BAN, ROE, BD TOPO and BD ALTI file, every IGN archive is pinned), the bounds against REGIONS-FR.md, the sea vias
ending on the box, that the builder imports nothing from the app, the two BAN rules above on a small BAN file, and
`check` on a small synthetic map set (it passes as built, and fails on a moved house). The shared machinery (unpacking,
the rebuild swap, `demo`) is covered by `app/tests/test_build_region_fr_bn.py`, which still passes.

## Limits

Those of `FR-BN` apply (American words and units in the app, setup accepting two-letter address-index ids only,
rivers from BD TOPO only, dams without volumes, crops as declared). Specific to this build:

- **Marseille** is one commune of 16 postcodes, so its place names no postcode: `13001 Marseille` finds the postcode,
  not the commune, and the commune's point lies about 6 km east of the Vieux-Port. BAN addresses name the
  arrondissement (`Marseille 6e Arrondissement`). Postcode search also matches INSEE codes in the same text: `13001` is
  also Aix-en-Provence's INSEE code.
- **The sea east of Menton** follows the via, not the Italian coast: a strip up to about 2 km wide off Ventimiglia and
  Bordighera is drawn as land. Italy beyond the border is empty land, and the Gard and Hérault west of 4.18° E too.
- **Marine parks**: OpenStreetMap land-use areas of the Calanques and Port-Cros national parks extend over the sea and
  are drawn on top of it at low zoom.
- **3D view and terrain**: cells at 0 m are taken as sea, so parts of the Camargue at sea level have no relief.
- **Addresses**: 7,068 rows whose repetition index holds a flat number instead of `bis` or `ter` are left out.
- Not tried: the installed app (only `server.py` from source), Windows, `packaging/scan_pack.py`.
