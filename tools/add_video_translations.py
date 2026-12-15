#!/usr/bin/env python3
"""French titles and machine-translated transcripts for the library's videos, and H.264 copies of AV1 videos.

  python3 tools/add_video_translations.py dump --data ~/LastbookData OUT/
      writes OUT/<video id>.en.txt for each video with a transcript: "# title", "# publisher", then one
      "[seconds] text" line per transcript cue, for a translator
  python3 tools/add_video_translations.py add --data ~/LastbookData OUT/
      reads each OUT/<video id>.fr.txt (first line: the French title, then "[seconds] text" lines in French) and
      writes library-data/videos-fr.json, which the server reads: the French title replaces the original in lists
      and the player, and the transcript panel shows the translation, labelled as a machine translation
  python3 tools/add_video_translations.py av1 --data ~/LastbookData --ffmpeg /path/to/ffmpeg BACKUP/
      re-encodes every AV1 video in H.264 (playable on any Mac or PC) in place, moving each original to BACKUP/
"""
import argparse, json, os, re, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LINE = re.compile(r'^\[(\d+(?:\.\d+)?)\]\s*(.*)$')


def videos(lib):
    return [r for r in json.loads((lib / 'catalog.json').read_text(encoding='utf-8')) if r.get('kind') == 'video']


def dump(lib, out):
    sys.path.insert(0, str(HERE.parent))
    import server  # reads LASTBOOK_DATA, set in main()
    n = 0
    for r in videos(lib):
        tx = server.transcript(r['id'], translated=False) or {}
        cues = [c for c in tx.get('cues') or [] if c.get('t') is not None and c.get('text')]
        if not cues:
            print('no timed transcript', r['id'], r['title']); continue
        lines = [f"# {r.get('title_original') or r['title']}", f"# {r.get('publisher') or ''}"]
        lines += [f"[{round(c['t'], 1)}] {c['text']}" for c in cues]
        (out / f"{r['id']}.en.txt").write_text('\n'.join(lines) + '\n', encoding='utf-8')
        n += 1
    print(f'{n} transcripts written to {out}')


def add(lib, out):
    cat = {r['id']: r for r in videos(lib)}
    data = {}
    for f in sorted(out.glob('*.fr.txt')):
        vid = f.name[:-len('.fr.txt')]
        r = cat.get(vid)
        if not r:
            print('not in the library', vid); continue
        rows = [l.strip() for l in f.read_text(encoding='utf-8').splitlines() if l.strip()]
        title, cues = rows[0].lstrip('# ').strip(), []
        for l in rows[1:]:
            m = LINE.match(l)
            if m and m.group(2):
                cues.append({'t': float(m.group(1)), 'text': m.group(2)})
        orig = r.get('title_original') or r['title']
        data[vid] = {'title': title, 'title_original': orig, 'cues': cues,
                     'notes': f"Traduction automatique (IA) de la transcription anglaise de « {orig} » ({r.get('publisher') or 'éditeur inconnu'}). La vidéo reste en anglais."}
    tmp = lib / '.videos-fr.json.tmp'
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, lib / 'videos-fr.json')
    print(f'{len(data)} videos translated, written to {lib / "videos-fr.json"}')


def av1(lib, ffmpeg, backup):
    done = 0
    for r in videos(lib):
        src = lib / r['path']
        if not src.is_file():
            continue
        probe = subprocess.run([ffmpeg, '-hide_banner', '-i', str(src)], capture_output=True, text=True).stderr
        if not re.search(r'Video: av1\b', probe):
            continue
        tmp = src.with_name(src.stem + '.h264.tmp.mp4')
        print('re-encoding', r['path'], flush=True)
        res = subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-i', str(src), '-map', '0:v:0', '-map', '0:a?',
                              '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '24', '-pix_fmt', 'yuv420p',
                              '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart', str(tmp)])
        if res.returncode or not tmp.is_file():
            print('  failed', r['path']); tmp.unlink(missing_ok=True); continue
        dest = backup / r['path']
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), dest)
        os.replace(tmp, src)
        done += 1
    print(f'{done} AV1 videos re-encoded in H.264, originals in {backup}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['dump', 'add', 'av1'])
    ap.add_argument('--data', required=True)
    ap.add_argument('--ffmpeg', default='ffmpeg')
    ap.add_argument('folder')
    a = ap.parse_args()
    data = Path(a.data).expanduser().resolve()
    os.environ['LASTBOOK_DATA'] = str(data)
    lib = data / 'library-data'
    folder = Path(a.folder).expanduser(); folder.mkdir(parents=True, exist_ok=True)
    {'dump': lambda: dump(lib, folder), 'add': lambda: add(lib, folder), 'av1': lambda: av1(lib, a.ffmpeg, folder)}[a.mode]()


if __name__ == '__main__':
    main()
