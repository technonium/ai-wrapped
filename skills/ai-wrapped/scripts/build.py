#!/usr/bin/env python3
"""Build the deck: stats.json + profile.json + art -> WORK/out/wrapped.html (self-contained) and WORK/out/share.txt.

    python3 build.py --work WORK --preview     # the long list (profile.lineup), numbered, for the user's pick
    python3 build.py --work WORK               # the final deck: answers.pick, after the user saw the preview
    python3 build.py --work WORK --skip-check  # tests only: no check.py, no preview/pick gate

1. Runs check.py on profile.json (stop on any error).
2. The final build refuses unless out/preview.html exists and is newer than profile.json, and answers.pick is set
   (recorded with next.py --record pick). It uses answers.pick as the lineup, in the user's order, with cover first
   and whew, summary last.
3. Turns stats.json into the deck's data, keeping only what the lineup's cards draw (NEEDS): no folder names, no paths,
   no swear words in tone 'clean', hits and typos only when their cards run. Codenames replace project names; each
   project row carries its months and its share of the year's active hours.
4. Embeds the font, the house art (assets/art) and the user's own art (profile.json "art": {key: path}, then any file
   in WORK/art/manifest.json), downscaled. SVG art is embedded as is, and only when it has no script, no on* handler
   and no outside link.
5. Writes the deck and share.txt (with photo credits for CC BY stock art), then leak-scans both. A leak deletes the
   output (and any earlier cards/ and films) and exits 1. An empty stats.json (nothing found on this machine) exits 2.
Ends with the NEXT block (scripts/next.py).
"""
import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
from check import FIXED, art_file, leak_scan, private_tokens, resolve, svg_problem  # noqa: E402
from lib import SWEAR, bleep, denied  # noqa: E402

