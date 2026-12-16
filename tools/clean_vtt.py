#!/usr/bin/env python3
"""Turn YouTube rolling auto-captions into plain cues: one cue per new line of words, no repeats.

  python3 tools/clean_vtt.py library-data/videos/fr/*.vtt   (rewrites each file in place; manual captions are left as they are)
"""
import re, sys
TS = re.compile(r'^(\d\d:\d\d:\d\d\.\d\d\d) --> (\d\d:\d\d:\d\d\.\d\d\d)')
def clean(src, dst):
    lines = open(src, encoding='utf-8').read().split('\n')
    if not any('<c>' in l for l in lines):
        return False
    cues, i = [], 0
    while i < len(lines):
        m = TS.match(lines[i])
        if not m:
            i += 1; continue
        body = []; i += 1
        while i < len(lines) and lines[i] != '':
            body.append(lines[i]); i += 1
        tagged = [l for l in body if '<c>' in l or re.search(r'<\d\d:', l)]
        if tagged:
            text = re.sub(r'<[^>]+>', '', tagged[-1]).strip()
        elif not cues and body and body[-1].strip():
            text = body[-1].strip()   # a first cue like [Musique]
        else:
            continue
        if text and (not cues or cues[-1][2] != text):
            cues.append([m.group(1), m.group(2), text])
    for a, b in zip(cues, cues[1:]):
        a[1] = b[0]   # each cue lasts until the next one starts
    with open(dst, 'w', encoding='utf-8') as f:
        f.write('WEBVTT\nKind: captions\nLanguage: fr\n\n')
        for s, e, t in cues:
            f.write(f'{s} --> {e}\n{t}\n\n')
    return True
for p in sys.argv[1:]:
    print(p.split('/')[-1], 'cleaned' if clean(p, p) else 'kept as is')
