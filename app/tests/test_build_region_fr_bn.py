#!/usr/bin/env python3
"""Offline Basse-Normandie builder regressions: python3 -B -m unittest app.tests.test_build_region_fr_bn.

Nothing here downloads or reads the real sources: the address index is built from a small synthetic BAN file, and
check runs on a small synthetic map set. The French address search itself belongs to the engine's half; the queries it
must answer are in app/tests/fixtures/fr_bn_queries.json, whose consistency is checked here.
"""
import ast
import contextlib
import csv
import gzip
import io
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import tools.build_region_fr_bn as builder
from tools.build_addresses_ban import FR_NORM, US_STATE_CODES, normalize_fr

ROOT = Path(__file__).resolve().parents[2]
BAN_BUILDER = ROOT / 'tools' / 'build_addresses_ban.py'
FIXTURE = json.loads((ROOT / 'app' / 'tests' / 'fixtures' / 'fr_bn_queries.json').read_text(encoding='utf-8'))
HEADER = ('id;id_fantoir;numero;rep;nom_voie;code_postal;code_insee;nom_commune;code_insee_ancienne_commune;'
          'nom_ancienne_commune;x;y;lon;lat;type_position;alias;nom_ld;libelle_acheminement;nom_afnor;source_position;'
          'source_nom_voie;certification_commune;cad_parcelles').split(';')

# BAN rows for the builder to read: public buildings (town halls, a prefecture, public services) as the BAN lists them,
# with a few fields changed to exercise a rule (a lieu-dit, a delegated commune), and invented rows on a street that does
# not exist (Rue de l'Exemple) for what must be rejected. No private home. numero, rep, nom_voie, code_postal,
# code_insee, nom_commune, nom_ancienne_commune, lon, lat, nom_ld
EXAMPLE = "Rue de l'Exemple"
FRENCH = {
    '14': [
        ('3', '', 'Rue Arthur le Duc', '14000', '14118', 'Caen', '', -0.359161, 49.17755, ''),
        ('45', '', 'Rue de Bernières', '14000', '14118', 'Caen', '', -0.35898, 49.182415, ''),
        ('24', 'bis', 'Rue Robert Fossorier', '14800', '14220', 'Deauville', '', 0.075527, 49.358473, ''),
        ('19', '', 'Rue Laitière', '14400', '14047', 'Bayeux', '', -0.702637, 49.276188, ''),
        ('2', '', 'Boulevard Maréchal Montgomery', '14400', '14047', 'Bayeux', '', -0.695192, 49.27027, ''),
        ('23', '', "Route de l'Église", '14700', '14087', 'Bonnœil', '', -0.365592, 48.925813, ''),
        ('2', '', 'Allée du Parc du Breuil', '14270', '14431', "Mézidon Vallée d'Auge", 'Mézidon-Canon', -0.065622, 49.071698, ''),
        ('4', '', 'Place du Marché', '14490', '14035', 'Balleroy-sur-Drôme', 'Balleroy', -0.838642, 49.181366, ''),
        ('2', '', 'Rue du Général de Gaulle', '14112', '14068', 'Biéville-Beuville', '', -0.326991, 49.239086, 'Mairie'),
        ('58', '', 'Rue Saint-Michel', '14130', '14514', "Pont-l'Évêque", "Pont-l'Evêque", 0.183195, 49.285053, ''),
        ('7', '', EXAMPLE, '35000', '35238', 'Rennes', '', -1.6800, 48.1100, ''),          # outside the region
        ('9', 'appt 1', EXAMPLE, '14000', '14118', 'Caen', '', -0.3600, 49.1800, ''),    # a flat, not an index
        ('5', '', EXAMPLE, '14000', '14118', 'Caen', '', 2.3500, 48.8600, ''),           # position in Paris
    ],
    '50': [
        ('10', '', 'Place Napoleon', '50100', '50129', 'Cherbourg-en-Cotentin', 'Cherbourg-Octeville', -1.624154, 49.642366, ''),
        ('6', '', 'Rue Amiral Touraille', '50500', '50099', 'Carentan-les-Marais', 'Saint-Pellerin', -1.179122, 49.297703, 'Saint Pellerin'),
        ('2', '', 'Place Général de Gaulle', '50000', '50502', 'Saint-Lô', '', -1.091982, 49.116046, ''),
        ('92', '', 'Rue de la Sainte Croix', '50430', '50267', 'Lessay', 'Lessay', -1.530297, 49.214155, ''),
        ('8', '', EXAMPLE, '50110', '50129', 'Cherbourg-en-Cotentin', 'Tourlaville', -1.5900, 49.6400, ''),
        ('8', '', EXAMPLE, '50120', '50129', 'Cherbourg-en-Cotentin', 'Équeurdreville-Hainneville', -1.6600, 49.6500, ''),
    ],
    '61': [
        ('39', '', 'Rue Saint-Blaise', '61000', '61001', 'Alençon', '', 0.091457, 48.432467, ''),
        ('1', '', 'Place de la République', '61130', '61038', 'Bellême', '', 0.561513, 48.376627, ''),
        ('2', '', 'Ruelle de Laleu', '61210', '61349', 'Ri', '', -0.137873, 48.790973, 'Ruelle de Laleu'),   # lieu-dit = street
        ('1159', '', "Route de l'Église", '61120', '61072', 'Canapville', '', 0.270841, 48.947646, "L'Église"),
    ],
}