IMAGE_MAGIC = (b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff', b'GIF8')


def is_image(p):
    """Art and the portrait end up inside a deck people share: only real image files, never a credential file.
    An .svg counts only when it is safe to embed (svg_problem: no script, no on* handler, no outside link)."""
    try:
        if denied(p) or not p.is_file():
            return False
        if p.suffix.lower() == '.svg':
            return svg_problem(p) is None
        head = open(p, 'rb').read(12)
    except OSError:
        return False
    return head.startswith(IMAGE_MAGIC) or (head[:4] == b'RIFF' and head[8:12] == b'WEBP')

CREDIT = 'Make yours · npx make-ai-wrapped'
SHARE_CREDIT = 'Make yours: tell your coding agent "Run npx make-ai-wrapped and make my AI Wrapped."\ngithub.com/technonium/ai-wrapped'
MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
DATA_URI = re.compile(r'data:[a-z/+-]+;base64,[A-Za-z0-9+/=]+')


def b64(p, mime):
    return f'data:{mime};base64,' + base64.b64encode(Path(p).read_bytes()).decode()


def shrink(src, px):
    """A user picture as a data URI, at most px on its long side. sips (macOS) or cwebp when present, else as is."""
    src = Path(src)
    if src.suffix.lower() == '.svg':  # vector: embedded as is (is_image already refused unsafe ones)
        return b64(src, 'image/svg+xml')
    tmp = Path(tempfile.mkdtemp(prefix='aiw-'))
    try:
        if shutil.which('sips'):
            out = tmp / 'a.jpg'
            r = subprocess.run(['sips', '-s', 'format', 'jpeg', '-s', 'formatOptions', '72', '-Z', str(px), str(src), '--out', str(out)],
                               capture_output=True)
            if r.returncode == 0 and out.exists():
                return b64(out, 'image/jpeg')
        if shutil.which('cwebp'):
            out = tmp / 'a.webp'
            r = subprocess.run(['cwebp', '-quiet', '-q', '78', '-resize', str(px), '0', str(src), '-o', str(out)], capture_output=True)
            if r.returncode == 0 and out.exists():
                return b64(out, 'image/webp')
        ext = src.suffix.lower().lstrip('.')
        return b64(src, {'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'webp': 'image/webp'}.get(ext, 'image/png'))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def tool_colours(tools):
    pal = json.load(open(SKILL / 'assets' / 'palettes.json', encoding='utf-8'))
    spare, used = list(pal['spare']), set()
    out = []
    for t in tools:
        c = pal['tools'].get(t['key'])
        if not c or c['main'] in used:
            c = next((s for s in spare if s['main'] not in used), spare[0])
        used.add(c['main'])
        out.append(c)
    return out


def wildcard_values(S, w):
    refs = w.get('data_ref') if isinstance(w.get('data_ref'), list) else [w.get('data_ref')]
    vals = [resolve(S, r) for r in refs]
    o = {k: w[k] for k in ('id', 'primitive', 'headline', 'kicker', 'sub', 'unit', 'art', 'labels', 'palette') if k in w}
    if len(vals) > 1:
        o['values'] = [[(w.get('labels') or refs)[i] if i < len(w.get('labels') or refs) else refs[i], v] for i, v in enumerate(vals) if isinstance(v, (int, float))]
        return o
    v = vals[0]
    if isinstance(v, dict):
        o['values'] = sorted(([str(k), x] for k, x in v.items() if isinstance(x, (int, float)) and not isinstance(x, bool)), key=lambda p: -p[1])
    elif isinstance(v, list):
        o['values'] = v
    else:
        o['value'] = v
    return o


def day_label(s):
    try:
        d = date.fromisoformat(str(s)[:10])
        return f'{d.day} {MONTHS[d.month - 1]} {d.year}'
    except ValueError:
        return ''


# What each card draws from the deck data (assets/template.html, CARDS), as stats.json paths. A field ships only when a
# card in the lineup needs it; the basics (year, name, tools, totals, coverage, copy...) always ship.
NEEDS = {
    'cover': ['extras.local_models', 'extras.chat'],  # extras mode: the cover names the apps (voice apps always ship)
    'arc': ['months', 'switch', 'partial_month'],
    'prime_time': ['hours', 'standout', 'late'],
    'streak': ['streak', 'busiest'],
    'projects': ['projects'],
    'moonlighting': ['topics'],
    'github': ['extras.github'],
    'on_repeat': ['hits'],
    'voice': ['extras.voice.daily', 'extras.voice.by_hour', 'standout'],
    'complicated': ['pushback'],
    'swear_curve': ['swears', 'switch', 'months', 'standout'],
    'clean_mouth': ['polite', 'swears.total'],
    'tokens': ['tokens'],
    'api_cost': ['cost', 'tokens'],
    'agents': ['agents'],
    'orchestrator': ['agents'],
    'time_machine': ['months', 'first_month', 'peak_month', 'first_day', 'growth'],
    'coauthors': ['extras.git'],
    'local_models': ['extras.local_models'],
    'chat_year': ['extras.chat'],
    'apps': ['extras.apps'],
    'wall': ['limits'],
    'top_models': ['models'],
    'screenshots': ['standout'],
    'typos': ['typos', 'misheard'],
    'summary': ['tokens', 'streak', 'extras.local_models', 'extras.apps'],  # top projects and hits only when their cards ran
}
VOICE_BASE = ('apps', 'words', 'wpm', 'dictations', 'days')  # the cover and the summary
TRIMMED = {'projects', 'hits', 'typos', 'misheard', 'swears', 'models', 'first_day', 'extras'}


def described_art_keys(D, art):
    """Keys used as meaningful illustrations by the selected cards in template.html."""
    cards = set(D['lineup'])
    copy = D['copy']

    def embedded(key, fallback=None):
        return key if isinstance(key, str) and key in art else fallback

    keys = {key for card, key in [('whew', 'whew'), ('tokens', 'taximeter')] if card in cards}
    if 'complicated' in cards:
        key = (copy.get('complicated') or {}).get('art')
        keys.add(key if key in ('die', 'flag', 'heartbreak') else 'flag')
    if 'api_cost' in cards and (copy.get('api_cost') or {}).get('variant', 'fare') == 'fare':
        keys.add('cash')
    if 'archetype' in cards:
        keys.add(embedded((copy.get('archetype') or {}).get('art'), embedded('archetype', 'fistbump')))
    if 'projects' in cards:
        keys.update(f'proj-{p["n"]}' for p in D['projects'])
    if 'moonlighting' in cards:
        count = sum(isinstance(v, (int, float)) and v >= 10 for v in (D.get('topics') or {}).values())
        keys.update(f'topic-{i}' for i in range(1, min(5, count) + 1))
    for w in D['wildcards']:
        if w.get('id') in cards and w.get('primitive') in ('object', 'big_number'):
            keys.add(embedded(w.get('art'), 'die' if w['primitive'] == 'object' else None))
    return keys


def deck_data(S, P, work):
    """Everything the lineup's cards draw, and nothing else (NEEDS). No folder names, no paths; codenames replace projects."""
    copy = P.get('copy') or {}
    lineup = P.get('lineup') or []
    tone = P.get('tone', 'spicy')
    need = {f for c in lineup for f in NEEDS.get(c, [])}
    tools = [t for t in S.get('tools') or []]
    cols = tool_colours(tools)
    ex = S.get('extras') or {}
    D = dict(
        year=S['year'], name=(P.get('name') or '').strip() or None, mode=S['mode'], tone=tone, credit=CREDIT,
        lineup=lineup, copy={k: ({x: y for x, y in v.items() if x not in ('drop', 'keep')} if isinstance(v, dict) else v) for k, v in copy.items()},
        archetype=P.get('archetype') or {},
        wildcards=[wildcard_values(S, w) for w in P.get('wildcards') or []],
        tools=[dict(key=t['key'], label=t['label'], prompts=t.get('prompts') or 0, sessions=t.get('sessions') or 0, tokens=t.get('tokens') or 0, c=c)
               for t, c in zip(tools, cols)],
        totals=S.get('totals'), coverage=S.get('coverage'), extras={},
    )
    for f in sorted(need):  # plain fields as they are; the ones below are trimmed first
        top, _, rest = f.partition('.')
        if top == 'extras' and rest not in ('voice', 'git') and not rest.startswith('voice.') and ex.get(rest) is not None:
            D['extras'][rest] = ex[rest]
            if rest == 'local_models':  # cards draw sizes and counts, never model or folder names
                D['extras'][rest] = {k: v for k, v in ex[rest].items() if k != 'names'}
        elif top not in TRIMMED and not rest:
            D[top] = S.get(top)
    if 'first_day' in need:
        D['first_day'] = day_label(S.get('first_day'))
    if 'projects' in need:
        names = P.get('codenames') or {}
        D['projects'] = []
        for i, p in enumerate((S.get('projects') or [])[:16]):
            cn = names.get(p.get('id')) or {}
            row = dict(n=i + 1, prompts=p['prompts'], title=cn.get('title') or 'Side Quest', hint=cn.get('hint') or '', named=bool(cn.get('title')))
            if p.get('first_month'):  # "Feb–Dec · 34% of your hours"
                fm, lm = (MONTHS[int(p[k][5:]) - 1][:3] for k in ('first_month', 'last_month'))
                row.update(span=fm if fm == lm else f'{fm}–{lm}', months=p.get('months_active'), hours=p.get('hours'))
                sh = p.get('share_hours_pct')
                row.update(share=sh, share_of='hours') if sh is not None else row.update(share=p.get('share_prompts_pct'), share_of='prompts')
            D['projects'].append(row)
    if 'hits' in need:
        drop = {str(x).lower() for x in (copy.get('on_repeat') or {}).get('drop') or []}
        hard = private_tokens(S)[0]   # a hit that names a project ("ship moonbase") never reaches the deck
        named = lambda h: any(re.search(r'(?<![a-z0-9])' + re.escape(t) + r'(?![a-z0-9])', h, re.I) for t in hard)
        hits = [h for h in S.get('hits') or [] if h[0].lower() not in drop and not named(h[0]) and not (tone == 'clean' and SWEAR.search(h[0]))]
        D['hits'] = [[SWEAR.sub(lambda m: bleep(m.group(0)), h[0])] + list(h[1:]) for h in hits][:5]  # a sworn hit is bleeped
    if 'typos' in need:
        keep = {str(x).lower() for x in (copy.get('typos') or {}).get('keep') or []}
        D['typos'] = [t for t in S.get('typos') or [] if str(t.get('meant')).lower() in keep]
        D['misheard'] = [t for t in S.get('misheard') or [] if str(t.get('meant')).lower() in keep]
    sw = S.get('swears') or {}
    if 'swears' in need:  # the swear curve: bleeped words, but never in tone 'clean'
        D['swears'] = dict(total=sw.get('total'), top=sw.get('top') if tone != 'clean' else [], months=sw.get('months'))
    elif 'swears.total' in need:
        D['swears'] = dict(total=sw.get('total'))
    if 'models' in need:
        D['models'] = (S.get('models') or [])[:5]
    if 'extras.git' in need and ex.get('git'):
        D['extras']['git'] = {k: v for k, v in ex['git'].items() if k != 'email_filter'}
    v = ex.get('voice')
    if v:  # the voice card's waveform needs the days; cover and summary need only the totals
        D['extras']['voice'] = {k: v.get(k) for k in VOICE_BASE + tuple(f.split('.')[-1] for f in need if f.startswith('extras.voice.'))}
        if D['extras']['voice'].get('daily'):
            D['extras']['voice']['daily'] = D['extras']['voice']['daily'][-366:]
    # art: the house library, then the user's own pictures (proj-1, topic-2, any key a card or wildcard names)
    art = {}
    idx = json.load(open(SKILL / 'assets' / 'art' / 'index.json', encoding='utf-8'))
    for k, v in idx.items():
        if v.get('kind') == 'object':
            art[k] = b64(SKILL / 'assets' / 'art' / v['file'], 'image/webp')
    mine = dict(manifest_art(work))
    mine.update(P.get('art') or {})  # profile.json "art" wins over the manifest
    custom = set()
    for k, rel in mine.items():
        p = art_file(work, rel)
        if is_image(p):
            art[k] = shrink(p, 720 if not k.startswith(('proj-', 'topic-')) else 480)
            custom.add(k)
        else:
            print(f'warn  art.{k}: not a readable image, using house art')
    D['art'] = art
    if custom:
        descriptions = P.get('art_alt')
        descriptions = descriptions if isinstance(descriptions, dict) else {}
        # Null uses the renderer's contextual label, including when custom art replaces a house object.
        alt = {}
        for k in sorted(custom & described_art_keys(D, art)):
            value = descriptions.get(k)
            alt[k] = ' '.join(value.split()) or None if isinstance(value, str) else None
        if alt:
            D['art_alt'] = alt
    if P.get('portrait'):
        p = Path(P['portrait']).expanduser()
        p = p if p.is_absolute() else work / p
        D['portrait'] = shrink(p, 360) if is_image(p) else None
    return D


def load_json(p):
    try:
        v = json.load(open(p, encoding='utf-8'))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def manifest_art(work):
    """{key: file} for every picture recorded in WORK/art/manifest.json (gen_art.py)."""
    return {k: e['file'] for k, e in load_json(work / 'art' / 'manifest.json').items() if isinstance(e, dict) and e.get('file')}


def photo_credits(work, used):
    """'Photo credits: ...' for the CC BY stock photos in the deck (CC0 and public domain need none)."""
    out = []
    for k, e in load_json(work / 'art' / 'manifest.json').items():
        lic = str((e or {}).get('license') or '') if isinstance(e, dict) else ''
        if k in used and e.get('method') == 'stock' and re.search(r'\bCC[ -]?BY\b', lic, re.I):
            out.append(f"{e.get('credit') or e.get('author') or e.get('source')} ({lic})")
    return 'Photo credits: ' + '; '.join(dict.fromkeys(out)) if out else ''


def share_text(S, P, credits=''):
    t = (P.get('share') or '').strip()
    if not t:
        tot, arch = S.get('totals') or {}, (P.get('archetype') or {}).get('title')
        t = f"My AI Wrapped {S['year']}: {tot.get('prompts', 0):,} prompts in {tot.get('days', 0)} days."
        if arch:
            t += f'\nApparently I\'m "{arch}".'
    return t.rstrip() + '\n\n' + SHARE_CREDIT + '\n' + ('\n' + credits + '\n' if credits else '')


def final_lineup(pick):
    """The user's pick in their order, with cover first and whew, summary last."""
    return ['cover'] + [c for c in dict.fromkeys(pick) if c not in FIXED] + ['whew', 'summary']


def next_block(work, after):
    try:
        from next import emit
        emit(Path(work), after)
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', required=True)
    ap.add_argument('--out', help='output folder (default WORK/out)')
    ap.add_argument('--preview', action='store_true', help='write out/preview.html with card numbers, for the shortlist')
    ap.add_argument('--skip-check', action='store_true', help='skip check.py (tests only)')
    a = ap.parse_args()
    work = Path(a.work).expanduser()
    out = Path(a.out).expanduser() if a.out else work / 'out'
    try:
        S = json.load(open(work / 'stats.json', encoding='utf-8'))
    except (OSError, ValueError):
        print(f'Nothing to build: no readable stats.json in {work}. Run collect_all.py first.')
        sys.exit(2)
    if S.get('empty'):
        print('Nothing to build: no AI history was found on this machine. See references/remote.md.')
        sys.exit(2)
    step = 'preview' if a.preview else 'build'
    A = load_json(work / 'answers.json')
    if not a.preview and not a.skip_check:  # the final deck comes after the user saw the preview and picked
        prev, prof = out / 'preview.html', work / 'profile.json'
        if not prev.is_file() or (prof.is_file() and prev.stat().st_mtime < prof.stat().st_mtime):
            print('build stopped: the preview is missing or older than profile.json. Run build.py --preview, '
                  'show the user the numbered list, and record their pick first')
            next_block(work, step)
            sys.exit(1)
        if not A.get('pick'):
            print('build stopped: no pick yet. Show the user the preview and record their answer with '
                  'next.py --record pick \'["cover", ..., "whew", "summary"]\'')
            next_block(work, step)
            sys.exit(1)
    if not a.skip_check:
        r = subprocess.run([sys.executable, str(HERE / 'check.py'), '--work', str(work)], env=dict(os.environ, AIW_NO_NEXT='1'))
        if r.returncode:
            print('build stopped: fix profile.json and run again')
            next_block(work, 'check')
            sys.exit(1)
    P = json.load(open(work / 'profile.json', encoding='utf-8'))
    if not a.preview and A.get('pick'):
        P['lineup'] = final_lineup(A['pick'])
    D = deck_data(S, P, work)
    if a.preview:
        D['preview'] = True
    tpl = (SKILL / 'assets' / 'template.html').read_text(encoding='utf-8')
    font = base64.b64encode((SKILL / 'assets' / 'archivo.woff2').read_bytes()).decode()
    data = json.dumps(D, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    html = tpl.replace('__ARCHIVO__', font).replace('/*__DATA__*/null', data, 1)
    html = html.replace('<title>AI Wrapped</title>', f"<title>{'AI Wrapped ' + str(S['year'])}</title>", 1)
    out.mkdir(parents=True, exist_ok=True)
    deck, share = out / ('preview.html' if a.preview else 'wrapped.html'), out / 'share.txt'
    deck.write_text(html, encoding='utf-8')
    credits = photo_credits(work, set(D['art']))
    share.write_text(share_text(S, P, credits), encoding='utf-8')
    # leak scan the built files (pictures are base64 noise, so they're left out of the scan)
    # Only what came from the user's data is scanned: the injected deck data (minus pictures, the cover name the user
    # chose, the fixed credit and the private drop list) and the caption. The template and credit are fixed text, so a
    # folder that happens to share a word with them (ai-wrapped, json-tools) can't fail the build.
    errors, warnings = [], []
    named = {pj['key'] for pj in S.get('projects') or [] if pj.get('id') in (P.get('codenames') or {})}
    real = (A['real_names'] if 'real_names' in A else P.get('real_names')) is True  # the user's choice at kickoff
    hard, soft = private_tokens(S, allow=named if real else ())
    scanned = {k: v for k, v in D.items() if k not in ('name', 'credit', 'art', 'portrait', 'mode', 'tone', 'lineup', 'preview')}  # fixed words
    leak_scan(DATA_URI.sub('', json.dumps(scanned, ensure_ascii=False)), deck.name, hard, soft, errors.append, warnings.append)
    leak_scan(share_text(S, P, credits).replace(SHARE_CREDIT, ''), share.name, hard, soft, errors.append, warnings.append)
    for w in warnings:
        print('warn ', w)
    if errors:
        for e in errors:
            print('ERROR', e)
        deck.unlink(missing_ok=True)
        share.unlink(missing_ok=True)
        for f in [*out.glob('cards/[0-9][0-9]-*.png'), out / 'wrapped.mp4', out / 'wrapped-share.mp4']:
            f.unlink(missing_ok=True)  # an earlier render must not sit next to a failed build; nothing else is touched
        print('build failed: a private name reached the output; nothing was written')
        next_block(work, step)
        sys.exit(1)
    kb = os.path.getsize(deck) // 1024
    print(f'built {deck} ({kb} KB, {len(D["lineup"])} cards) and {share.name}')
    next_block(work, step)


if __name__ == '__main__':
    main()
