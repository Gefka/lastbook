"""French address search: an index whose meta says norm = fr-1 (tools/build_addresses_ban.py) is read the French way.

The query cases are shared with the data half in app/tests/fixtures/fr_bn_queries.json. The US and German searches must
not change: UnchangedTests runs US and Berlin queries through the engine of the last main commit that touched
engine/address_search.py (read from git) and through this one, with and without a French index installed.
"""
import json
import sqlite3
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import engine.address_search as address_search
from engine.address_search import (find_addresses, fold, is_address_query, is_french_address_query,
                                   is_french_postcode_query, normalize_fr)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / 'fixtures'
FIXTURE = json.loads((FIXTURES / 'fr_bn_queries.json').read_text(encoding='utf-8'))
BERLIN = json.loads((FIXTURES / 'de_be_queries.json').read_text(encoding='utf-8'))
ROWS = {row['id']: row for row in FIXTURE['address_rows']}
BAN = FIXTURE['index_contract']['meta']['source']
# The last commit of main that changed engine/address_search.py before French search: the US and German answers to keep.
MAIN_ENGINE = 'fb4a90a80d587cdb39790853c785cf7669e5f4ad'


def row(id, num, street, city, zip, lat, lon, norm=None):
    return {'id': id, 'num': num, 'street': street, 'norm': norm or normalize_fr(street), 'city': city, 'state': 'FR-BN',
            'zip': zip, 'lat': lat, 'lon': lon}


# Invented houses for what the public buildings in the fixture cannot show. 'Rue de l'Exemple' is no street of the region.
SYNTHETIC = [
    row('exemple-tourlaville-8', '8', "Rue de l'Exemple", 'Cherbourg-en-Cotentin (Tourlaville)', '50110', 49.6401, -1.5801),
    row('exemple-equeurdreville-8', '8', "Rue de l'Exemple", 'Cherbourg-en-Cotentin (Équeurdreville-Hainneville)', '50120',
        49.6501, -1.6601),
    # A lieu-dit that is also a street: the street row comes first, the house found through its lieu-dit after it.
    row('moncel-street-5', '5', 'Le Moncel', 'Exempleville', '61190', 48.5701, 0.6701),
    row('moncel-lieu-dit-5', '5', 'Route des Exemples', 'Exempleville', '61190', 48.5661, 0.6679, norm='moncel'),
    row('mainfrie-1', '1', 'La Mainfrie', 'Exempleville', '61190', 48.5702, 0.6702),
    row('mairie-exemple-9', '9', 'Rue de la Mairie - Exemple', 'Exempleville', '61190', 48.5703, 0.6703),
    row('exemple-12b', '12b', "Rue de l'Exemple", 'Exempleville', '61190', 48.5704, 0.6704),
    row('exemple-12', '12', "Rue de l'Exemple", 'Exempleville', '61190', 48.5705, 0.6705),
]
SYNTHETIC_IDS = {row['id']: row for row in SYNTHETIC}

