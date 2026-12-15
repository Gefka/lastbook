#!/usr/bin/env python3
"""AI translations of key pages, for guide choices that have no reading in the reader's language yet.

  python3 tools/add_translations.py dump --data ~/LastbookData content/translate-fr.json OUT/
      writes OUT/<doc>-p<page>.en.txt, the text of each listed page, for a translator
  python3 tools/add_translations.py add --data ~/LastbookData content/translate-fr.json OUT/
      for each OUT/<doc>-p<page>.fr.txt (first line: a title, then the translation), writes an HTML page under
      library-data/documents/fr/traductions/ that says plainly it is a machine translation and names the original
      (title, publisher, page, address), then adds it with tools/add_documents.py, tied to the listed guide choice.
"""
import argparse, html, json, sqlite3, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def key(w):
    return f"{w['doc']}-p{w['page']}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['dump', 'add'])
    ap.add_argument('--data', required=True)
    ap.add_argument('list')
    ap.add_argument('folder')
    a = ap.parse_args()
    lib = Path(a.data).expanduser().resolve() / 'library-data'
    work = json.loads(Path(a.list).read_text(encoding='utf-8'))
    out = Path(a.folder); out.mkdir(parents=True, exist_ok=True)
    catalog = {r['id']: r for r in json.loads((lib / 'catalog.json').read_text(encoding='utf-8'))}
    if a.mode == 'dump':
        con = sqlite3.connect(lib / 'search.sqlite')
        for w in work:
            row = con.execute('SELECT body FROM pages WHERE doc_id = ? AND page = ?', (w['doc'], w['page'])).fetchone()
            if not row or w['doc'] not in catalog:
                print('missing', key(w)); continue
            (out / f'{key(w)}.en.txt').write_text(row[0], encoding='utf-8')
            print('dumped ', key(w))
        return
    records = []
    for w in work:
        f = out / f'{key(w)}.fr.txt'
        src = catalog.get(w['doc'])
        if not f.is_file() or not src:
            print('skipped', key(w), 'no translation' if src else 'original not in this library'); continue
        heading, _, body = f.read_text(encoding='utf-8').strip().partition('\n')
        title = w.get('label') or heading   # the guide's own words for this page: a page's first heading can belong to the page before
        rel = f"documents/fr/traductions/{key(w)}.html"
        (lib / rel).parent.mkdir(parents=True, exist_ok=True)
        orig = f"page {w['page']} de « {src.get('title', '')} », {src.get('publisher') or src.get('collection', '')}"
        url = src.get('source_url') or ''
        # A paragraph keeps its own line breaks: lists of doses or steps stay one per line.
        paras = ''.join('<p>' + '<br>\n'.join(html.escape(x.strip()) for x in p.strip().split('\n')) + '</p>\n'
                        for p in body.split('\n\n') if p.strip())
        (lib / rel).write_text(
            f'<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>{html.escape(title)}</title></head><body>\n'
            f'<div class="notice"><p><strong>Traduction automatique par IA.</strong> Ce texte traduit la {html.escape(orig)}'
            f'{" (" + html.escape(url) + ")" if url else ""}. Elle n’a pas été relue par un professionnel. En cas de doute, '
            f'l’original fait foi.</p></div>\n<h1>{html.escape(heading)}</h1>\n{paras}</body></html>\n', encoding='utf-8')
        records.append({'path': rel, 'title': title, 'publisher': f"Traduction IA de : {src.get('publisher') or src.get('collection', '')}",
                        'collection': 'Traductions IA', 'category': src.get('category', 'reference'), 'language': 'fr',
                        'source_url': url, 'notes': f'Traduction automatique de la {orig}.',
                        'links': [{'lang': 'fr', 'topic': w['topic'], 'choice': w['choice'], 'page': 1,
                                   'label': f"Traduction IA : {title}", 'note': f'Traduction automatique de la {orig}.'}]})
    lst = out / 'records.json'
    lst.write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding='utf-8')
    subprocess.run([sys.executable, str(HERE / 'add_documents.py'), '--data', a.data, str(lst)], check=True)


if __name__ == '__main__':
    main()
