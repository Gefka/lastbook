#!/usr/bin/env python3
"""Provence-Alpes-Côte d'Azur (FR-PAC: departments 04, 05, 06, 13, 83, 84): an offline map set with all seven layers
and street addresses, built the way tools/build_region_fr_bn.py builds the Basse-Normandie trial.

  python3 tools/build_region_fr_pac.py fetch    # downloads the sources (about 4 GB) into derived/regions/FR-PAC/source/
  python3 tools/build_region_fr_pac.py build    # unpacks them (about 15 GB) and writes derived/regions/FR-PAC/data/
  python3 tools/build_region_fr_pac.py check    # validates it; exits non-zero on any failure
  python3 tools/build_region_fr_pac.py demo     # adds an empty library beside it, then prints the command below
  python3 server.py --data derived/regions/FR-PAC/demo --no-index   # the map, its layers and the place finder, offline

Everything goes under derived/regions/FR-PAC/, so no existing map set is touched. FR-PAC is the region of that code in
docs/REGIONS-FR.md, with its padded box as the bounds. The map set and its address index are named FR-PAC, with the
index's rule in its meta table (norm = fr-1), as for FR-BN; setup does not accept such an address-index id yet, so the
map set is opened with --data. What it holds and lacks: docs/MAP-FR-PAC.md.

This is the data half only: it runs the tools below and imports nothing from engine/ or server.py.

Sources (all redistributable; dates, sizes and checksums end up in derived/regions/FR-PAC/build.json):
  - OpenStreetMap via Geofabrik (ODbL 1.0, "© OpenStreetMap contributors"): streets, land use, railways, named places
    and help points; the coastline, with Monaco's coastline so the sea runs on to Italy.
  - Base Adresse Nationale (Licence Ouverte 2.0): street addresses.
  - IGN BD TOPO 3.5, BD ALTI 25 m and the RPG 2025 (Licence Ouverte 2.0): buildings and their heights, place names,
    lakes, ponds, springs and rivers, elevation, orchards, vineyards and other perennial crops.
  - Sandre ROE (Licence Ouverte 2.0): dams and weirs.
The IGN archives are dated editions and are checked against the checksums below. The Geofabrik, BAN and ROE files are
the publishers' latest, so their checksums are recorded, not expected.

The fetch step needs the network; build, check and demo do not. Needs numpy, pyosmium and tifffile, as the US map tools
do, and either py7zr or a 7z program (7zz, 7z, 7za) to unpack the IGN archives.
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tools'
sys.path.insert(0, str(TOOLS))
from build_addresses_ban import FR_NORM, normalize_fr  # noqa: E402  the rule the address index is built with

REGION = 'FR-PAC'
INDEX = REGION  # map set and address index name, in the regional id shape discussed in #31
TITLE = "Provence-Alpes-Côte d'Azur"
DEPARTMENTS = ('04', '05', '06', '13', '83', '84')
DEPARTMENT_NAMES = {'04': 'Alpes-de-Haute-Provence', '05': 'Hautes-Alpes', '06': 'Alpes-Maritimes',
                    '13': 'Bouches-du-Rhône', '83': 'Var', '84': 'Vaucluse'}   # as named in OpenStreetMap: the crops mask
BOUNDS = (4.08, 42.83, 7.87, 45.28)  # west, south, east, north: the padded box of FR-PAC in docs/REGIONS-FR.md
# The sea is closed along this box. The coastline of the PACA and Monaco extracts is one chain, from the Espiguette
# (Gard, 4.185 E 43.468 N) to the Italian border at Menton (7.533 E 43.784 N); both ends stop inside the box (the coast
# goes on in Occitanie and in Italy), so each end is led to the box edge through the sea, south of the coast.
SEA_BOX = '3.8,42.5,7.95,44.2'
SEA_END_VIA = '7.55,43.765;7.66,43.765;7.78,43.795;7.95,43.82'   # off Ventimiglia, Bordighera and Sanremo
SEA_START_VIA = '3.8,43.2;4.18,43.40'   # through the Gulf of Lion, south of the Hérault and Gard coast

BASE = ROOT / 'derived' / 'regions' / REGION
SOURCE = BASE / 'source'
UNPACKED = BASE / 'unpacked'
DATA = BASE / 'data'
GEO = DATA / 'derived' / 'geo'
DEMO = BASE / 'demo'
BUILD_JSON = BASE / 'build.json'

ODBL = 'ODbL 1.0'
LO = 'Licence Ouverte 2.0'
GEOFABRIK = 'https://download.geofabrik.de/europe'
OSM = 'provence-alpes-cote-d-azur'   # the Geofabrik extract
BAN = 'https://adresse.data.gouv.fr/data/ban/adresses/latest/csv'
IGN = 'https://data.geopf.fr/telechargement/download'
ROE = 'https://services.sandre.eaufrance.fr/geo/obs'
ROE_FILTER = ('<fes:Filter xmlns:fes="http://www.opengis.net/fes/2.0"><fes:PropertyIsEqualTo><fes:ValueReference>'
              'CdDepartement</fes:ValueReference><fes:Literal>{}</fes:Literal></fes:PropertyIsEqualTo></fes:Filter>')


def ign(product, name, sha256):
    return {'file': name + '.7z', 'url': f'{IGN}/{product}/{name}/{name}.7z', 'licence': LO, 'sha256': sha256,
            'attribution': 'IGN'}


def sources():
    out = [
        # Geofabrik keeps each extract in a folder of its own name; the old flat URLs redirect, or 404 for the GeoPackage.
        {'file': f'{OSM}-latest-free.gpkg.zip', 'url': f'{GEOFABRIK}/france/{OSM}/{OSM}-latest-free.gpkg.zip',
         'licence': ODBL, 'attribution': '© OpenStreetMap contributors'},
        {'file': f'{OSM}-latest.osm.pbf', 'url': f'{GEOFABRIK}/france/{OSM}/{OSM}-latest.osm.pbf',
         'licence': ODBL, 'attribution': '© OpenStreetMap contributors'},
        {'file': 'monaco-latest.osm.pbf', 'url': f'{GEOFABRIK}/monaco/monaco-latest.osm.pbf',
         'licence': ODBL, 'attribution': '© OpenStreetMap contributors'},
    ]
    for code in DEPARTMENTS:
        out.append({'file': f'adresses-{code}.csv.gz', 'url': f'{BAN}/adresses-{code}.csv.gz', 'licence': LO,
                    'attribution': 'Base Adresse Nationale'})
    out += [
        ign('BDTOPO', 'BDTOPO_3-5_TOUSTHEMES_GPKG_LAMB93_D004_2026-09-15',
            '7dfbaf6e19d5a72a22b068febbd43204db15e6383914bdbf0d708f97f97ccd68'),
        ign('BDTOPO', 'BDTOPO_3-5_TOUSTHEMES_GPKG_LAMB93_D005_2026-09-15',
            '3d5dec570fe46c345856a39b13f1bbcc7813af8bdcc2b5e73140b778c68df5ca'),
        ign('BDTOPO', 'BDTOPO_3-5_TOUSTHEMES_GPKG_LAMB93_D006_2026-09-15',
            '5cef4df1576a5a5248b8dab5b5358b43b3970344112285ee05a704d08e5fc6b9'),
        ign('BDTOPO', 'BDTOPO_3-5_TOUSTHEMES_GPKG_LAMB93_D013_2026-09-15',
            '150b8ee75999039ab07a2c2abae229ce8c8381db1f6fd08b2cca67d7be598369'),
        ign('BDTOPO', 'BDTOPO_3-5_TOUSTHEMES_GPKG_LAMB93_D083_2026-09-15',
            '2617340d9131f0bbcc94a2fc609d8e0242d6983d1e40388fb6e06a370c955336'),
        ign('BDTOPO', 'BDTOPO_3-5_TOUSTHEMES_GPKG_LAMB93_D084_2026-09-15',
            '0286fdefaa491c6331b7e4be6fd132889dcc519fba42e2d37792b93145f316b9'),
        ign('BDALTI', 'BDALTIV2_2-0_25M_ASC_LAMB93-IGN69_D004_2023-08-08',
            '59f4d4094989a844021d26a15389987a8b19e85eb5ed0b513193c1e4b67fcd84'),
        ign('BDALTI', 'BDALTIV2_2-0_25M_ASC_LAMB93-IGN69_D005_2021-08-04',
            '604af019a4aa0152c8f9878c4a6ff49fadeae96388cda5ab065b8d0c0bb2ddbb'),
        ign('BDALTI', 'BDALTIV2_2-0_25M_ASC_LAMB93-IGN69_D006_2023-08-08',
            '985b998f3b72498f96b36c893d969af2cadd0e8a97cd2e76feee3f462d7e3d38'),
        ign('BDALTI', 'BDALTIV2_2-0_25M_ASC_LAMB93-IGN69_D013_2022-12-16',
            '2d336abbc739f79649860347c89ffbdd9a651f1f9b127b91020ac93e308080b5'),
        ign('BDALTI', 'BDALTIV2_2-0_25M_ASC_LAMB93-IGN69_D083_2022-12-05',
            'a7540a31b27603801f630515f27779c77634278079aa2ea0b2e4e39c41454afb'),
        ign('BDALTI', 'BDALTIV2_2-0_25M_ASC_LAMB93-IGN69_D084_2022-12-16',
            'fab96f6d09effd9a9638bbc4b5841913f88a4c9627cceb519d7a30a379224f05'),
        ign('RPG', 'RPG_4-0__GPKG_LAMB93_R93_2025-01-01',
            'c7123efe05fe22fa606bd325c45674057e3394d352e3cd63d5541f2c7ef75e53'),
    ]
    for code in DEPARTMENTS:
        query = urllib.parse.urlencode({
            'SERVICE': 'WFS', 'VERSION': '2.0.0', 'REQUEST': 'GetFeature', 'typename': 'ObstEcoul_FXX',
            'SRSNAME': 'EPSG:4326', 'OUTPUTFORMAT': 'GEOJSON', 'FILTER': ROE_FILTER.format(code)})
        out.append({'file': f'roe-{code}.json', 'url': f'{ROE}?{query}', 'licence': LO, 'attribution': 'Sandre, OFB'})
    return out


def log(*args):
    print(time.strftime('%H:%M:%S'), *args, flush=True)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def download(url, path):
    """To a .part file first, so a file with its final name is always whole."""
    part = path.with_name(path.name + '.part')
    request = urllib.request.Request(url, headers={'User-Agent': 'lastbook-region-builder'})
    with urllib.request.urlopen(request, timeout=300) as response, open(part, 'wb') as handle:
        shutil.copyfileobj(response, handle, 1 << 20)
        modified = response.headers.get('Last-Modified', '')
    part.replace(path)
    return modified


def fetch():
    SOURCE.mkdir(parents=True, exist_ok=True)
    known = read_build().get('sources', {})
    fetched = {}
    for source in sources():
        path = SOURCE / source['file']
        entry = dict(known.get(source['file'], {}))
        if path.exists():
            log('kept', source['file'])
        else:
            log('fetching', source['file'])
            entry = {'modified': download(source['url'], path), 'fetched': datetime.date.today().isoformat()}
        found = sha256(path)
        if source.get('sha256') and found != source['sha256']:
            raise SystemExit(f"{path}: SHA-256 {found} is not the expected {source['sha256']}. Delete the file to fetch it again.")
        entry.update({'url': source['url'], 'licence': source['licence'], 'attribution': source['attribution'],
                      'bytes': path.stat().st_size, 'sha256': found, 'sha256_expected': bool(source.get('sha256'))})
        fetched[source['file']] = entry
    write_build({'region': REGION, 'title': TITLE, 'sources': fetched})
    log('sources ready:', len(fetched), 'files,', sum(e['bytes'] for e in fetched.values()), 'bytes')


def read_build():
    try:
        return json.loads(BUILD_JSON.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def write_build(update):
    build = read_build()
    build.update(update)
    BASE.mkdir(parents=True, exist_ok=True)
    temporary = BUILD_JSON.with_name(BUILD_JSON.name + '.tmp')
    temporary.write_text(json.dumps(build, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    temporary.replace(BUILD_JSON)


def safe(names, archive):
    for name in names:
        member = Path(name)
        if member.is_absolute() or '..' in member.parts:
            raise SystemExit(f'{archive}: unsafe member {name}')


def unpack(name, digest=None):
    """Each archive into its own folder, kept while the archive stays the same. Beside the folder, a .sha256 file names
    the archive it came from: an archive replaced under the same name is unpacked again, never read from the old
    folder. digest is the archive's SHA-256 when the caller has already computed it. Downloaded archives are data:
    nothing in them is run."""
    archive = SOURCE / name
    target = UNPACKED / name.rsplit('.', 1)[0]
    marker = target.with_name(target.name + '.sha256')
    digest = digest or sha256(archive)
    if target.exists() and marker.is_file() and marker.read_text().strip() == digest:
        return target
    log('unpacking', name)
    expected = next(s.get('sha256') for s in sources() if s['file'] == name)
    if expected and digest != expected:   # checked again here: the file may have changed since "fetch"
        raise SystemExit(f'{archive}: not the expected file (SHA-256). Delete it and run "fetch" again.')
    marker.unlink(missing_ok=True)
    if target.is_symlink():
        target.unlink()   # a link to a folder unpacked elsewhere: only the link goes, never what it points to
    elif target.exists():
        shutil.rmtree(target)
    temporary = target.with_name(target.name + '.part')
    shutil.rmtree(temporary, ignore_errors=True)
    temporary.mkdir(parents=True)
    if name.endswith('.zip'):
        with zipfile.ZipFile(archive) as handle:
            safe(handle.namelist(), archive)
            handle.extractall(temporary)
    else:
        try:
            import py7zr
        except ImportError:
            program = next((p for p in ('7zz', '7z', '7za') if shutil.which(p)), None)
            if not program:
                raise SystemExit('The IGN archives are .7z files: install py7zr (pip) or a 7z program (7zz, 7z, 7za).')
            subprocess.run([program, 'x', '-y', f'-o{temporary}', str(archive)], check=True, stdout=subprocess.DEVNULL)
        else:
            with py7zr.SevenZipFile(archive, 'r') as handle:
                safe(handle.getnames(), archive)
                handle.extractall(temporary)
    temporary.replace(target)
    marker.write_text(digest + '\n')   # last: a folder without its marker is unpacked again
    return target


def tool(name, *arguments):
    log(name, '...')
    started = time.time()
    subprocess.run([sys.executable, '-I', str(TOOLS / name), *map(str, arguments)], check=True, cwd=ROOT,
                   stdout=subprocess.DEVNULL)
    log(name, 'done in', round(time.time() - started), 's')


def one(folder, pattern):
    found = sorted(folder.rglob(pattern))
    if len(found) != 1:
        raise SystemExit(f'{folder}: expected one {pattern}, found {len(found)}')
    return found[0]


def data_as_of(pbf):
    import osmium
    header = osmium.io.Reader(str(pbf)).header()
    return header.get('osmosis_replication_timestamp') or header.get('timestamp') or ''


def companions(data=None):
    """The small files a map set carries beside its layers, and its list of files."""
    data = data or DATA
    geo = data / 'derived' / 'geo'
    mapdb = geo / 'map.sqlite'   # the detail database of the Southern California map: empty here, as in a state map
    if not mapdb.exists():
        db = sqlite3.connect(mapdb)
        db.executescript('''CREATE TABLE feat(id INTEGER PRIMARY KEY, layer TEXT, cls TEXT, name TEXT, minz INTEGER, geom BLOB);
          CREATE VIRTUAL TABLE feat_idx USING rtree(id, minx, maxx, miny, maxy, minz, maxz);
          CREATE TABLE poi(id INTEGER PRIMARY KEY, cls TEXT, name TEXT, lon REAL, lat REAL);
          CREATE INDEX poi_cls ON poi(cls, lon, lat);
          CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);''')
        db.commit()
        db.close()
    db = sqlite3.connect((geo / 'national.sqlite').as_uri() + '?mode=ro', uri=True)
    features = db.execute('SELECT count(*) FROM feat').fetchone()[0]
    db.close()
    (geo / 'national-status.json').write_text(json.dumps({'state': 'complete', 'stage': 'ready', 'features': features}) + '\n')
    (geo / 'socal-cells.json').write_text('[]\n')
    # The address index is a sidecar beside the map set, as for the other regional builds: not in map-set.json.
    files = {f.relative_to(data).as_posix(): f.stat().st_size for f in sorted(geo.rglob('*'))
             if f.is_file() and f.parent != geo / 'addresses'}
    (data / 'map-set.json').write_text(json.dumps({'name': INDEX, 'files': files, 'bytes': sum(files.values())}, indent=1) + '\n')


def as_built(folder, outputs):
    return bool(outputs) and all((folder / rel).is_file() and (folder / rel).stat().st_size == info['bytes']
                                 and sha256(folder / rel) == info['sha256'] for rel, info in outputs.items())


def recover():
    """Puts the previous map set back in data/ if a build stopped before build.json named the new one: until then the
    previous map set and its receipt are the ones in force. Whether data/ already holds the new map set is read from
    its files, against the outputs build.json records, not from which folders are there."""
    previous, staging, pending = BASE / 'data.previous', BASE / 'data.next', BUILD_JSON.with_name('build.json.next')
    if not pending.exists():
        return
    if DATA.exists() and not staging.exists() and not as_built(DATA, read_build().get('outputs')):
        DATA.replace(staging)      # the new map set had already moved in: it goes back to data.next
    if previous.exists() and not DATA.exists():
        previous.replace(DATA)
    pending.unlink()


def build():
    """Builds into data.next and checks it there. The previous map set in data/ and its receipt in build.json stay in
    force until the new one passes every check and build.json names it: the new receipt is written beside it as
    build.json.next, and renaming that over build.json is the last step. A build that fails or stops before it puts
    the previous map set back, at once or at the start of the next build."""
    recover()
    previous = BASE / 'data.previous'
    if previous.exists():
        shutil.rmtree(previous)    # a copy the last build could not delete; no receipt names it
    fetched = read_build().get('sources', {})
    missing = [s['file'] for s in sources() if s['file'] not in fetched or not (SOURCE / s['file']).exists()]
    if missing:
        raise SystemExit('Run "fetch" first. Missing: ' + ', '.join(missing))
    # The build reads exactly the files build.json records: one replaced since "fetch" would be built from while the
    # receipt named the old one.
    digests = {s['file']: sha256(SOURCE / s['file']) for s in sources()}
    changed = [name for name, digest in digests.items() if digest != fetched[name].get('sha256')]
    if changed:
        raise SystemExit('Changed since "fetch" recorded them: ' + ', '.join(changed) + '. Run "fetch" again.')
    started = time.time()
    staging = BASE / 'data.next'
    shutil.rmtree(staging, ignore_errors=True)   # what a failed build left
    geo = staging / 'derived' / 'geo'
    (geo / 'addresses').mkdir(parents=True)
    pbf = SOURCE / f'{OSM}-latest.osm.pbf'
    osm_zip = f'{OSM}-latest-free.gpkg.zip'
    gpkg = one(unpack(osm_zip, digests[osm_zip]), '*.gpkg')
    as_of = data_as_of(pbf)

    tool('build_map.py', gpkg, geo / 'national.sqlite',
         '--source', f'OpenStreetMap contributors, via Geofabrik {osm_zip} ({ODBL})',
         '--data-as-of', as_of, '--bounds=' + ','.join(map(str, BOUNDS)), '--region', TITLE,
         '--no-buildings', '--no-waterways')   # outlines and river lines come from the BD TOPO below
    tool('build_coast.py', pbf, geo / 'national.sqlite', '--also', SOURCE / 'monaco-latest.osm.pbf',
         '--box=' + SEA_BOX, '--end-via=' + SEA_END_VIA, '--start-via=' + SEA_START_VIA)
    tool('build_addresses_ban.py', '--region', INDEX, '--departments', ','.join(DEPARTMENTS), '--title', TITLE,
         '--box=' + ','.join(map(str, BOUNDS)),
         '--out', geo / 'addresses' / f'{INDEX}.sqlite', *[SOURCE / f'adresses-{code}.csv.gz' for code in DEPARTMENTS])

    by_code = {s['file'].split('_D0')[1][:2]: s['file'] for s in sources() if s['file'].startswith('BDTOPO')}
    topo = [unpack(by_code[code], digests[by_code[code]]) for code in DEPARTMENTS]
    departments = ','.join(DEPARTMENTS)
    tool('build_buildings_bdtopo.py', '--out', geo / 'buildings.sqlite', '--departments', departments, '--osm', pbf, *topo)
    tool('build_places_bdtopo.py', '--out', geo / 'places.sqlite', '--departments', departments,
         '--postcodes', geo / 'addresses' / f'{INDEX}.sqlite', '--region-name', TITLE, *topo)
    roe = [argument for code in DEPARTMENTS for argument in ('--roe', SOURCE / f'roe-{code}.json')]
    tool('build_water_bdtopo.py', '--out', geo / 'water.sqlite', '--departments', departments, *roe, *topo)

    alti = [unpack(s['file'], digests[s['file']]) for s in sources() if s['file'].startswith('BDALTI')]
    tool('build_terrain_bdalti.py', '--src', *alti, '--out', geo / 'terrain.sqlite', '--workers', min(4, os.cpu_count() or 1))
    rpg_zip = next(s['file'] for s in sources() if s['file'].startswith('RPG'))
    rpg = one(unpack(rpg_zip, digests[rpg_zip]), 'RPG_Parcelles.gpkg')
    tool('build_crops_rpg.py', '--rpg', rpg, '--mask', gpkg, '--mask-names', ','.join(DEPARTMENT_NAMES.values()),
         '--out', geo / 'crops.sqlite')

    companions(staging)
    outputs = {f.relative_to(staging).as_posix(): {'bytes': f.stat().st_size, 'sha256': sha256(f)}
               for f in sorted(staging.rglob('*')) if f.is_file()}
    if check(staging, outputs):
        raise SystemExit(f'The new build failed the checks above. It is left in {staging.name}, beside data/; data/ and '
                         'build.json still hold the previous build.')
    receipt = read_build()
    receipt.update({'data_as_of': as_of, 'built': datetime.datetime.now().isoformat(timespec='seconds'),
                    'bounds': list(BOUNDS), 'outputs': outputs})
    pending = BUILD_JSON.with_name('build.json.next')
    try:
        pending.write_text(json.dumps(receipt, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
        if DATA.exists():
            DATA.replace(previous)
        staging.replace(DATA)
        pending.replace(BUILD_JSON)   # from here on, the new map set and its receipt are the ones in force
    except BaseException:
        try:
            recover()   # back as it was, with the receipt that matches it
        except OSError as error:
            log('could not put the previous map set back yet; the next build will:', error)
        raise
    shutil.rmtree(previous, ignore_errors=True)
    log('built', len(outputs), 'files,', sum(o['bytes'] for o in outputs.values()), 'bytes, in', round(time.time() - started), 's')


# Checks. Seven public buildings, at the address the Annuaire de l'administration (service-public.fr) gives for each and
# as the BAN writes it: (number, street, postcode, city as stored, latitude, longitude). The BAN names a Marseille
# address by its arrondissement, and puts the prefecture of Alpes-de-Haute-Provence on an avenue, not a rue.
ADDRESSES = [
    ('8', 'Avenue du Docteur Romieu', '04000', 'Digne-les-Bains', 44.0921, 6.2379),     # prefecture of Alpes-de-Haute-Provence
    ('28', 'Rue Saint-Arey', '05000', 'Gap', 44.5576, 6.0762),                         # prefecture of Hautes-Alpes
    ('147', 'Boulevard du Mercantour', '06200', 'Nice', 43.6754, 7.1997),              # prefecture of Alpes-Maritimes
    ('2', 'Avenue de la Folie', '84000', 'Avignon', 43.9472, 4.8194),                  # prefecture of Vaucluse
    ('52', 'Avenue de Saint-Just', '13004', 'Marseille 4e Arrondissement', 43.3154, 5.4038),   # Bouches-du-Rhône council
    ('22', 'Rue Breteuil', '13006', 'Marseille 6e Arrondissement', 43.2901, 5.3758),   # administrative court
    ('390', 'Avenue des Lices', '83000', 'Toulon', 43.1297, 5.9366),                   # Var council
]
POSTCODES = [('13001', 'Marseille 1er Arrondissement'), ('06000', 'Nice'), ('83000', 'Toulon'), ('84000', 'Avignon'),
             ('04000', 'Digne-les-Bains'), ('05000', 'Gap')]
# A postcode with its commune, as written on an envelope. Not Marseille: the commune spans 16 postcodes, so its place
# names none, and "13001 Marseille" finds the postcode only.
ENVELOPES = [('06000 Nice', 'Nice'), ('83000 Toulon', 'Toulon'), ('05000 Gap', 'Gap')]
PLACES = [('Marseille', 43.30, 5.45), ('Nice', 43.72, 7.25), ('Gap', 44.56, 6.09)]   # Marseille's point is east of the port
COUNTS = [  # (file, statement, at least): about 85 % of the first build's figures, so newer data still passes
    ('national.sqlite', 'SELECT count(*) FROM feat', 1075000),
    ('national.sqlite', "SELECT count(*) FROM poi WHERE cls='hospital'", 165),
    ('national.sqlite', "SELECT count(*) FROM poi WHERE cls='pharmacy'", 1470),
    ('national.sqlite', "SELECT count(*) FROM poi WHERE cls='fuel'", 790),
    ('national.sqlite', "SELECT count(*) FROM feat WHERE layer='ocean'", 1),
    (f'addresses/{INDEX}.sqlite', 'SELECT count(*) FROM addr', 1517000),
    ('buildings.sqlite', "SELECT CAST(value AS INTEGER) FROM meta WHERE key='buildings'", 2915000),
    ('places.sqlite', 'SELECT count(*) FROM place', 93500),
    ('places.sqlite', "SELECT count(*) FROM place WHERE kind='postcode'", 340),
    ('water.sqlite', "SELECT count(*) FROM resource WHERE kind='dam'", 795),
    ('water.sqlite', "SELECT count(*) FROM resource WHERE kind='spring'", 4030),
    ('terrain.sqlite', 'SELECT count(*) FROM tile', 1110),
    ('crops.sqlite', 'SELECT count(*) FROM resource', 11775),
]


def check(data=None, outputs=None):
    """The data only: nothing here imports engine/ or server.py, so this says nothing about how the app searches the
    address index. Returns 1 if anything failed. By default the map set in data/ against the outputs build.json
    records; build() checks a new one in its own folder before it takes their place."""
    data = data or DATA
    geo = data / 'derived' / 'geo'
    failures = []

    def expect(ok, what):
        print('ok  ' if ok else 'FAIL', what, flush=True)
        if not ok:
            failures.append(what)

    def scalar(name, statement):
        db = sqlite3.connect((geo / name).as_uri() + '?mode=ro&immutable=1', uri=True)   # leaves no -shm or -wal file
        try:
            return db.execute(statement).fetchone()[0]
        finally:
            db.close()

    if outputs is None:
        outputs = read_build().get('outputs', {})
    for rel, info in outputs.items():
        f = data / rel
        expect(f.is_file() and f.stat().st_size == info['bytes'] and sha256(f) == info['sha256'], f'{rel}: size and SHA-256 as built')
    expect(bool(outputs), 'build.json lists the outputs')
    layers = ['national.sqlite', 'map.sqlite', 'buildings.sqlite', 'places.sqlite', 'water.sqlite', 'terrain.sqlite',
              'crops.sqlite', f'addresses/{INDEX}.sqlite']
    for name in layers:
        expect((geo / name).is_file() and scalar(name, 'PRAGMA quick_check') == 'ok', f'{name}: SQLite quick_check')
    allowed = set(layers) | {'national-status.json', 'socal-cells.json'}
    extra = sorted(f.relative_to(geo).as_posix() for f in geo.rglob('*') if f.is_file() and f.relative_to(geo).as_posix() not in allowed
                   and not f.name.endswith(('-shm', '-wal')))   # SQLite's own, left by a reader of a WAL database
    expect(not extra, 'derived/geo holds only map set files' + (': ' + ', '.join(extra) if extra else ''))

    expect(scalar('national.sqlite', "SELECT value FROM meta WHERE key='region'") == TITLE, 'national.sqlite names its region')
    expect(scalar('national.sqlite', "SELECT value FROM meta WHERE key='bounds'") == ','.join(map(str, BOUNDS)), 'national.sqlite gives its bounds')
    expect(scalar(f'addresses/{INDEX}.sqlite', "SELECT value FROM meta WHERE key='norm'") == FR_NORM, f'the address index says norm = {FR_NORM}')
    expect(scalar(f'addresses/{INDEX}.sqlite', "SELECT value FROM meta WHERE key='region'") == INDEX, f'the address index says region = {INDEX}')
    map_set = json.loads((data / 'map-set.json').read_text())
    expect(map_set.get('name') == INDEX, f'map-set.json is named {INDEX}')
    expect(not any(name.startswith('derived/geo/addresses/') for name in map_set.get('files', {})),
           'map-set.json leaves the address index out')
    for name, statement, least in COUNTS:
        found = scalar(name, statement)
        expect(found >= least, f'{name}: {statement[7:]} = {found:,} (at least {least:,})')   # [7:] drops 'SELECT '

    west, south, east, north = BOUNDS
    outside = scalar('national.sqlite', f'SELECT count(*) FROM poi WHERE lon<{west} OR lon>{east} OR lat<{south} OR lat>{north}')
    expect(outside == 0, f'every help point is inside the bounds ({outside} outside)')
    for name in ('buildings.sqlite', 'water.sqlite', 'terrain.sqlite', 'crops.sqlite', 'places.sqlite', f'addresses/{INDEX}.sqlite'):
        expect('Licence Ouverte' in (scalar(name, "SELECT value FROM meta WHERE key='source'") or ''), f'{name} names its source and licence')
    home = str(Path.home()).encode()   # a build path would name a machine and an account
    leaks = [f.name for f in sorted(geo.rglob('*.sqlite')) if home in f.read_bytes()]
    expect(not leaks, 'no built file holds a path of this computer' + (': ' + ', '.join(leaks) if leaks else ''))

    addr = sqlite3.connect((geo / 'addresses' / f'{INDEX}.sqlite').as_uri() + '?mode=ro&immutable=1', uri=True)
    meta = dict(addr.execute("SELECT key,value FROM meta WHERE key IN ('count','rows')"))
    # A row whose key is not its street's is the extra row of an address that names a lieu-dit; there are rows - count.
    other = sum(n for street, norm, n in addr.execute('SELECT street,norm,count(*) FROM addr GROUP BY street,norm')
                if normalize_fr(street) != norm)
    expect(other == int(meta.get('rows', 0)) - int(meta.get('count', 0)),
           f'every stored street key is normalize_fr(street) ({FR_NORM}), except {other:,} lieu-dit rows '
           f'(meta: {meta.get("rows")} rows for {meta.get("count")} addresses)')
    for number, street, postcode, city, lat, lon in ADDRESSES:
        found = addr.execute('SELECT city,lat,lon FROM addr WHERE norm=? AND num=? AND zip=?',
                             (normalize_fr(street), number, postcode)).fetchall()
        # Compared through the rule: the spelling may gain an accent, the place may not move (about 300 m).
        same = len(found) == 1 and normalize_fr(found[0][0]) == normalize_fr(city) and \
            abs(found[0][1] - lat) < 0.003 and abs(found[0][2] - lon) < 0.003
        expect(same, f'the index has {number} {street}, {postcode} {city} once ({found})')
    addr.close()

    db = sqlite3.connect((geo / 'places.sqlite').as_uri() + '?mode=ro&immutable=1', uri=True)
    find = ('SELECT p.name, p.detail, p.lat, p.lon FROM place_fts f JOIN place p ON p.id=f.rowid WHERE place_fts MATCH ? '
            'ORDER BY p.rank, bm25(place_fts) LIMIT 200')   # the statement of server.places(), which then puts exact names first
    for postcode, commune in POSTCODES:
        rows = db.execute(find, (f'"{postcode}"*',)).fetchall()
        row = next((r for r in rows if r[0] == postcode), None)
        expect(bool(row) and commune in row[1], f'postcode {postcode} -> {row and row[1]}')
    for words, commune in ENVELOPES:   # a postcode with its commune, as written on an envelope
        rows = db.execute(find, (' '.join(f'"{word}"*' for word in words.split()),)).fetchall()
        expect(any(r[0] == commune for r in rows), f'"{words}" -> {commune} among {len(rows)}')
    for name, lat, lon in PLACES:
        rows = db.execute(find, (f'"{name}"*',)).fetchall()
        row = next((r for r in rows if r[0] == name), None)
        expect(bool(row) and abs(row[2] - lat) < 0.05 and abs(row[3] - lon) < 0.05, f'place {name} -> {row and row[0]}')
    db.close()

    print(f'{len(failures)} failed' if failures else 'all checks passed (data only; French address search in the app is not checked here)')
    return 1 if failures else 0


def demo():
    """The data folder with an empty library beside it, so server.py starts on the map alone. Files are linked, not copied."""
    if not (GEO / 'national.sqlite').exists():
        raise SystemExit('Run "build" first.')
    shutil.rmtree(DEMO, ignore_errors=True)
    for f in sorted(DATA.rglob('*')):
        if f.is_file():
            target = DEMO / f.relative_to(DATA)
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(f, target)
            except OSError:
                shutil.copy2(f, target)
    library = DEMO / 'library-data'
    library.mkdir()
    (library / 'catalog.json').write_text('[]\n')
    (library / 'summary.json').write_text(json.dumps({'resources': 0, 'pdfs': 0, 'pdf_pages': 0, 'web_pages': 0, 'videos': 0,
                                                       'collections': 0, 'document_bytes': 0}) + '\n')
    (DEMO / 'pack.json').write_text(json.dumps({
        'name': 'Lastbook map trial: ' + TITLE, 'size': 'small', 'map': INDEX, 'built': datetime.date.today().isoformat(),
        'sample': False, 'add_ons': [], 'counts': {}, 'known_gaps': [], 'incomplete': 0}, indent=1) + '\n')
    print(f'python3 server.py --data {DEMO.relative_to(ROOT).as_posix()} --no-index')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('step', choices=('fetch', 'build', 'check', 'demo'))
    step = parser.parse_args().step
    sys.exit({'fetch': fetch, 'build': build, 'check': check, 'demo': demo}[step]() or 0)


if __name__ == '__main__':
    main()