# US state indexes written as the published ones (no norm key). Some rows sit where French and US words meet: a commune
# whose last word reads as a state code once accents are dropped, and an unaccented French address in a US town.
US = {
    'MI': [('18001', 'W Nine Mile Road', 'Novi', 'MI', '48375', 42.45, -83.47),
           ('18002', 'W Nine Mile Road', 'Novi', 'MI', '48375', 42.46, -83.47),
           ('18001', 'Nine Mile Rd', 'Farmington', 'MI', '48335', 42.47, -83.40),
           ('77', 'Linden Street', 'Novi', 'MI', '48375', 42.40, -83.40)],
    'CA': [('18001', 'Nine Mile Road', 'Example', 'CA', '90001', 34.0, -118.0),
           ('21', 'W 9 ST', 'Example', 'CA', '90001', 34.01, -118.01),
           ('100', 'Saint Mary Boulevard', 'San Diego', 'CA', '92101', 32.7, -117.1),
           ('12', "O'Farrell Street", 'San Francisco', 'CA', '94102', 37.78, -122.40),
           ('12', 'Oak Court', 'Example', 'CA', '90001', 34.02, -118.02),
           ('100', 'Main Street', 'Inglewood', 'CA', '90301', 33.96, -118.35),
           ('100', 'Main Street', 'Newport Beach', 'CA', '92660', 33.62, -117.93),
           ('1200', 'R Street', 'Sacramento', 'CA', '95811', 38.57, -121.49),
           ('23001', 'Maple Avenue', 'Kansas City', 'CA', '90002', 34.03, -118.03)],
    'CT': [('12', 'Oak Street', 'Hartford', 'CT', '06103', 41.76, -72.67)],
    'DC': [('500', '4th Street NE', 'Washington', 'DC', '20002', 38.896, -77.000),
           ('1600', 'Pennsylvania Avenue NW', 'Washington', 'DC', '20500', 38.8977, -77.0365)],
    'ME': [('21', 'Paris Street', 'Portland', 'ME', '04101', 43.66, -70.25),
           ('5', 'Grand Rue', 'Belleme', 'ME', '04000', 44.0, -70.0),
           ('1', 'Place de la Republique', 'Belleme', 'ME', '04000', 44.01, -70.01)],
    'RI': [('2', 'Laleu Street', 'Providence', 'RI', '02903', 41.82, -71.41)],
    'IL': [('13', 'Church Road', 'Bonn', 'IL', '60000', 41.0, -88.0)],
    'NE': [('4', 'Presbytery Road', 'Omaha', 'NE', '68102', 41.26, -95.93)],
    'PR': [('7', 'Calle José Martí', 'San Juan', 'PR', '00907', 18.45, -66.07)],
}
US_QUERIES = [
    '18001 9 mile rd Novi MI', '18001 Nine Mile Road Novi Michigan', '18001 nine mile Novi 48375',
    '18001 W Nine Mile Road, Novi, MI 48375', '18003 nine mile Novi MI', '18001 nine mile Wrongtown MI',
    '18001 nine mile MI 99999', '18001 nine mile CA', '18001 nine mile', '21 ninth st Example CA', '21 9th St',
    '100 St Mary Blvd San Diego', '100 saint mary boulevard CA', "12 O'Farrell St San Francisco CA", '12 ofarrell st',
    '21 Paris St Portland ME', '21 paris street maine', '5 grand rue belleme me', '5 Grande Rue Bellême',
    '13 church rd bonn il', '7 Calle José Martí San Juan PR', '7 calle jose marti PR', '7 calle jos mart',
    '23001 Maple Ave', '18001 nine mile rd novi mi 48375', '12 Oak Ct', '12 Oak St CT', '12 Oak Connecticut',
    '500 4th St NE', '500 4th St NE 20002', '500 4th St NE Washington DC', '1600 Pennsylvania Ave NW Washington',
    '1600 Pennsylvania Ave NW Washington DC', '100 Main St IN', '100 Main St NE', '100 Main St Indiana',
    '100 Main St IN 90301', '23001 Maple Ave Kansas', '1200 R St Sacramento', '1200, R Street Sacramento CA',
    '77 Linden', '77 Linden St Novi', '100 Main', '12 Oak St', '1 Main', '1 place de la Republique Belleme',
    '2 laleu st providence ri', '4 presbytery rd omaha ne', '48375', 'Novi MI', '1-2 Oak Rd', ' 7 calle', '12, Main St',
    '12,Main St', '10, Rte 66', '5, All Saints Way', '12, Avenue of the Stars', '62704-1234 Springfield',
]


