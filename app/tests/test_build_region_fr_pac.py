#!/usr/bin/env python3
"""Offline Provence-Alpes-Côte d'Azur builder regressions: python3 -B -m unittest app.tests.test_build_region_fr_pac.

Nothing here downloads or reads the real sources. The builder is a copy of the Basse-Normandie one with other sources,
sea and samples, so this covers what differs: the source list, the bounds, the BAN rules a region of six départements
needs (a postcode of a neighbouring département, the --box), and check on a small synthetic map set. The shared code
paths (unpacking, the rebuild swap, demo) are covered by app/tests/test_build_region_fr_bn.py.
"""
import contextlib
import io
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tools.build_region_fr_pac as builder
from app.tests.test_build_region_fr_bn import LO, META, imported_modules, small_sqlite, write_ban

ROOT = Path(__file__).resolve().parents[2]
BAN_BUILDER = ROOT / 'tools' / 'build_addresses_ban.py'
EXAMPLE = "Rue de l'Exemple"

# Public buildings as the BAN lists them (numero, rep, nom_voie, code_postal, code_insee, nom_commune,
# nom_ancienne_commune, lon, lat, nom_ld), and invented rows on a street that does not exist for the rules.
ROWS = {
    '04': [
        ('8', '', 'Avenue du Docteur Romieu', '04000', '04070', 'Digne-les-Bains', '', 6.237949, 44.092092, ''),
        ('3', '', EXAMPLE, '05110', '04068', 'Curbans', '', 6.03, 44.43, ''),        # a postcode of the Hautes-Alpes
        ('4', '', EXAMPLE, '26110', '04068', 'Curbans', '', 6.03, 44.43, ''),        # a postcode of no kept department
    ],
    '05': [('28', '', 'Rue Saint-Arey', '05000', '05061', 'Gap', '', 6.076197, 44.557591, '')],
    '13': [
        ('22', '', 'Rue breteuil', '13006', '13206', 'Marseille 6e Arrondissement', '', 5.375832, 43.290107, ''),
        ('5', '', EXAMPLE, '13006', '13206', 'Marseille 6e Arrondissement', '', 3.88, 43.61, ''),   # in Montpellier
    ],
    '83': [('6', '', EXAMPLE, '13780', '83104', 'Riboux', '', 5.75, 43.30, '')],   # a postcode of the Bouches-du-Rhône
}
BOX = ','.join(map(str, builder.BOUNDS))


def build_index(directory, out, box=BOX):
    sources = [str(write_ban(directory, department, rows)) for department, rows in ROWS.items()]
    return subprocess.run([sys.executable, '-I', str(BAN_BUILDER), '--region', builder.INDEX, '--departments',
                           ','.join(builder.DEPARTMENTS), '--box=' + box, '--out', str(out), *sources],
                          capture_output=True, text=True)


class SourceTests(unittest.TestCase):
    def test_every_department_has_its_sources_and_the_ign_editions_are_pinned(self):
        sources = builder.sources()
        files = [s['file'] for s in sources]
        self.assertEqual(len(set(files)), len(files))
        for source in sources:
            with self.subTest(file=source['file']):
                self.assertTrue(source['url'].startswith('https://'))
                self.assertEqual(bool(re.fullmatch(r'[0-9a-f]{64}', source.get('sha256') or '')), source['file'].endswith('.7z'))
        for code in builder.DEPARTMENTS:
            with self.subTest(department=code):
                for pattern in (rf'adresses-{code}\.csv\.gz', rf'roe-{code}\.json', rf'BDTOPO_.*_D0{code}_.*\.7z',
                                rf'BDALTIV2_.*_D0{code}_.*\.7z'):
                    self.assertEqual(len([f for f in files if re.fullmatch(pattern, f)]), 1, pattern)
        self.assertEqual([f for f in files if f.startswith('RPG')], ['RPG_4-0__GPKG_LAMB93_R93_2025-01-01.7z'])
        # Geofabrik serves each extract from a folder of its own name; the old flat GeoPackage URL is a 404.
        self.assertIn('/europe/france/provence-alpes-cote-d-azur/provence-alpes-cote-d-azur-latest-free.gpkg.zip',
                      sources[0]['url'])
        self.assertEqual(sorted(builder.DEPARTMENT_NAMES), sorted(builder.DEPARTMENTS))

    def test_the_bounds_are_the_padded_box_of_the_proposal(self):
        row = next(line for line in (ROOT / 'docs' / 'REGIONS-FR.md').read_text(encoding='utf-8').splitlines()
                   if line.startswith('| `FR-PAC` | 93 |'))
        padded = row.split('|')[-2].strip()
        self.assertEqual(tuple(float(v) for v in padded.split(',')), builder.BOUNDS)

    def test_the_sea_vias_end_on_the_box(self):
        west, south, east, north = map(float, builder.SEA_BOX.split(','))
        first = tuple(map(float, builder.SEA_START_VIA.split(';')[0].split(',')))
        last = tuple(map(float, builder.SEA_END_VIA.split(';')[-1].split(',')))
        self.assertEqual(first[0], west)
        self.assertEqual(last[0], east)

    def test_the_builder_imports_nothing_from_the_app(self):
        app = {m for m in imported_modules(ROOT / 'tools' / 'build_region_fr_pac.py') if m.split('.')[0] in ('engine', 'server', 'app')}
        self.assertEqual(app, set())