def write_ban(directory, department, rows):
    path = directory / f'adresses-{department}.csv.gz'
    with gzip.open(path, 'wt', encoding='utf-8', newline='') as file:
        writer = csv.writer(file, delimiter=';')
        writer.writerow(HEADER)
        for numero, rep, voie, cp, insee, commune, old, lon, lat, lieu in rows:
            record = dict.fromkeys(HEADER, '')
            record.update(id=f'{insee}_x_{numero}', numero=numero, rep=rep, nom_voie=voie, code_postal=cp,
                          code_insee=insee, nom_commune=commune, nom_ancienne_commune=old, lon=lon, lat=lat,
                          nom_ld=lieu, type_position='entrée')
            writer.writerow([record[name] for name in HEADER])
    return path


def build_french(directory, out, region='FR-BN'):
    """Runs the BAN builder as the region builder does: its own process, isolated (-I)."""
    sources = [str(write_ban(directory, department, rows)) for department, rows in FRENCH.items()]
    return subprocess.run([sys.executable, '-I', str(BAN_BUILDER), '--region', region, '--departments', '14,50,61',
                           '--out', str(out), *sources], capture_output=True, text=True)


def imported_modules(path):
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module or '')
    return names


class DataHalfTests(unittest.TestCase):
    def test_the_builders_import_nothing_from_the_app(self):
        """The data half stands alone: the engine and server.py can change without changing what gets built."""
        tools = ['build_region_fr_bn.py', 'build_addresses_ban.py', 'build_buildings_bdtopo.py', 'build_places_bdtopo.py',
                 'build_water_bdtopo.py', 'build_terrain_bdalti.py', 'build_crops_rpg.py', 'gpkg_reader.py', 'lambert93.py']
        for name in tools:
            with self.subTest(tool=name):
                app = {m for m in imported_modules(ROOT / 'tools' / name) if m.split('.')[0] in ('engine', 'server', 'app')}
                self.assertEqual(app, set())

    def test_the_us_state_codes_are_the_engines(self):
        """An index named after one of these would share a US state's file name, so the builder's
        refusal list must be the engine's list."""
        from engine.address_search import STATE_CODES
        self.assertEqual(US_STATE_CODES, set(STATE_CODES))


class SchemeTests(unittest.TestCase):
    def test_fixture_and_builder_name_the_same_scheme(self):
        """The index records meta norm = fr-1; a search reads that key to choose the rule, so both must agree."""
        self.assertEqual((FIXTURE['norm'], FIXTURE['region']), (FR_NORM, builder.INDEX))
        self.assertEqual(FIXTURE['index_contract']['meta']['norm'], FR_NORM)
        self.assertEqual(FIXTURE['index_filename'], f'{builder.INDEX}.sqlite')

    def test_spellings_people_type_meet_in_one_key(self):
        for example in FIXTURE['normalization_examples']:
            with self.subTest(text=example['input']):
                self.assertEqual(normalize_fr(example['input']), example['expected'])
        self.assertEqual(normalize_fr("Rue de l'Église"), 'rue eglise')
        self.assertEqual(normalize_fr('R. de l’Eglise'), 'rue eglise')
        self.assertEqual(normalize_fr('Bonnœil'), 'bonnoeil')                  # œ is two letters, not one dropped
        self.assertEqual(normalize_fr('Saint-Lô'), normalize_fr('ST LO'))
        self.assertEqual(normalize_fr('Place du Général de Gaulle'), 'place general gaulle')
        self.assertEqual(normalize_fr('Église'), 'eglise')     # a decomposed É, as macOS can give it


class BanIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.out = Path(cls.temp.name) / 'geo' / 'addresses' / 'FR-BN.sqlite'
        cls.build = build_french(Path(cls.temp.name), cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def rows(self, sql, *args):
        db = sqlite3.connect(self.out)
        try:
            return db.execute(sql, args).fetchall()
        finally:
            db.close()

    def test_builder_output(self):
        self.assertEqual(self.build.returncode, 0, self.build.stderr)
        self.assertIn("rejected: {'outside the region': 1, 'unit in the repetition index': 1, 'position': 1}",
                      self.build.stdout)
        columns = [row[1] for row in self.rows('PRAGMA table_info(addr)')]
        indexes = {name: [col[2] for col in self.rows(f'PRAGMA index_info({name})')]
                   for _, name, *_ in self.rows('PRAGMA index_list(addr)')}
        meta = dict(self.rows('SELECT key, value FROM meta'))
        self.assertEqual(columns, ['num', 'street', 'norm', 'city', 'state', 'zip', 'lat', 'lon'])
        self.assertEqual(indexes, {'addr_norm': ['norm', 'num'], 'addr_num_norm': ['num', 'norm']})
        self.assertEqual((meta['norm'], meta['region'], meta['count']), ('fr-1', 'FR-BN', '20'))
        self.assertEqual(meta['rows'], '23')     # three lieu-dit rows
        self.assertEqual(self.rows("SELECT num FROM addr WHERE street = 'Rue Robert Fossorier'"), [('24bis',)])
        self.assertEqual(self.rows("SELECT city, state FROM addr WHERE street = 'Rue Amiral Touraille' AND norm LIKE 'rue%'"),
                         [('Carentan-les-Marais (Saint-Pellerin)', 'FR-BN')])
        self.assertEqual(sorted(self.rows("SELECT city FROM addr WHERE street = ? AND num = '8'", EXAMPLE)),
                         [('Cherbourg-en-Cotentin (Tourlaville)',), ('Cherbourg-en-Cotentin (Équeurdreville-Hainneville)',)])
        # a delegated commune named like its commune, accents aside, is not repeated
        self.assertEqual(self.rows("SELECT city FROM addr WHERE street = 'Rue de la Sainte Croix'"), [('Lessay',)])
        self.assertEqual(self.rows("SELECT city FROM addr WHERE street = 'Rue Saint-Michel'"), [("Pont-l'Évêque",)])

    def test_rows_follow_the_index_contract(self):
        """The norm column is the street through fr-1, except the extra row of an address that names a lieu-dit."""
        self.assertEqual(self.rows("SELECT norm FROM addr WHERE street = 'Place Général de Gaulle'"), [('place general gaulle',)])
        self.assertEqual(self.rows("SELECT norm FROM addr WHERE street = 'Rue du Général de Gaulle' ORDER BY norm"),
                         [('mairie',), ('rue general gaulle',)])
        self.assertEqual(self.rows('SELECT norm FROM addr WHERE street = ? ORDER BY norm', "Route de l'Église"),
                         [('eglise',), ('route eglise',), ('route eglise',)])     # Canapville's lieu-dit, Bonnœil without
        self.assertEqual(self.rows("SELECT norm FROM addr WHERE street = 'Ruelle de Laleu'"), [('ruelle laleu',)])   # lieu-dit = street

    def test_builder_refuses_a_us_state_code(self):
        result = build_french(Path(self.temp.name), Path(self.temp.name) / 'ME.sqlite', region='ME')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('US state code', result.stderr)
        self.assertFalse((Path(self.temp.name) / 'ME.sqlite').exists())


class FixtureContractTests(unittest.TestCase):
    """Each expected answer must follow from the fixture rows by the rules the fixture states, so a search that fails
    one of them has a real gap, not an impossible expectation."""

    rows = {row['id']: row for row in FIXTURE['address_rows']}

    @staticmethod
    def places(city):
        match = re.fullmatch(r'(.*?) \((.*)\)', city)
        commune, delegated = (match[1], match[2]) if match else (city, '')
        names = [normalize_fr(commune)]
        if delegated:
            old = normalize_fr(delegated)
            names += [old, f'{old} {names[0]}', f'{names[0]} {old}']
        return commune, delegated, names

    def answer(self, case):
        lookup, wanted = case['lookup'], case.get('filter', {})
        return sorted(key for key, row in self.rows.items()
                      if row['num'] == lookup['num'] and row['norm'].startswith(lookup['norm_prefix'])
                      and row['zip'] == wanted.get('zip', row['zip'])
                      and any(name.startswith(wanted.get('place_prefix', '')) for name in self.places(row['city'])[2]))

    def test_rows_follow_the_index_contract(self):
        for row in self.rows.values():
            with self.subTest(row=row['id']):
                lieu_dit = row['id'].endswith('-lieu-dit')
                self.assertEqual(row['norm'] == normalize_fr(row['street']), not lieu_dit)
                self.assertEqual(row['state'], builder.INDEX)
                self.assertRegex(row['num'], r'^[1-9][0-9]*[a-z]*$')        # the form build_addresses_ban stores
                self.assertRegex(row['zip'], r'^(14|50|61)[0-9]{3}$')

    def test_lookups_name_the_query_in_the_index_spelling(self):
        """A query's street folds to its lookup key, so the expectation is reachable through normalize_fr."""
        for case in FIXTURE['address_queries'] + FIXTURE['no_house_queries']:
            with self.subTest(query=case['query']):
                self.assertIn(case['lookup']['norm_prefix'], normalize_fr(case['query']))
                place = case.get('filter', {}).get('place_prefix')
                if place:
                    self.assertIn(place, normalize_fr(case['query']))

    def test_expected_houses_follow_from_the_rows(self):
        for case in FIXTURE['address_queries'] + FIXTURE['no_house_queries']:
            with self.subTest(query=case['query']):
                self.assertEqual(self.answer(case), sorted(case['expected_fixture_ids']))
        self.assertTrue(all(case['expected_fixture_ids'] for case in FIXTURE['address_queries']))

    def test_lieu_dit_rows_come_after_street_rows(self):
        for case in FIXTURE['address_queries']:
            flags = [key.endswith('-lieu-dit') for key in case['expected_fixture_ids']]
            self.assertEqual(flags, sorted(flags), case['query'])

    def test_names_are_written_the_french_way(self):
        for case in FIXTURE['address_queries']:
            if 'expected_name' not in case:
                continue
            with self.subTest(query=case['query']):
                row = self.rows[case['expected_fixture_ids'][0]]
                number, suffix = re.fullmatch(r'([0-9]+)([a-z]*)', row['num']).groups()
                spaced = f'{number} {suffix}' if suffix in ('bis', 'ter', 'quater', 'quinquies') else number + suffix.upper()
                commune, delegated, _ = self.places(row['city'])
                self.assertEqual(case['expected_name'], f"{spaced} {row['street']}")
                self.assertEqual(case['expected_detail'],
                                 ', '.join(part for part in (delegated, f"{row['zip']} {commune}") if part))
        self.assertIn({'query': '24 bis rue Robert Fossorier Deauville', 'name': '24 bis Rue Robert Fossorier'},
                      [{'query': c['query'], 'name': c.get('expected_name')} for c in FIXTURE['address_queries']])

    def test_place_queries_are_not_addresses(self):
        self.assertTrue(all(case['must_not_be_address'] for case in FIXTURE['place_queries']))
        self.assertIn('14000 Caen', [case['query'] for case in FIXTURE['place_queries']])


def small_sqlite(path, script, rows=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript(script)
    for statement, values in rows:
        db.executemany(statement, values)
    db.commit()
    db.close()


LO = 'IGN, Licence Ouverte 2.0'
META = 'CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);'


class CheckTests(unittest.TestCase):
    """check on a small synthetic map set: it passes when the files are as built and fails, without the engine, when
    the address index drifts from its rule, loses a house, or a file changes after the build."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.data, self.geo = base / 'data', base / 'data' / 'derived' / 'geo'
        for name, value in (('BASE', base), ('DATA', self.data), ('GEO', self.geo), ('BUILD_JSON', base / 'build.json'),
                            ('SOURCE', base / 'source'), ('UNPACKED', base / 'unpacked'), ('DEMO', base / 'demo'),
                            ('ADDRESSES', [('45', 'Rue de Bernières', '14000', 'Caen', 49.182415, -0.35898),
                                           ('10', 'Place Napoléon', '50100', 'Cherbourg-en-Cotentin (Cherbourg-Octeville)',
                                            49.642366, -1.624154)]),
                            ('COUNTS', [('national.sqlite', 'SELECT count(*) FROM feat', 1),
                                        ('addresses/FR-BN.sqlite', 'SELECT count(*) FROM addr', 20)]),
                            ('POSTCODES', [('14000', 'Caen')]), ('PLACES', [('Caen', 49.18, -0.37)])):
            patcher = mock.patch.object(builder, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        west, south, east, north = builder.BOUNDS
        small_sqlite(self.geo / 'national.sqlite',
                     'CREATE TABLE feat(id INTEGER PRIMARY KEY, layer TEXT, cls TEXT, name TEXT, minz INTEGER, geom BLOB);'
                     'CREATE TABLE poi(id INTEGER PRIMARY KEY, cls TEXT, name TEXT, lon REAL, lat REAL);' + META,
                     [("INSERT INTO feat(layer,cls) VALUES (?,?)", [('road', 'primary'), ('ocean', 'ocean')]),
                      ('INSERT INTO poi(cls,name,lon,lat) VALUES (?,?,?,?)', [('hospital', 'CHU', -0.35, 49.2)]),
                      ('INSERT INTO meta VALUES (?,?)', [('region', builder.TITLE), ('bounds', f'{west},{south},{east},{north}')])])
        for name in ('buildings.sqlite', 'water.sqlite', 'terrain.sqlite', 'crops.sqlite'):
            small_sqlite(self.geo / name, META, [('INSERT INTO meta VALUES (?,?)', [('source', LO)])])
        small_sqlite(self.geo / 'places.sqlite',
                     'CREATE TABLE place(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, detail TEXT, lat REAL, lon REAL, rank INTEGER);'
                     "CREATE VIRTUAL TABLE place_fts USING fts5(name, detail, content='place', content_rowid='id');" + META,
                     [('INSERT INTO place(name,kind,detail,lat,lon,rank) VALUES (?,?,?,?,?,?)',
                       [('Caen', 'commune', 'Calvados · 14000', 49.18, -0.37, 1), ('14000', 'postcode', 'Caen · Calvados', 49.18, -0.37, 2),
                        ('Cherbourg-en-Cotentin', 'commune', 'Manche · 50100', 49.63, -1.62, 1)]),
                      ("INSERT INTO place_fts(place_fts) VALUES ('rebuild')", [()]), ('INSERT INTO meta VALUES (?,?)', [('source', LO)])])
        result = build_french(base, self.geo / 'addresses' / 'FR-BN.sqlite')
        self.assertEqual(result.returncode, 0, result.stderr)
        builder.companions()
        self.record_outputs()

    def record_outputs(self):
        outputs = {f.relative_to(self.data).as_posix(): {'bytes': f.stat().st_size, 'sha256': builder.sha256(f)}
                   for f in sorted(self.data.rglob('*')) if f.is_file()}
        builder.write_build({'outputs': outputs})

    def run_check(self):
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            status = builder.check()
        lines = printed.getvalue().splitlines()
        return status, [line[5:] for line in lines if line.startswith('FAIL')], lines

    def change_index(self, statement):
        db = sqlite3.connect(self.geo / 'addresses' / 'FR-BN.sqlite')
        db.execute(statement)
        db.commit()
        db.close()
        self.record_outputs()     # as if built so: only the check of the content can catch it

    def test_a_map_set_as_built_passes_without_the_engine(self):
        before = set(sys.modules)
        status, failed, lines = self.run_check()
        self.assertEqual((status, failed), (0, []), '\n'.join(lines))
        self.assertIn('all checks passed (data only; French address search in the app is not checked here)', lines)
        self.assertFalse({m for m in set(sys.modules) - before if m.split('.')[0] in ('engine', 'server')})
        self.assertIn('ok   the index has 10 Place Napoléon, 50100 Cherbourg-en-Cotentin (Cherbourg-Octeville) once '
                      "([('Cherbourg-en-Cotentin (Cherbourg-Octeville)', 49.642366, -1.624154)])", lines)

    def test_a_key_that_is_not_the_rule_fails(self):
        self.change_index("UPDATE addr SET norm = 'r bernieres' WHERE street = 'Rue de Bernières'")
        status, failed, _ = self.run_check()
        self.assertEqual(status, 1)
        self.assertTrue(any(line.startswith('every stored street key is normalize_fr(street)') for line in failed), failed)
        self.assertTrue(any(line.startswith('the index has 45 Rue de Bernières') for line in failed), failed)

    def test_a_moved_or_missing_house_fails(self):
        self.change_index("UPDATE addr SET lat = lat + 0.01 WHERE street = 'Place Napoleon'")
        failed = self.run_check()[1]
        self.assertEqual(len(failed), 1, failed)
        self.assertTrue(failed[0].startswith('the index has 10 Place Napoléon, 50100 Cherbourg-en-Cotentin (Cherbourg-Octeville) once'))
        self.change_index("DELETE FROM addr WHERE street = 'Place Napoleon'")
        self.assertEqual(len(self.run_check()[1]), 1)

    def test_a_file_changed_after_the_build_fails(self):
        (self.geo / 'socal-cells.json').write_text('[1]\n')
        self.assertEqual(self.run_check()[1], ['derived/geo/socal-cells.json: size and SHA-256 as built'])

    def test_an_index_with_another_rule_fails(self):
        self.change_index("UPDATE meta SET value = 'us' WHERE key = 'norm'")
        self.assertEqual(self.run_check()[1], ['the address index says norm = fr-1'])

    def test_the_address_index_stays_out_of_the_map_set_list(self):
        listed = json.loads((self.data / 'map-set.json').read_text())
        self.assertEqual(listed['name'], 'FR-BN')
        self.assertIn('derived/geo/national.sqlite', listed['files'])
        self.assertFalse([name for name in listed['files'] if 'addresses' in name])

    def test_demo_links_the_data_beside_an_empty_library(self):
        with contextlib.redirect_stdout(io.StringIO()) as printed, mock.patch.object(builder, 'ROOT', builder.BASE):
            builder.demo()
        demo = builder.DEMO
        self.assertIn('server.py --data', printed.getvalue())
        self.assertEqual((demo / 'library-data' / 'catalog.json').read_text(), '[]\n')
        self.assertEqual(json.loads((demo / 'pack.json').read_text())['map'], 'FR-BN')
        self.assertEqual((demo / 'derived' / 'geo' / 'national.sqlite').read_bytes(),
                         (self.geo / 'national.sqlite').read_bytes())


class SourceTests(unittest.TestCase):
    def test_geofabrik_geopackage_is_in_the_region_directory(self):
        name = 'basse-normandie-latest-free.gpkg.zip'
        urls = {s['file']: s['url'] for s in builder.sources()}
        self.assertEqual(urls[name], f'https://download.geofabrik.de/europe/france/basse-normandie/{name}')

    def test_dated_archives_are_pinned(self):
        """The IGN editions are dated, so each has the checksum fetch and build require; the rest are recorded."""
        sources = builder.sources()
        self.assertEqual(len({s['file'] for s in sources}), len(sources))
        for source in sources:
            with self.subTest(file=source['file']):
                self.assertTrue(source['url'].startswith('https://'))
                self.assertIn(source['licence'], ('ODbL 1.0', 'Licence Ouverte 2.0'))
                self.assertEqual(bool(source.get('sha256')), source['file'].endswith('.7z'))
        self.assertEqual({s['file'] for s in sources if s['file'].startswith('adresses-')},
                         {f'adresses-{code}.csv.gz' for code in builder.DEPARTMENTS})

    def test_an_archive_member_outside_its_folder_is_refused(self):
        builder.safe(['BDTOPO/1_DONNEES/a.gpkg'], 'archive')
        for name in ('../escape.gpkg', '/etc/passwd', 'a/../../b'):
            with self.subTest(member=name), self.assertRaises(SystemExit):
                builder.safe([name], 'archive')

    def test_an_archive_that_is_not_the_pinned_edition_is_not_unpacked(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, unpacked = Path(tmp) / 'source', Path(tmp) / 'unpacked'
            source.mkdir()
            name = next(s['file'] for s in builder.sources() if s['file'].startswith('BDALTI'))
            (source / name).write_bytes(b'not the IGN archive')
            with mock.patch.object(builder, 'SOURCE', source), mock.patch.object(builder, 'UNPACKED', unpacked), \
                    mock.patch.object(builder, 'log', lambda *args: None), self.assertRaises(SystemExit):
                builder.unpack(name)
            self.assertFalse(unpacked.exists() and any(unpacked.iterdir()))

    def test_a_linked_folder_is_replaced_without_touching_what_it_points_to(self):
        """An unpacked folder may be a link to an extract kept elsewhere: unpacking again removes the link only."""
        with tempfile.TemporaryDirectory() as tmp:
            source, unpacked, elsewhere = Path(tmp) / 'source', Path(tmp) / 'unpacked', Path(tmp) / 'elsewhere'
            name = 'basse-normandie-latest-free.gpkg.zip'
            source.mkdir()
            unpacked.mkdir()
            elsewhere.mkdir()
            (elsewhere / 'kept.gpkg').write_bytes(b'an extract kept elsewhere')
            (unpacked / 'basse-normandie-latest-free.gpkg').symlink_to(elsewhere, target_is_directory=True)
            with zipfile.ZipFile(source / name, 'w') as archive:
                archive.writestr('new.gpkg', b'new')
            with mock.patch.object(builder, 'SOURCE', source), mock.patch.object(builder, 'UNPACKED', unpacked), \
                    mock.patch.object(builder, 'log', lambda *args: None):
                target = builder.unpack(name)
            self.assertFalse(target.is_symlink())
            self.assertEqual(sorted(f.name for f in target.iterdir()), ['new.gpkg'])
            self.assertEqual((elsewhere / 'kept.gpkg').read_bytes(), b'an extract kept elsewhere')

    def test_build_asks_for_fetch_first(self):
        with mock.patch.object(builder, 'read_build', lambda: {}), self.assertRaises(SystemExit) as stop:
            builder.build()
        self.assertIn('Run "fetch" first', str(stop.exception))


def literal(path, name):
    """A module-level literal (a dict of crops and colours) read without importing the module, which needs numpy."""
    for node in ast.parse(path.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and any(getattr(target, 'id', None) == name for target in node.targets):
            return ast.literal_eval(node.value)
    raise LookupError(f'{path.name}: no {name}')


class CropColourTests(unittest.TestCase):
    def test_the_map_reads_every_crop_colour_the_builders_draw(self):
        """A click on a coloured patch names the crop whose colour in web/map.js (CROP_RGB) is nearest, then opens a
        block of that crop. Each crop the US and RPG builders write must be there, by its own name and colour, and be
        the nearest to its own colour: otherwise a chestnut patch would open a walnut block."""
        script = (ROOT / 'web' / 'map.js').read_text(encoding='utf-8')
        reader = {name: tuple(rgb) for name, rgb in json.loads(re.search(r'const CROP_RGB = (\{.*?\});', script)[1]).items()}
        us = {name: rgb for name, _, rgb in literal(ROOT / 'tools' / 'build_crops.py', 'CROPS').values()}
        drawn = literal(ROOT / 'tools' / 'build_crops_rpg.py', 'NEW_RGB')
        french = {name for name, _ in literal(ROOT / 'tools' / 'build_crops_rpg.py', 'CODES').values()}
        for name in sorted(set(us) | french):
            colour = drawn.get(name) or us[name]
            with self.subTest(crop=name):
                self.assertEqual(reader.get(name), colour)
                nearest = min(reader, key=lambda other: sum((a - b) ** 2 for a, b in zip(reader[other], colour)))
                self.assertEqual(nearest, name)
        self.assertEqual(len(set(reader.values())), len(reader), 'two crops share a colour')


class RebuildTests(unittest.TestCase):
    """build() on stand-in sources and tools: an archive replaced under the same name is unpacked again, a build reads
    only what fetch recorded, and a rebuild that fails or stops before build.json names the new map set leaves the
    previous map set and its receipt as they were. The map tools are replaced by one that writes, in each output, the
    OpenStreetMap GeoPackage it was given, so the map set shows which archive it came from; the .7z archives, which
    need py7zr or a 7z program, are not unpacked here."""

    OSM_ZIP = 'basse-normandie-latest-free.gpkg.zip'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = base = Path(tmp.name)
        data = base / 'data'
        unpack = builder.unpack
        self.checks = []

        def stand_in_unpack(name, digest=None):
            if name == self.OSM_ZIP:
                return unpack(name, digest)
            folder = base / 'stand-in' / name   # a .7z archive: one stand-in file where the build looks for its data
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'RPG_Parcelles.gpkg').touch()
            return folder

        def stand_in_check(folder, outputs):
            self.checks.append(folder)
            return self.check_result

        unpinned = [dict(source, sha256=None) for source in builder.sources()]   # stand-in bytes, not the IGN editions
        for name, value in (('BASE', base), ('DATA', data), ('GEO', data / 'derived' / 'geo'),
                            ('BUILD_JSON', base / 'build.json'), ('SOURCE', base / 'source'),
                            ('UNPACKED', base / 'unpacked'), ('sources', lambda: unpinned), ('unpack', stand_in_unpack),
                            ('tool', self.stand_in_tool), ('data_as_of', lambda pbf: '2026-11-16'),
                            ('companions', lambda folder=None: None), ('check', stand_in_check),
                            ('log', lambda *args: None)):
            patcher = mock.patch.object(builder, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.check_result = 0
        builder.SOURCE.mkdir()
        for source in unpinned:
            (builder.SOURCE / source['file']).write_bytes(b'stand-in ' + source['file'].encode())
        self.write_osm(b'edition 1')

    def stand_in_tool(self, name, *arguments):
        arguments = list(map(str, arguments))
        out = arguments[1] if name in ('build_map.py', 'build_coast.py') else arguments[arguments.index('--out') + 1]
        gpkg = arguments[0] if name == 'build_map.py' else arguments[arguments.index('--mask') + 1] if name == 'build_crops_rpg.py' else None
        if gpkg:
            Path(out).write_bytes(Path(gpkg).read_bytes())
        elif not Path(out).exists():
            Path(out).write_bytes(name.encode())

    def write_osm(self, content):
        with zipfile.ZipFile(builder.SOURCE / self.OSM_ZIP, 'w') as archive:
            archive.writestr('gis_osm_free_1.gpkg', content)

    def fetch(self):
        with mock.patch.object(builder, 'download', side_effect=AssertionError('no download in a test')):
            builder.fetch()

    def built(self):
        """The edition the map set in data/ came from, after checking it against the receipt in build.json."""
        receipt = builder.read_build()['outputs']
        on_disk = {f.relative_to(builder.DATA).as_posix() for f in builder.DATA.rglob('*') if f.is_file()}
        self.assertEqual(set(receipt), on_disk)
        for rel, info in receipt.items():
            self.assertEqual(builder.sha256(builder.DATA / rel), info['sha256'], rel)
        national = (builder.DATA / 'derived' / 'geo' / 'national.sqlite').read_bytes()
        self.assertEqual((builder.DATA / 'derived' / 'geo' / 'crops.sqlite').read_bytes(), national)
        return national

    def test_first_build_changed_archive_then_failed_retry(self):
        self.fetch()
        builder.build()
        self.assertEqual(self.built(), b'edition 1')
        self.assertEqual(self.checks, [self.base / 'data.next'])   # checked before it took the place of data/
        self.assertFalse((self.base / 'data.next').exists())
        self.assertFalse((self.base / 'data.previous').exists())

        self.write_osm(b'edition 2')   # a newer extract under the same name
        with self.assertRaises(SystemExit) as stop:
            builder.build()            # not recorded yet: nothing is built from it
        self.assertIn(f'Changed since "fetch" recorded them: {self.OSM_ZIP}', str(stop.exception))
        self.assertEqual(self.built(), b'edition 1')
        self.fetch()
        builder.build()
        self.assertEqual(self.built(), b'edition 2')   # not the old unpacked folder
        self.assertFalse((self.base / 'data.previous').exists())
        self.assertEqual(builder.read_build()['sources'][self.OSM_ZIP]['sha256'], builder.sha256(builder.SOURCE / self.OSM_ZIP))

        (builder.SOURCE / self.OSM_ZIP).write_bytes(b'not a zip archive')   # an input that cannot be read
        self.fetch()
        receipt = builder.BUILD_JSON.read_text()
        with self.assertRaises(zipfile.BadZipFile):
            builder.build()
        self.assertEqual(self.built(), b'edition 2')
        self.assertEqual(json.loads(builder.BUILD_JSON.read_text())['outputs'], json.loads(receipt)['outputs'])

    def test_a_build_that_fails_its_checks_leaves_the_previous_one(self):
        self.fetch()
        builder.build()
        receipt = builder.read_build()['outputs']
        self.write_osm(b'edition 2')
        self.fetch()
        self.check_result = 1
        with self.assertRaises(SystemExit) as stop:
            builder.build()
        self.assertIn('data/ and build.json still hold the previous build', str(stop.exception))
        self.assertEqual(self.built(), b'edition 1')
        self.assertEqual(builder.read_build()['outputs'], receipt)
        self.assertEqual((self.base / 'data.next' / 'derived' / 'geo' / 'national.sqlite').read_bytes(), b'edition 2')

    def test_a_failed_last_rename_puts_the_previous_one_back(self):
        self.fetch()
        builder.build()
        receipt = builder.read_build()['outputs']
        self.write_osm(b'edition 2')
        self.fetch()
        replace = Path.replace

        def refused(path, target):
            if path.name == 'data.next':
                raise PermissionError('in use')   # e.g. a file held open by another program on Windows
            return replace(path, target)

        with mock.patch.object(Path, 'replace', refused), self.assertRaises(PermissionError):
            builder.build()
        self.assertEqual(self.built(), b'edition 1')
        self.assertEqual(builder.read_build()['outputs'], receipt)
        self.assertFalse((self.base / 'data.previous').exists())

    def test_a_build_stopped_between_the_renames_is_put_back_first(self):
        self.fetch()
        builder.build()
        receipt = builder.read_build()['outputs']
        self.write_osm(b'edition 2')
        self.fetch()
        replace = Path.replace

        def stopped(path, target):
            if path.name == 'data.next':
                raise KeyboardInterrupt   # after the first rename, before the second; nothing is put back yet
            return replace(path, target)

        with mock.patch.object(Path, 'replace', stopped), mock.patch.object(builder, 'recover'), \
                self.assertRaises(KeyboardInterrupt):
            builder.build()
        self.assertFalse(builder.DATA.exists())
        self.check_result = 1
        with self.assertRaises(SystemExit):
            builder.build()   # fails its checks: the previous map set is back in data/ all the same
        self.assertEqual(self.built(), b'edition 1')
        self.assertEqual(builder.read_build()['outputs'], receipt)
        self.assertFalse((self.base / 'data.previous').exists())


    def test_a_refused_receipt_puts_the_previous_one_back_with_it(self):
        self.fetch()
        builder.build()
        receipt = builder.read_build()['outputs']
        self.write_osm(b'edition 2')
        self.fetch()
        replace = Path.replace

        def refused(path, target):
            if path.name == 'build.json.next':
                raise PermissionError('in use')   # only the last step: both map sets have already moved
            return replace(path, target)

        with mock.patch.object(Path, 'replace', refused), self.assertRaises(PermissionError):
            builder.build()
        self.assertEqual(self.built(), b'edition 1')   # the map in data/ is the one build.json names
        self.assertEqual(builder.read_build()['outputs'], receipt)
        self.assertFalse((self.base / 'data.previous').exists())
        self.assertFalse((self.base / 'build.json.next').exists())

        self.check_result = 1
        with self.assertRaises(SystemExit):
            builder.build()   # a retry that fails its checks
        self.assertEqual(self.built(), b'edition 1')
        self.check_result = 0
        builder.build()
        self.assertEqual(self.built(), b'edition 2')
        self.assertFalse((self.base / 'data.previous').exists())

    def test_a_build_stopped_after_the_renames_is_put_back_first(self):
        self.fetch()
        builder.build()
        receipt = builder.read_build()['outputs']
        self.write_osm(b'edition 2')
        self.fetch()
        replace = Path.replace

        def stopped(path, target):
            if path.name == 'build.json.next':
                raise KeyboardInterrupt   # the process ends here, before it can put anything back
            return replace(path, target)

        with mock.patch.object(Path, 'replace', stopped), mock.patch.object(builder, 'recover'), \
                self.assertRaises(KeyboardInterrupt):
            builder.build()
        self.assertEqual((builder.DATA / 'derived' / 'geo' / 'national.sqlite').read_bytes(), b'edition 2')
        self.assertTrue((self.base / 'build.json.next').exists())   # the receipt that was not yet in force

        self.check_result = 1
        with self.assertRaises(SystemExit):
            builder.build()   # fails its checks: the previous map set and its receipt are back all the same
        self.assertEqual(self.built(), b'edition 1')
        self.assertEqual(builder.read_build()['outputs'], receipt)
        self.assertFalse((self.base / 'data.previous').exists())
        self.assertFalse((self.base / 'build.json.next').exists())


    def test_a_first_build_whose_receipt_is_refused_leaves_no_map_without_one(self):
        self.fetch()
        replace = Path.replace

        def refused(path, target):
            if path.name == 'build.json.next':
                raise PermissionError('in use')
            return replace(path, target)

        with mock.patch.object(Path, 'replace', refused), self.assertRaises(PermissionError):
            builder.build()
        self.assertFalse(builder.DATA.exists())   # no map set that build.json does not name
        self.assertNotIn('outputs', builder.read_build())
        self.assertEqual((self.base / 'data.next' / 'derived' / 'geo' / 'national.sqlite').read_bytes(), b'edition 1')
        builder.build()
        self.assertEqual(self.built(), b'edition 1')

    def test_a_copy_left_from_an_earlier_build_is_never_put_back(self):
        self.fetch()
        builder.build()
        stale = self.base / 'data.previous'
        shutil.copytree(builder.DATA, stale)      # an old copy the last build could not delete
        (stale / 'derived' / 'geo' / 'national.sqlite').write_bytes(b'edition 0')
        shutil.rmtree(builder.DATA)               # and data/ removed by hand
        self.check_result = 1
        with self.assertRaises(SystemExit):
            builder.build()
        self.assertFalse(builder.DATA.exists())
        self.assertFalse(stale.exists())

    def test_a_receipt_left_before_the_renames_never_moves_the_map_in_force(self):
        self.fetch()
        builder.build()
        receipt = builder.read_build()['outputs']
        self.write_osm(b'edition 2')
        self.fetch()
        replace = Path.replace

        def stopped(path, target):
            if path == builder.DATA:
                raise KeyboardInterrupt   # the new receipt is written, nothing has moved yet
            return replace(path, target)

        with mock.patch.object(Path, 'replace', stopped), mock.patch.object(builder, 'recover'), \
                self.assertRaises(KeyboardInterrupt):
            builder.build()
        self.assertTrue((self.base / 'build.json.next').exists())
        shutil.rmtree(self.base / 'data.next')   # removed by hand, to free the space
        self.check_result = 1
        with self.assertRaises(SystemExit):
            builder.build()
        self.assertEqual(self.built(), b'edition 1')
        self.assertEqual(builder.read_build()['outputs'], receipt)
        self.assertFalse((self.base / 'build.json.next').exists())


if __name__ == '__main__':
    unittest.main()