def write_french(path, rows, meta=None):
    """The FR-BN index contract of the fixture: the US columns and indexes, and meta norm 'fr-1' with its source."""
    db = sqlite3.connect(path)
    try:
        db.execute('CREATE TABLE addr(num TEXT,street TEXT,norm TEXT,city TEXT,state TEXT,zip TEXT,lat REAL,lon REAL)')
        db.execute('CREATE INDEX addr_norm ON addr(norm,num)')
        db.execute('CREATE INDEX addr_num_norm ON addr(num,norm)')
        db.execute('CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT)')
        db.executemany('INSERT INTO addr VALUES(?,?,?,?,?,?,?,?)',
                       [(r['num'], r['street'], r['norm'], r['city'], r['state'], r['zip'], r['lat'], r['lon']) for r in rows])
        db.executemany('INSERT INTO meta VALUES(?,?)', list((meta or FIXTURE['index_contract']['meta']).items()))
        db.commit()
    finally:
        db.close()      # Windows will not remove an open file


def write_us(directory, state, rows, normalizer):
    db = sqlite3.connect(directory / f'{state}.sqlite')
    try:
        db.execute('CREATE TABLE addr(num TEXT,street TEXT,norm TEXT,city TEXT,state TEXT,zip TEXT,lat REAL,lon REAL)')
        db.execute('CREATE INDEX addr_num_norm ON addr(num,norm)')
        db.executemany('INSERT INTO addr VALUES(?,?,?,?,?,?,?,?)',
                       [(num, street, normalizer(street), city, st, z, lat, lon) for num, street, city, st, z, lat, lon in rows])
        db.commit()
    finally:
        db.close()


def write_berlin(path):
    from app.tests.test_address_search import GermanAddressSearchTests
    GermanAddressSearchTests.write_berlin(path)


def where(found):
    return [(hit['lat'], hit['lon']) for hit in found]