class BanRuleTests(unittest.TestCase):
    def test_a_postcode_of_a_neighbouring_kept_department_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'FR-PAC.sqlite'
            result = build_index(Path(tmp), out)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("rejected: {'outside the region': 1, 'position': 1}", result.stdout)
            import sqlite3
            db = sqlite3.connect(out)
            kept = sorted(db.execute('SELECT city, zip FROM addr WHERE street = ?', (EXAMPLE,)).fetchall())
            db.close()
            self.assertEqual(kept, [('Curbans', '05110'), ('Riboux', '13780')])

    def test_the_box_rejects_what_lies_outside(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = build_index(Path(tmp), Path(tmp) / 'FR-PAC.sqlite', box='5.5,43.0,7.0,45.0')   # leaves out Marseille
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("'position': 2", result.stdout)
            bad = build_index(Path(tmp), Path(tmp) / 'bad.sqlite', box='7.0,43.0,5.0,45.0')
            self.assertNotEqual(bad.returncode, 0)


class CheckTests(unittest.TestCase):
    """check on a small synthetic map set: it passes as built and fails on a moved house."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.data, self.geo = base / 'data', base / 'data' / 'derived' / 'geo'
        for name, value in (('BASE', base), ('DATA', self.data), ('GEO', self.geo), ('BUILD_JSON', base / 'build.json'),
                            ('ADDRESSES', [('8', 'Avenue du Docteur Romieu', '04000', 'Digne-les-Bains', 44.0921, 6.2379),
                                           ('22', 'Rue Breteuil', '13006', 'Marseille 6e Arrondissement', 43.2901, 5.3758)]),
                            ('COUNTS', [('national.sqlite', 'SELECT count(*) FROM feat', 1),
                                        ('addresses/FR-PAC.sqlite', 'SELECT count(*) FROM addr', 5)]),
                            ('POSTCODES', [('05000', 'Gap')]), ('ENVELOPES', [('05000 Gap', 'Gap')]),
                            ('PLACES', [('Gap', 44.56, 6.08)])):
            patcher = mock.patch.object(builder, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        west, south, east, north = builder.BOUNDS
        small_sqlite(self.geo / 'national.sqlite',
                     'CREATE TABLE feat(id INTEGER PRIMARY KEY, layer TEXT, cls TEXT, name TEXT, minz INTEGER, geom BLOB);'
                     'CREATE TABLE poi(id INTEGER PRIMARY KEY, cls TEXT, name TEXT, lon REAL, lat REAL);' + META,
                     [('INSERT INTO feat(layer,cls) VALUES (?,?)', [('road', 'primary'), ('ocean', 'ocean')]),
                      ('INSERT INTO poi(cls,name,lon,lat) VALUES (?,?,?,?)', [('hospital', 'CHU', 6.08, 44.56)]),
                      ('INSERT INTO meta VALUES (?,?)', [('region', builder.TITLE), ('bounds', f'{west},{south},{east},{north}')])])
        for name in ('buildings.sqlite', 'water.sqlite', 'terrain.sqlite', 'crops.sqlite'):
            small_sqlite(self.geo / name, META, [('INSERT INTO meta VALUES (?,?)', [('source', LO)])])
        small_sqlite(self.geo / 'places.sqlite',
                     'CREATE TABLE place(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, detail TEXT, lat REAL, lon REAL, rank INTEGER);'
                     "CREATE VIRTUAL TABLE place_fts USING fts5(name, detail, content='place', content_rowid='id');" + META,
                     [('INSERT INTO place(name,kind,detail,lat,lon,rank) VALUES (?,?,?,?,?,?)',
                       [('Gap', 'commune', 'Hautes-Alpes · 05000', 44.56, 6.08, 1), ('05000', 'postcode', 'Gap · Hautes-Alpes', 44.56, 6.08, 2)]),
                      ("INSERT INTO place_fts(place_fts) VALUES ('rebuild')", [()]), ('INSERT INTO meta VALUES (?,?)', [('source', LO)])])
        result = build_index(base, self.geo / 'addresses' / 'FR-PAC.sqlite')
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

    def test_a_map_set_as_built_passes(self):
        status, failed, lines = self.run_check()
        self.assertEqual((status, failed), (0, []), '\n'.join(lines))
        self.assertTrue(any(line.startswith('ok   "05000 Gap" -> Gap') for line in lines), lines)

    def test_a_moved_house_fails(self):
        import sqlite3
        db = sqlite3.connect(self.geo / 'addresses' / 'FR-PAC.sqlite')
        db.execute("UPDATE addr SET lat = lat + 0.01 WHERE street = 'Rue Saint-Arey' OR street = 'Rue breteuil'")
        db.commit()
        db.close()
        self.record_outputs()
        failed = self.run_check()[1]
        self.assertEqual(len(failed), 1, failed)
        self.assertTrue(failed[0].startswith('the index has 22 Rue Breteuil, 13006 Marseille 6e Arrondissement once'))


if __name__ == '__main__':
    unittest.main()
