#!/usr/bin/env python3
"""Add documents to an installed library without rebuilding it.

  python3 tools/add_documents.py --data ~/LastbookData content/library-fr.json

The list names files already copied under library-data/ (path, title, publisher, source_url, ...). Each one is
checked (it must exist and be a PDF, HTML or text file), its text is read the way engine/library.py reads it, its
record goes into catalog.json and its pages into search.sqlite. A document already there (same path) is replaced.
Nothing else in the library changes, and catalog.json is copied to catalog.before-add.json first.
Doc ids are the same as a full rebuild gives: the first 16 hex digits of the SHA-256 of the path.
"""
import argparse, hashlib, json, os, shutil, sqlite3, sys
from pathlib import Path

KINDS = {'.pdf': 'pdf', '.html': 'html', '.htm': 'html', '.txt': 'txt'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', required=True, help='the data folder that holds library-data/')
    ap.add_argument('list', help='JSON list of records')
    a = ap.parse_args()
    lib = Path(a.data).expanduser().resolve() / 'library-data'
    if not (lib / 'catalog.json').is_file():
        sys.exit(f'No library at {lib}')
    os.environ['LASTBOOK_LIBRARY'] = str(lib)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from engine import library   # reads LASTBOOK_LIBRARY when imported
    (lib / 'text').mkdir(exist_ok=True)
    wanted = json.loads(Path(a.list).read_text(encoding='utf-8'))
    catalog = json.loads((lib / 'catalog.json').read_text(encoding='utf-8'))
    shutil.copy2(lib / 'catalog.json', lib / 'catalog.before-add.json')
    by_path = {r['path']: i for i, r in enumerate(catalog)}
    con = sqlite3.connect(lib / 'search.sqlite')
    added, skipped = [], []
    for w in wanted:
        f = lib / w['path']
        kind = KINDS.get(f.suffix.lower())
        if not f.is_file() or not kind:
            skipped.append((w['path'], 'missing' if not f.is_file() else 'unsupported kind'))
            continue
        data = f.read_bytes()
        if kind == 'pdf' and not data.startswith(b'%PDF'):
            skipped.append((w['path'], 'not a PDF'))
            continue
        r = dict(w)
        r.update(kind=kind, id=hashlib.sha256(w['path'].encode()).hexdigest()[:16], sha256=hashlib.sha256(data).hexdigest(),
                 bytes=len(data))
        r.setdefault('category', 'reference'); r.setdefault('collection', 'Documents en français')
        r.setdefault('publisher', 'See source'); r.setdefault('source_url', r.get('url', ''))
        r, pages, error = library.extract(r)
        if error:
            skipped.append((w['path'], error))
            continue
        con.execute('DELETE FROM pages WHERE doc_id = ?', (r['id'],))
        for n, body in enumerate(pages, 1):
            if body.strip():
                con.execute('INSERT INTO pages VALUES (?,?,?,?,?,?,?)', (r['id'], r['title'], r['collection'], r['category'], r['path'], n, body))
        if r['path'] in by_path:
            catalog[by_path[r['path']]] = r
        else:
            by_path[r['path']] = len(catalog); catalog.append(r)
        added.append((r['id'], r['path'], r.get('pages')))
    con.commit(); con.close()
    library.atomic_write(lib / 'catalog.json', json.dumps(catalog, indent=2))
    for x in added:
        print('added  ', *x)
    for x in skipped:
        print('skipped', *x)


if __name__ == '__main__':
    main()