class FrenchAddressSearchTests(unittest.TestCase):
    """The fixture's public buildings and a few invented houses, in one FR-BN index built from their rows."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.geo = Path(cls.temp.name)
        (cls.geo / 'addresses').mkdir()
        write_french(cls.geo / 'addresses' / FIXTURE['index_filename'], FIXTURE['address_rows'] + SYNTHETIC)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def find(self, query, **options):
        return find_addresses(query, self.geo, **options)

    def test_fixture_queries_find_exactly_the_expected_houses(self):
        """Every query of the shared fixture, in the order it gives: short forms, accents or none, bis, the comma after
        the number, the postcode before or after the commune, delegated communes, lieu-dits, and the ten communes
        whose last word reads as a US state code. A wrong number or place finds nothing."""
        for case in FIXTURE['address_queries'] + FIXTURE['no_house_queries']:
            with self.subTest(query=case['query']):
                found = self.find(case['query'])
                expected = [ROWS[key] for key in case['expected_fixture_ids']]
                self.assertEqual(where(found), where(expected))
                for hit in found:
                    self.assertEqual((hit['kind'], hit['source'], hit['onMap']), ('Street address', BAN, True))
                if found:
                    self.assertEqual((found[0]['name'], found[0]['detail']), (case['expected_name'], case['expected_detail']))

    def test_fixture_place_queries_are_not_addresses(self):
        """'14000 Caen' is a postcode and its commune, as on an envelope; 'BP 25' is a post-office box."""
        for case in FIXTURE['place_queries']:
            with self.subTest(query=case['query']):
                self.assertTrue(case['must_not_be_address'])
                self.assertEqual(self.find(case['query']), [])
        for query in ('14000 Caen', '50100 Cherbourg', '50100 Cherbourg-Octeville', '14000 CAEN CEDEX 4'):
            with self.subTest(query=query):
                self.assertTrue(is_address_query(query))                     # number first: places() asks the index
                self.assertTrue(is_french_postcode_query(query, self.geo))
        for query in ('14000 Bayeux', '14000', '18003 nine mile', '3 rue Arthur Le Duc 14000 Caen'):
            with self.subTest(query=query):
                self.assertFalse(is_french_postcode_query(query, self.geo))

    def test_same_house_in_two_delegated_communes(self):
        """One commune may hold the same street twice, once in each delegated commune: both answer for the commune,
        one for the delegated commune or its postcode."""
        both = ['exemple-tourlaville-8', 'exemple-equeurdreville-8']
        cases = {
            "8 rue de l'Exemple Cherbourg-en-Cotentin": both, "8 rue de l'Exemple Cherbourg": both,
            "8 rue de l'Exemple Tourlaville": both[:1], "8 rue de l'Exemple Equeurdreville": both[1:],
            "8 rue de l'Exemple 50120 Cherbourg-en-Cotentin": both[1:], "8, rue de l'Exemple, 50110 Cherbourg": both[:1],
            "8 rue de l'Exemple Tourlaville Cherbourg-en-Cotentin": both[:1],
            "8 rue de l'Exemple Cherbourg-en-Cotentin Équeurdreville-Hainneville": both[1:],
            "8 rue de l'Exemple Octeville": [], "8 rue de l'Exemple 50100 Cherbourg-en-Cotentin": [],
        }
        for query, ids in cases.items():
            with self.subTest(query=query):
                found = self.find(query)
                self.assertCountEqual(where(found), where([SYNTHETIC_IDS[i] for i in ids]))
        details = sorted(hit['detail'] for hit in self.find("8 rue de l'Exemple Cherbourg"))
        self.assertEqual(details, ['Tourlaville, 50110 Cherbourg-en-Cotentin',
                                   'Équeurdreville-Hainneville, 50120 Cherbourg-en-Cotentin'])
        near = self.find("8 rue de l'Exemple Cherbourg", near=(49.65, -1.66))
        self.assertEqual(near[0]['detail'], 'Équeurdreville-Hainneville, 50120 Cherbourg-en-Cotentin')

    def test_lieu_dit_rows_come_after_the_street(self):
        found = self.find('5 Le Moncel Exempleville')
        self.assertEqual([hit['name'] for hit in found], ['5 Le Moncel', '5 Route des Exemples'])

    def test_the_street_comes_first_in_a_crowded_index(self):
        """25 houses found through the lieu-dit 'Moncel', written before the street 'Le Moncel' of the same key: at
        the normal limit of 8, the street still comes first, ahead of the lieu-dit rows."""
        aliases = [row(f'moncel-alias-{i}', '5', f'Route des Exemples {i}', 'Exempleville', '61190', 48.56 + i / 1000,
                       0.66, norm='moncel') for i in range(25)]
        street = row('moncel-street', '5', 'Le Moncel', 'Exempleville', '61190', 48.5701, 0.6701)
        with tempfile.TemporaryDirectory() as tmp:
            geo = Path(tmp)
            (geo / 'addresses').mkdir()
            write_french(geo / 'addresses' / FIXTURE['index_filename'], aliases + [street])
            for query in ('5 Le Moncel', '5 Le Moncel Exempleville', '5 Le Moncel 61190'):
                with self.subTest(query=query):
                    found = find_addresses(query, geo)
                    self.assertEqual(len(found), 8)
                    self.assertEqual(found[0]['name'], '5 Le Moncel')
                    self.assertEqual(where(found[:1]), where([street]))

    def test_number_suffixes(self):
        self.assertEqual(self.find("12 b rue de l'Exemple Exempleville")[0]['name'], "12B Rue de l'Exemple")
        self.assertEqual(self.find("12B, rue de l'Exemple Exempleville")[0]['name'], "12B Rue de l'Exemple")
        self.assertEqual(where(self.find("12 rue de l'Exemple Exempleville")), where([SYNTHETIC_IDS['exemple-12']]))
        self.assertEqual(self.find("12 c rue de l'Exemple Exempleville"), [])     # never 12 or 12B instead

    def test_a_street_word_allows_the_start_of_a_name_and_nothing_else_does(self):
        """'9 rue de la Mairie' finds 'Rue de la Mairie - Exemple'. A query that does not start with a French street word
        must name a stored street or lieu-dit in full: '1 Main' is a US query that no US index answered, not 'La Mainfrie'."""
        self.assertEqual(self.find('9 rue de la Mairie Exempleville')[0]['name'], '9 Rue de la Mairie - Exemple')
        self.assertEqual(self.find('1 La Mainfrie')[0]['name'], '1 La Mainfrie')
        self.assertEqual(self.find('1 Mainfrie Exempleville')[0]['name'], '1 La Mainfrie')
        for query in ('1 Main', '1 Main St', '1 Mainf', '5 Monc', '12 Oak St', '1 rue', '1 Saint', '100 Main St IN'):
            with self.subTest(query=query):
                self.assertEqual(self.find(query), [])

    def test_another_script_finds_nothing(self):
        self.assertEqual(self.find('١٢ شارع'), [])     # Arabic-Indic digits are number-first; no French word is left

    def test_comma_form(self):
        """French writing puts a comma after the number. Such a query is not number-first for is_address_query."""
        for query in ('39, rue Saint-Blaise', '12b, all. des Tilleuls', '5, Avenue des Dunes', '1200, R Street',
                      '7,place de la Gare'):
            with self.subTest(query=query):
                self.assertFalse(is_address_query(query))
                self.assertTrue(is_french_address_query(query))
        for query in ('24 BIS, rue Robert Fossorier', '3 , chemin du Moulin'):    # number-first already, as on main
            with self.subTest(query=query):
                self.assertTrue(is_address_query(query))
                self.assertTrue(is_french_address_query(query))
        for query in ('12, Main St', '12', 'rue Saint-Blaise, 39', '39 rue Saint-Blaise', '12, Saint Paul', 'Caen'):
            with self.subTest(query=query):
                self.assertFalse(is_french_address_query(query))

    def test_normalize_fr_is_the_builders(self):
        """Indexes store normalize_fr(street) in their norm column. tools/build_addresses_ban.py keeps its own copy so
        the data half needs nothing from engine/; both must give the stored key, or a house would be in the index and
        never found."""
        import tools.build_addresses_ban as builder
        for name in ('FR_NORM', 'FR_WORDS', 'FR_DROP', 'FOLD'):
            with self.subTest(name=name):
                self.assertEqual(getattr(address_search, name), getattr(builder, name))
        texts = [example['input'] for example in FIXTURE['normalization_examples']]
        texts += [r['street'] for r in FIXTURE['address_rows'] + SYNTHETIC] + [r['city'] for r in FIXTURE['address_rows']]
        texts += ['Æbeltoft', 'STRAßE', 'Rue de l’Abbé Œuvray', 'Rpt du Bd', '1er Régiment', 'ﬁn', '']
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(normalize_fr(text), builder.normalize_fr(text))
                self.assertEqual(fold(text), builder.fold(text))
        for example in FIXTURE['normalization_examples']:
            with self.subTest(example=example['input']):
                self.assertEqual(normalize_fr(example['input']), example['expected'])
        for r in FIXTURE['address_rows']:
            if not r['id'].endswith('-lieu-dit'):
                self.assertEqual(normalize_fr(r['street']), r['norm'], r['id'])

    def test_another_index_is_not_read_the_french_way(self):
        """Only the meta norm decides: the same rows under a US index (no norm) or another scheme are not French."""
        with tempfile.TemporaryDirectory() as temp:
            geo = Path(temp)
            (geo / 'addresses').mkdir()
            write_french(geo / 'addresses' / 'XX-1.sqlite', FIXTURE['address_rows'], meta={'norm': 'xx-1'})
            self.assertEqual(find_addresses('39 rue Saint-Blaise 61000 Alençon', geo), [])
            self.assertFalse(is_french_postcode_query('14000 Caen', geo))
            write_french(geo / 'addresses' / 'FR-XX.sqlite', FIXTURE['address_rows'][:1],
                         meta={'norm': 'fr-1', 'source': 'Another source'})
            hit, = find_addresses('39 rue Saint-Blaise 61000 Alençon', geo)
            self.assertEqual(hit['source'], 'Another source')     # each index credits its own source

    def test_app_route(self):
        """places(): a French house is found and put on the map; '14000 Caen', and a comma-form address that no index
        has, go on to the place search as before French indexes; an unknown number-first address stays an empty
        address answer, as a US one does."""
        import server
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            geo = root / 'derived' / 'geo'
            (geo / 'addresses').mkdir(parents=True)
            write_french(geo / 'addresses' / 'FR-BN.sqlite', FIXTURE['address_rows'])
            places = sqlite3.connect(geo / 'places.sqlite')
            try:
                places.executescript(
                    "CREATE TABLE place(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, detail TEXT, lat REAL, lon REAL, rank INTEGER, source TEXT);"
                    "CREATE VIRTUAL TABLE place_fts USING fts5(name, detail, content='place', content_rowid='id', tokenize='unicode61');"
                    "INSERT INTO place(name,kind,detail,lat,lon,rank,source) VALUES ('Caen','Commune','14000 Calvados',49.18,-0.37,1,'test');"
                    "INSERT INTO place(name,kind,detail,lat,lon,rank,source) VALUES ('Rue Inconnue','Street','Caen',49.19,-0.36,3,'test');"
                    "INSERT INTO place_fts(place_fts) VALUES('rebuild');")
                places.commit()
            finally:
                places.close()
            with patch.object(server, 'HERE', root), patch.object(server, 'PLACEDB', geo / 'places.sqlite'), \
                    patch.object(server, 'WATERDB', root / 'no-water.sqlite'), patch.object(server, 'home_area', return_value=None):
                hit, = server.places('3 rue Arthur Le Duc 14000 Caen')
                self.assertEqual((hit['name'], hit['detail'], hit['onMap']), ('3 Rue Arthur le Duc', '14000 Caen', True))
                hit, = server.places('39, rue Saint-Blaise, 61000 Alençon')
                self.assertEqual(hit['name'], '39 Rue Saint-Blaise')
                self.assertEqual(server.places('14000 Caen')[0]['name'], 'Caen')
                self.assertEqual(server.places('Caen')[0]['name'], 'Caen')
                self.assertEqual(server.places('12, rue Inconnue Caen')[0]['name'], 'Rue Inconnue')
                self.assertEqual(server.places('12 rue Inconnue Caen'), [])
                self.assertEqual(server.places('99999 rue Arthur Le Duc 14000 Caen'), [])
                self.assertEqual(server.places('18003 nine mile'), [])


class UnchangedTests(unittest.TestCase):
    """Every US and German answer of main, with and without a French index installed."""

    @classmethod
    def setUpClass(cls):
        try:
            source = subprocess.run(['git', '-C', str(ROOT), 'show', f'{MAIN_ENGINE}:engine/address_search.py'],
                                    capture_output=True, text=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest('the engine of main is not in this checkout (git history needed)')
        cls.main = types.ModuleType('address_search_main')
        exec(compile(source, 'address_search@' + MAIN_ENGINE[:7], 'exec'), cls.main.__dict__)
        cls.temp = tempfile.TemporaryDirectory()
        base = Path(cls.temp.name)
        cls.geos = {}
        for name in ('us', 'us+de', 'us+fr', 'us+de+fr', 'legacy+fr', 'de+fr'):
            geo = base / name
            (geo / 'addresses').mkdir(parents=True)
            if name.startswith('us'):
                for state, rows in US.items():
                    write_us(geo / 'addresses', state, rows, cls.main.normalize)
            if 'de' in name:
                write_berlin(geo / 'addresses' / 'DE-BE.sqlite')
            if 'fr' in name:
                write_french(geo / 'addresses' / 'FR-BN.sqlite', FIXTURE['address_rows'] + SYNTHETIC)
            if name.startswith('legacy'):
                write_us(geo, 'addresses', [('23001', 'Maple Avenue', 'Kansas City', 'MO', '64105', 39.0997, -94.5786)],
                         cls.main.normalize)
            cls.geos[name] = geo
        cls.queries = US_QUERIES + [case['query'] for key in ('address_queries', 'no_house_queries', 'place_queries')
                                    for case in BERLIN[key]] + ['77 Unter den Linden', '12a Müllerstraße', '10117 Berlin']
        cls.queries += [case['query'] for case in FIXTURE['address_queries'] + FIXTURE['no_house_queries']]

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_same_answers(self):
        """Wherever main answered, the answer stays the same with a French index beside it. Where main found nothing,
        only the French index may answer, and only with French houses."""
        pairs = (('us', 'us'), ('us+de', 'us+de'), ('us', 'us+fr'), ('us+de', 'us+de+fr'), ('legacy+fr', 'legacy+fr'),
                 ('de+fr', 'de+fr'))
        for query in self.queries:
            for options in ({}, {'near': (42.0, -83.0)}, {'limit': 1}):
                for before, after in pairs:
                    with self.subTest(query=query, options=options, before=before, after=after):
                        old = self.main.find_addresses(query, self.geos[before], **options)
                        new = find_addresses(query, self.geos[after], **options)
                        if old or 'fr' not in after:
                            self.assertEqual(new, old)
                        else:
                            self.assertTrue(all(hit['source'] == BAN for hit in new), new)

    def test_some_answers_are_not_empty(self):
        """Guards the comparison above against two engines that both find nothing, and shows the order: a US house,
        then a German one, then a French one."""
        geo = self.geos['us+de+fr']
        self.assertEqual(find_addresses('18001 9 mile rd Novi MI', geo)[0]['name'], '18001 W Nine Mile Road')
        self.assertEqual(find_addresses('21 paris street maine', geo)[0]['detail'], 'Portland, ME, 04101')
        self.assertEqual(find_addresses('1600 Pennsylvania Ave NW Washington', geo)[0]['detail'], 'Washington, DC, 20500')
        self.assertEqual(find_addresses('77 Unter den Linden', geo)[0]['name'], 'Unter den Linden 77')
        self.assertEqual(find_addresses('Unter den Linden 77', geo)[0]['name'], 'Unter den Linden 77')
        self.assertEqual(find_addresses('100 Main St IN', geo), [])         # Indiana is not installed, nor a French house
        # The same unaccented address exists in Belleme, Maine and in Bellême: the US index answers, as on main.
        hit, = find_addresses('1 place de la Republique Belleme', geo)
        self.assertEqual(hit['detail'], 'Belleme, ME, 04000')
        hit, = find_addresses('1 place de la République Bellême', geo)     # 'me' reads as Maine; Maine has no such house
        self.assertEqual((hit['detail'], hit['source']), ('61130 Bellême', BAN))
        self.assertEqual(find_addresses('23001 Maple Ave Kansas City MO', self.geos['legacy+fr'])[0]['lat'], 39.0997)

    def test_query_detection_is_unchanged(self):
        texts = ['48375', 'Novi MI', '18001 nine mile', '12, Main St', '12,Main St', '1-2 Oak Rd', ' 7 calle', '12bis rue X',
                 'BP 25 Caen', '12, Avenue of the Stars', '12, rue Saint-Pierre', '14000 Caen', 'Unter den Linden 77',
                 '10117 Berlin', 'Route 66', '24 BIS, rue Robert Fossorier, 14800 DEAUVILLE', '١٢ شارع']
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(is_address_query(text), self.main.is_address_query(text))
                self.assertEqual(address_search.is_german_address_query(text), self.main.is_german_address_query(text))
                for geo in self.geos.values():
                    self.assertEqual(address_search.is_german_postcode_query(text, geo),
                                     self.main.is_german_postcode_query(text, geo))
                self.assertEqual(address_search.normalize(text), self.main.normalize(text))
                self.assertEqual(address_search.normalize_de(text), self.main.normalize_de(text))


if __name__ == '__main__':
    unittest.main()
