#!/usr/bin/env python3
"""Add documents to an installed library without rebuilding it.

  python3 tools/add_documents.py --data ~/LastbookData content/library-fr.json

The list names files already copied under library-data/ (path, title, publisher, source_url, ...). Each one is
checked (it must exist and be a PDF, HTML, text or MP4/WebM video file), its text is read the way engine/library.py reads it, its
record goes into catalog.json and its pages into search.sqlite. A document already there (same path) is replaced.
Nothing else in the library changes, and catalog.json is copied to catalog.before-add.json first.
A video record names its subtitle files in "captions" (WebVTT, under library-data/) and may name a picture in
"thumbnail"; its "duration" is in seconds. Doc ids are the same as a full rebuild gives: the first 16 hex digits of the SHA-256 of the path.

A record may also carry "links": where the document belongs in the guides ("first": true puts it ahead of the others), for example
  {"lang": "fr", "topic": "hurt", "choice": "bleeding", "find": "saignement compression", "label": "...", "note": "..."}
("step": n for a route step, "in": "learn" or "prepare" for those lists). "find" picks the page: the page of this
document that best matches those words. The links go to library-data/topic-links.json, which the server reads.
"""
import re
import argparse, hashlib, json, os, shutil, sqlite3, sys
from pathlib import Path

KINDS = {'.pdf': 'pdf', '.html': 'html', '.htm': 'html', '.txt': 'txt', '.mp4': 'video', '.webm': 'video'}


def sha256_file(f):
    h = hashlib.sha256()
    with open(f, 'rb') as fh:
        for block in iter(lambda: fh.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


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
    added, skipped, links = [], [], []
    for w in wanted:
        f = lib / w['path']
        kind = KINDS.get(f.suffix.lower())
        if not f.is_file() or not kind:
            skipped.append((w['path'], 'missing' if not f.is_file() else 'unsupported kind'))
            continue
        if kind == 'pdf' and not f.read_bytes()[:4] == b'%PDF':
            skipped.append((w['path'], 'not a PDF'))
            continue
        missing = [c for c in w.get('captions', []) if not (lib / c).is_file()]
        if missing:
            skipped.append((w['path'], 'caption file missing: ' + ', '.join(missing)))
            continue
        r = {k: v for k, v in w.items() if k not in ('links', 'thumbnail')}
        r.update(kind=kind, id=hashlib.sha256(w['path'].encode()).hexdigest()[:16], sha256=sha256_file(f), bytes=f.stat().st_size)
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
        if kind == 'video' and w.get('thumbnail') and (lib / w['thumbnail']).is_file():
            # the server finds a video's picture through a metadata record, as a full build makes it
            m = {'id': 'metadata-' + r['id'], 'kind': 'metadata', 'path': w['thumbnail'], 'video_path': r['path'],
                 'thumbnail_path': w['thumbnail'], 'title': r['title'], 'category': r['category'], 'collection': r['collection'],
                 'publisher': r['publisher'], 'bytes': (lib / w['thumbnail']).stat().st_size}
            if m['path'] in by_path:
                catalog[by_path[m['path']]] = m
            else:
                by_path[m['path']] = len(catalog); catalog.append(m)
        added.append((r['id'], r['path'], r.get('pages')))
        for ln in w.get('links', []):
            links.append((r['id'], ln))
    con.commit()
    tied = write_links(lib, con, links, {r['id'] for r in catalog if r.get('collection') == 'Traductions IA'})
    con.close()
    library.atomic_write(lib / 'catalog.json', json.dumps(catalog, indent=2))
    for x in added:
        print('added  ', *x)
    for x in skipped:
        print('skipped', *x)
    for x in tied:
        print('linked ', *x)


def best_page(con, doc, words):
    terms = [t for t in re.findall(r'\w+', words or '') if len(t) > 2]
    if terms:
        q = ' OR '.join('"%s"' % t for t in terms)
        rows = [int(p) for p, in con.execute('SELECT page FROM pages WHERE pages MATCH ? AND doc_id = ? ORDER BY bm25(pages) '
                                              'LIMIT 8', (q, doc))]
        # In a long manual the contents pages name everything: take the best page past them when there is one.
        n = con.execute('SELECT max(page) FROM pages WHERE doc_id = ?', (doc,)).fetchone()[0] or 0
        past = [p for p in rows if n < 20 or p > n // 20]
        if past or rows:
            return (past or rows)[0]
    return 1


def write_links(lib, con, links, machine=()):
    """Tie each link to its best page and merge it into topic-links.json, replacing earlier links to the same document.
    Documents written in the language come before machine translations, whatever order they were added in."""
    f = lib / 'topic-links.json'
    try:
        out = json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        out = {}
    docs = {d for d, _ in links}

    def drop(items):
        return [i for i in items if i.get('doc') not in docs]
    for lang in out.values():
        for extra in lang.values():
            for k in ('choices', 'route'):
                extra[k] = {c: drop(v) for c, v in (extra.get(k) or {}).items()}
            for k in ('learn', 'prepare'):
                extra[k] = drop(extra.get(k) or [])
    tied = []
    for doc, ln in links:
        page = int(ln['page']) if ln.get('page') else best_page(con, doc, ln.get('find'))
        item = {'doc': doc, 'page': page}
        if ln.get('first'):
            item['first'] = True
        for k in ('label', 'note'):
            if ln.get(k):
                item[k] = ln[k]
        extra = out.setdefault(ln.get('lang', 'fr'), {}).setdefault(ln['topic'], {})
        if ln.get('choice'):
            extra.setdefault('choices', {}).setdefault(ln['choice'], []).append(item)
        elif 'step' in ln:
            extra.setdefault('route', {}).setdefault(str(ln['step']), []).append(item)
        else:
            extra.setdefault(ln.get('in', 'learn'), []).append(item)
        tied.append((doc, page, ln['topic'], ln.get('choice') or ln.get('step') or ln.get('in', 'learn')))
    last = lambda i: (i.get('doc') in machine, not i.get('first'))   # "first": a link that must lead its list; sorted() keeps the rest in order
    for lang in out.values():
        for extra in lang.values():
            for k in ('choices', 'route'):
                extra[k] = {c: sorted(v, key=last) for c, v in (extra.get(k) or {}).items()}
            for k in ('learn', 'prepare'):
                extra[k] = sorted(extra.get(k) or [], key=last)
    f.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    return tied


if __name__ == '__main__':
    main()
