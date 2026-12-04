#!/usr/bin/env python3
"""What to do next. Reads the files in WORK and prints one NEXT block: the step, who you are, and the exact command.

    python3 next.py --work WORK                          # the NEXT block for where the run stands
    python3 next.py --work WORK --record kickoff '{...}' # save the user's answers (also: story, pick, export)
    python3 next.py --work WORK --tweak                  # bring back the last run (moved aside by detect.py)
    python3 next.py --work WORK --receipt                # the delivery receipt, any time

Every step script ends with `from next import emit; emit(work, '<step>')`. answers.json is written only here.
Set AIW_NO_NEXT=1 to silence emit() (scripts calling other scripts use it). Stdlib only, Python 3.9+.
"""
import argparse
import datetime
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
TONES = ('spicy', 'mild', 'clean')
WHY_NOT = ('user said don\'t ask', 'automated test')
EXPORTS = ('film', 'stills', 'both')
AGENTS = ('claude', 'codex', 'gemini_cli', 'antigravity', 'opencode', 'kilo', 'cursor', 'grok')
ALIAS = {'gemini': 'gemini_cli'}
ASK_RULE = ("ASK NOW, in a question dialog if you have one: any tool that shows the user a question with options to pick "
            "(AskUserQuestion, request_user_input, ask_user, question, or one like them, whatever it is called). Look in "
            "your tool list; if tools load on demand, search it for \"question\", \"ask\" or \"input\" first. Say the "
            "intro line in chat, then send each ROUND as one dialog call with its questions as given: header, question, "
            "and options (label and description) in order, the first one recommended; add any field your dialog requires (an "
            "id, \"multiSelect\": false). If the dialog returns "
            "before the user answers (the answer comes later as a new message), end your turn after opening it. Only if "
            "you have no dialog, or it is refused here: send the CHAT version as your whole message and END YOUR TURN. "
            "Run nothing else until every question is answered.")
TYPED = '<typed>'
ROLES = {1: ('a friendly app', 'short and plain'), 2: ('data engineer', 'quick'), 3: ('data analyst', 'deepest'),
         4: ('a friendly app', 'short'), 5: ('creative director and comedy writer', 'deep'), 6: ('art director', 'careful'),
         7: ('creative director', 'short'), 8: ('editor', 'quick'), 9: ('editor', 'quick')}
SOCIAL = 'Run npx make-ai-wrapped and make my AI Wrapped.'


# ---------------------------------------------------------------- small helpers

def default_year():
    t = datetime.date.today()
    return t.year if t.month > 1 else t.year - 1


def default_work():
    return Path.home() / '.ai-wrapped' / str(default_year())


def q(p):
    """A path or argument, quoted for the user's shell."""
    s = str(p)
    if os.name == 'nt':
        return f'"{s}"' if (' ' in s or not s) else s
    return shlex.quote(s)


PY = 'python3' if os.name != 'nt' else 'python'


def cmd(script, work, *args):
    return ' '.join([PY, q(HERE / script), '--work', q(work)] + [str(a) for a in args])


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def mtime(p):
    try:
        return Path(p).stat().st_mtime
    except OSError:
        return 0


def when(iso):
    try:
        return datetime.datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return 0


def say(text):
    """Print, even on a console that can't show the box-drawing characters (Windows cp1252)."""
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.replace('──', '--').replace('←', '<-').replace('✓', 'yes').replace('✗', 'no')
              .encode('ascii', 'replace').decode('ascii'), flush=True)


def human_mb(mb):
    if not mb:
        return 'under 1 MB'
    return f'{mb / 1000:.1f} GB' if mb >= 1000 else f'{mb} MB'


# ---------------------------------------------------------------- archive (detect.py) and --tweak

def archive(work, tag=''):
    """Move WORK's top-level files plus out/ and art/ into WORK/previous-<YYYYMMDD-HHMM>/. Never deletes. Returns the folder."""
    work = Path(work)
    items = [p for p in work.iterdir() if p.is_file() or (p.is_dir() and p.name in ('out', 'art'))] if work.is_dir() else []
    if not items:
        return None
    base = 'previous-' + datetime.datetime.now().strftime('%Y%m%d-%H%M') + tag
    dest, n = work / base, 2
    while dest.exists():
        dest, n = work / f'{base}-{n}', n + 1
    dest.mkdir()
    for p in items:
        shutil.move(str(p), str(dest / p.name))
    return dest


def tweak(work):
    """Bring back the newest previous run when WORK has no profile.json. Anything in the way is moved aside, not deleted."""
    if (work / 'profile.json').exists():
        return 'profile.json is here already: edit it in place.'
    prev = sorted(p for p in work.glob('previous-*') if p.is_dir() and not p.name.endswith('-replaced'))
    if not prev:
        return 'No previous run to bring back.'
    src = prev[-1]
    clash = [p for p in src.iterdir() if (work / p.name).exists()]
    aside = None
    if clash:
        aside = work / ('previous-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S') + '-replaced')
        aside.mkdir()
        for p in clash:
            shutil.move(str(work / p.name), str(aside / p.name))
    for p in list(src.iterdir()):
        shutil.move(str(p), str(work / p.name))
    src.rmdir()
    return f'Brought back the last run from {src.name}.' + (f' The newer files went to {aside.name}.' if aside else '')


# ---------------------------------------------------------------- reading the run

def required_art(S, P):
    """Picture keys the deck needs when custom art is on (check.py enforces the same list)."""
    keys = ['archetype', 'whew'] + [f'proj-{i}' for i in range(1, min(8, len(S.get('projects') or [])) + 1)]  # the list's 5 and the wall's first row and a half
    if 'moonlighting' in (P.get('lineup') or []):
        n = sum(1 for v in (S.get('topics') or {}).values() if isinstance(v, (int, float)) and v >= 10)
        keys += [f'topic-{i}' for i in range(1, min(5, n) + 1)]
    keys += [w['art'] for w in P.get('wildcards') or [] if isinstance(w, dict) and w.get('art')]
    return list(dict.fromkeys(keys))


def art_status(work, S, P):
    man = load(work / 'art' / 'manifest.json') or {}
    need = required_art(S, P)
    done = {k for k in need if isinstance(man.get(k), dict) and ((man[k].get('file') and (work / man[k]['file']).exists()) or man[k].get('reason'))}
    return need, [k for k in need if k not in done], man


def insights_needed(S):
    return 8 if ((S.get('totals') or {}).get('typed') or 0) >= 200 else 3


def check_ok(work, art=True):
    """Run check.py quietly (art=False: leave out the missing-pictures check). None when it can't run."""
    env = dict(os.environ, AIW_NO_NEXT='1', PYTHONUTF8='1')
    if not art:
        env['AIW_SKIP_ART'] = '1'
    try:
        r = subprocess.run([sys.executable, str(HERE / 'check.py'), '--work', str(work)], capture_output=True, text=True,
                           timeout=180, env=env, encoding='utf-8', errors='replace')
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return None


def film_ready(D):
    deps = D.get('deps') or {}
    ff = deps.get('ffmpeg') or shutil.which(os.environ.get('FFMPEG_PATH') or 'ffmpeg')
    return bool(ff and deps.get('playwright') and deps.get('render_browser'))


def autopilot(work):
    """The story check and the export are never asked: they are recorded here. With "asked": false (the user said don't
    ask, or an automated test) the pick takes the recommended cut too. Returns one line per answer taken that the
    agent should mention."""
    notes = []
    for _ in range(4):
        n, done, f = state(work)
        A, P = f['A'], f['P']
        auto = A.get('asked') is False
        why = A.get('why_not') or 'no questions'
        if n == 4:
            what, value, line = 'story', 'skip', ''
        elif n == 7 and auto and f.get('preview_ready'):
            what, value, line = 'pick', P.get('pick') or [], f"took my recommended cut ({len(P.get('pick') or [])} cards)"
        elif n == 8 and f.get('deck_ready') and not A.get('export'):
            value = 'both' if film_ready(f['D']) else 'stills'
            what, line = 'export', f'export: {value} (recommended)' if auto else ''
        else:
            break
        try:
            record(work, what, json.dumps(value), quiet=True)
        except SystemExit:  # the recommended answer didn't validate: show the normal block instead
            break
        if line:
            notes.append(f'No questions this run ({why}): {line}. Say so in one line.')
    return notes


def render_done(work, export):
    out, deck = work / 'out', mtime(work / 'out' / 'wrapped.html')
    film = mtime(out / 'wrapped.mp4') >= deck > 0
    stills = any(mtime(p) >= deck > 0 for p in (out / 'cards').glob('*.png')) if (out / 'cards').is_dir() else False
    return dict(film=film, stills=stills, both=film and stills).get(export, False)


def state(work):
    """(step 1-9, done?, facts). Step 9 with done=True means the run is delivered."""
    A, D = load(work / 'answers.json'), load(work / 'detect.json')
    S, P = load(work / 'stats.json'), load(work / 'profile.json')
    f = dict(A=A or {}, D=D or {}, S=S or {}, P=P or {})
    if not A:
        return 1, False, f
    rec = A.get('recorded') or {}
    if not S or mtime(work / 'stats.json') < when(rec.get('kickoff')):
        return 2, False, f
    if S.get('empty'):
        f['empty'] = True
        return 2, False, f
    if not P or len(P.get('insights') or []) < insights_needed(S) or (S.get('run_id') and P.get('run_id') != S.get('run_id')):
        return 3, False, f
    if A.get('story') is None:
        return 4, False, f
    if not P.get('lineup') or not P.get('copy') or not P.get('pick'):
        return 5, False, f
    if check_ok(work, art=False) is False:  # cards and copy pass before any picture is made
        f['check_failed'] = True
        return 5, False, f
    if A.get('art') is not False:
        need, missing, _ = art_status(work, S, P)
        if missing:
            f['art_missing'], f['art_need'] = missing, need
            return 6, False, f
    if check_ok(work) is False:
        f['check_failed'] = True
        return 5, False, f
    pick = A.get('pick')
    stale_pick = pick and any(c not in (P.get('lineup') or []) for c in pick)
    if mtime(work / 'out' / 'preview.html') < mtime(work / 'profile.json') or not pick or stale_pick:
        f['preview_ready'] = mtime(work / 'out' / 'preview.html') >= mtime(work / 'profile.json')
        f['stale_pick'] = stale_pick
        return 7, False, f
    deck = mtime(work / 'out' / 'wrapped.html')
    if deck < mtime(work / 'profile.json') or deck < when(rec.get('pick')) or not A.get('export'):
        f['deck_ready'] = deck >= max(mtime(work / 'profile.json'), when(rec.get('pick')))
        return 8, False, f
    return 9, render_done(work, A['export']), f


# ---------------------------------------------------------------- the blocks

def header(n):
    role, effort = ROLES[n]
    return f'── NEXT · STEP {n}/9 · {role} · {effort} ──'


def question(header, text, options):
    """One dialog question: options are (label, description, set), the recommended one first."""
    opts = [dict(label=l + (' (Recommended)' if k == 0 else ''), description=d, set=v) for k, (l, d, v) in enumerate(options)]
    return dict(header=header, question=text, options=opts)


def ask_block(qs, intro, chat_end=''):
    """Print questions twice from one source: DIALOG ROUNDS (at most 3 a round) and the numbered chat fallback."""
    rounds = [qs[k:k + 3] for k in range(0, len(qs), 3)]
    L = [ASK_RULE, 'Intro line: ' + intro]
    for k, r in enumerate(rounds, 1):
        L.append(f'ROUND {k}/{len(rounds)} ' + json.dumps([dict(header=x['header'], question=x['question'],
                 options=[dict(label=o['label'], description=o['description']) for o in x['options']]) for x in r],
                 ensure_ascii=False))
    L.append('CHAT version (only with no dialog):')
    L.append('  ' + intro)
    for k, x in enumerate(qs, 1):
        opts = [o['label'].replace(' (Recommended)', '') + (' (recommended: ' if n == 0 else ' (') + o['description'] + ')'
                for n, o in enumerate(x['options'])]
        L.append(f'  {k}. {x["question"]} ' + ' · '.join(opts))
    if chat_end:
        L.append('  ' + chat_end)
    L.append(f'Each answer sets ({TYPED} = the words they typed, in the dialog\'s "Other" box or in chat):')
    for x in qs:
        for o in x['options']:
            L.append(f'  {x["header"]} · "{o["label"]}" → ' + json.dumps(o['set'], ensure_ascii=False))
    return L


def kickoff_text(D):
    """Ask only what we can't work out ourselves (agents when there is a real choice, project names, the year); the
    rest are said once in the intro as our picks. Returns (questions, intro, defaults for the record command)."""
    deps, host = D.get('deps') or {}, D.get('host') or 'unknown'
    agents = sorted([s for s in D.get('sources') or [] if s.get('kind') == 'agent'], key=lambda s: -(s.get('mb') or 0))
    top = agents
    if len(agents) >= 3:
        big = agents[0].get('mb') or 1
        top = [a for a in agents if (a.get('mb') or 0) >= big * 0.1][:4]
        top = top if len(top) >= 2 else agents[:2]
    sized = lambda xs: ' + '.join(f"{a['label']} ({human_mb(a.get('mb'))})" for a in xs)
    found = picture_engines(deps)
    can_draw = bool(host in ('codex', 'antigravity') or found or deps.get('image_cli'))
    name = D.get('name')
    film = bool(deps.get('node') and not deps.get('ffmpeg'))
    if host in ('codex', 'antigravity'):
        pics = f'pictures drawn by {host.capitalize()} in our style'
    elif found:
        pics = 'pictures drawn by ' + ENGINE_NAMES[found[0]] + (f' ({ENGINE_NAMES[found[1]]} as backup)' if found[1:] else '') + ' in our style'
    elif can_draw:
        pics = 'custom pictures in our style'
    else:
        pics = 'free stock photos, recoloured in our style'
    picks = [f'cover name {name or "You"}', 'a spicy roast', pics + ' (only short object descriptions go online, never names)']
    if deps.get('gh_logged_in'):
        picks.append('your GitHub activity')
    if film:
        picks.append('I install ffmpeg, a free tool the film needs')
    qs = []
    if agents and top != agents:
        rest = [a for a in agents if a not in top]
        qs.append(question('Agents', 'Which agents should the story cover?', [
            ('Where your year was', sized(top), {'sources': [a['key'] for a in top]}),
            ('All of them', 'Also ' + ', '.join(a['label'] for a in rest), {'sources': 'all'})]))
    qs.append(question('Projects', 'Project names on the cards?', [
        ('Made-up', 'Cards get shared; names stay close, like "Budget App", brands swapped', {'real_names': False}),
        ('My real names', 'Tidied up, like "Recipe Box"', {'real_names': True})]))
    qs.append(question('Your year', 'Anything your year was about, or anything to keep out?', [
        ('Find it in my history', 'I find the story myself', {'focus': None}),
        ("I'll type it", 'A launch, a new job, a move, or what to leave out', {'focus': TYPED})]))
    intro = ("I'll turn your AI history into a Wrapped: share cards, a short film and a deck to tap through. About 20 "
             "minutes, and your history stays on this machine. My picks: " + ', '.join(picks) + '. Say if you want any '
             f'changed. {"Two" if len(qs) == 2 else "Three"} quick questions first:')
    sources = [a['key'] for a in top] if top and top != agents else 'all'
    defaults = dict(asked=True, name=name, sources=sources, tone='spicy', real_names=False, art=True, stock=True,
                    engines=found, art_setup=None if can_draw else 'no', github=bool(deps.get('gh_logged_in')), focus=None)
    if film:
        defaults['ffmpeg'] = 'install'
    return qs, intro, defaults


ENGINE_NAMES = {'codex': 'Codex', 'agy': 'Antigravity'}
METHOD_NAMES = {'host-tool': 'your agent', 'codex-cli': 'Codex', 'antigravity-cli': 'Antigravity', 'gemini-cli': 'Gemini',
                'stock': 'stock photos', 'drawn': 'drawn', 'library': 'bundled'}


def picture_engines(deps):
    """The drawing CLIs ready on this machine, best first: Codex (ChatGPT login), then Antigravity (signed in)."""
    return [e for e, ok in (('codex', deps.get('codex_chatgpt_login')), ('agy', deps.get('agy_signed_in'))) if ok]


def record_cmd(work, what, value):
    v = json.dumps(value) if not isinstance(value, str) else value
    return ' '.join([PY, q(HERE / 'next.py'), '--work', q(work), '--record', what, q(v)])


def block(work, n, done, f, after=''):
    A, D, S, P = f['A'], f['D'], f['S'], f['P']
    out = [header(n)]
    w = out.append
    if n == 1:
        if not D:
            w('Run detect first; it prints the questions to ask:')
            w('  ' + ' '.join([PY, q(HERE / 'detect.py'), '--work', q(work)]))
            return out
        if not D.get('sources'):
            w('No AI history on this machine. Tell the user plainly; never fake a deck.')
            w(f'Read {q(SKILL / "references" / "remote.md")}: run the skill where the agents ran, copy the history here, or add chat exports.')
            return out
        if after == 'collect':
            w('No answers yet, so nothing was collected. Ask the kickoff questions first.')
        qs, intro, defaults = kickoff_text(D)
        w('Ask the user these questions, nothing else (plain words, no file names or tool names).')
        w('Cover name: if you already know the user\'s first name (from your memory, their instructions or this chat), '
          'use it in the intro and in "name" below. Mine is ' + (f'{D["name"]!r}, from their {D.get("name_from") or "settings"}' if D.get('name') else 'none ("You")') + '.')
        out += ask_block(qs, intro, 'Answer in one line, or say "go with your picks".')
        w('Then record: start from this command (my picks) and change only what their answers set:')
        w('  ' + record_cmd(work, 'kickoff', defaults))
        w('If they change a pick in words, set it too: "name", "tone" (spicy, mild or clean), "art": false and "engines": [] '
          'for no pictures, "stock": false for no online photo search, "github": false.')
        w('Only if the user said in words not to ask: "asked": false, "why_not": "user said don\'t ask".')
        return out
    if n == 2:
        if f.get('empty'):
            w('Nothing was found on this machine. Tell the user plainly; never fake a deck.')
            w(f'Read {q(SKILL / "references" / "remote.md")}: run the skill where the agents ran, copy the history here, or add chat exports.')
            return out
        if after == 'collect':
            w('Collection did not finish: read the lines above, fix what they say, then run it again:')
        else:
            w('Collect the history the user chose (it reads their answers; add --chat FILE for any export file they gave you):')
        w('  ' + cmd('collect_all.py', work))
        w('It takes a minute or two on a big history. Tell the user one line, like "Reading your agents now."')
        if A.get('ffmpeg') == 'install' and not film_ready(D) and not shutil.which('ffmpeg'):
            w('While it runs, install ffmpeg for the film (the user already knows): macOS `brew install ffmpeg`, Windows '
              '`winget install Gyan.FFmpeg`, Linux: the line in references/render.md. Never type a password: if it asks '
              'for one or fails, skip it; the film becomes stills and the receipt says how to add it.')
        return out
    if n == 3:
        need = insights_needed(S)
        if P and S.get('run_id') and P.get('run_id') != S.get('run_id'):
            w(f'profile.json is from another run: set "run_id": "{S["run_id"]}" and check every codename against the new project list.')
        w(f'Read all of {q(work / "summary.md")} and the parts of stats.json it points to. Never open rows/ or any log.')
        w('First the coverage audit (SKILL.md): compare each tool\'s prompts with its size in detect.json; explain every gap.')
        w(f'Think with {q(SKILL / "references" / "insights.md")}: list 20+ candidate facts about this person, score them, keep the best.')
        w(f'Then write {q(work / "profile.json")} with "run_id": "{S.get("run_id") or "(the run_id from stats.json)"}" and "insights": '
          f'{need} or more {{"fact", "data_ref", "why"}}. Each data_ref is a path that resolves in stats.json.')
        if A.get('focus'):
            w('The user said: ' + json.dumps(A['focus']) + '. What they want in is a hunch to test (topics.json), never '
              'invented; anything they want kept out stays out.')
        w('Then run: ' + ' '.join([PY, q(HERE / 'next.py'), '--work', q(work)]))
        return out
    if n == 4:  # older answers.json only: the story check is no longer asked
        w('No question here. Record it and go on:')
        w('  ' + record_cmd(work, 'story', 'skip'))
        return out
    if n == 5:
        if f.get('check_failed'):
            w('check.py found errors. Run it, fix every ERROR in profile.json, and run it again:')
            w('  ' + cmd('check.py', work))
            return out
        refs = SKILL / 'references'
        w('Tell the user one line, not a question: two or three things that stood out (plain words), and that you are '
          'writing the cards now.')
        w(f'Read {q(refs / "cards.md")}, {q(refs / "voice.md")} and {q(refs / "style.md")} (up to "Reference").')
        w(f'In profile.json write: "tone": "{A.get("tone", "spicy")}", "real_names": {json.dumps(bool(A.get("real_names")))}, codenames, archetype,')
        w('"lineup" (the long list for the preview, up to 25, only cards with real data), "pick" (your recommended cut, about 17),')
        w('"dropped" {card: reason} for every eligible card you left out, and copy for every card.')
        w('Invent 1-3 wildcards: cards our catalog lacks, each built on one insight ("from": its index), with its own "art" key and palette')
        w('(insights.md, cards.md). If none is worth it, say why in "dropped": {"wildcards": "..."}.')
        if A.get('focus'):
            w('From the kickoff: ' + json.dumps(A['focus']) + '. Keep out anything they named; note it in "dropped".')
        if A.get('story') and A['story'] != 'skip':
            w('Honour what the user asked for: ' + json.dumps(A['story']))
        w('Then run: ' + cmd('check.py', work))
        return out
    if n == 6:
        w('Make the custom pictures. Ask the art script how this machine can draw, and do its recommended action:')
        w('  ' + cmd('gen_art.py', work, '--check'))
        if A.get('art_setup') == 'yes':
            w('The user said yes to setting up Codex: install it if needed and let them sign in themselves. Never sign in for them.')
        w('Then run this until nothing is missing; it says how to record each picture:')
        w('  ' + cmd('gen_art.py', work, '--missing'))
        w(f"Still missing ({len(f['art_missing'])} of {len(f['art_need'])}): " + ', '.join(f['art_missing']))
        w('Tell the user one line, like "Drawing 9 pictures, about 3 minutes."')
        return out
    if n == 7:
        if not f.get('preview_ready'):
            w('Build the preview of the long list:')
            w('  ' + cmd('build.py', work, '--preview'))
            if A.get('pick') and not f.get('stale_pick'):
                w('Their pick still fits the lineup, so it stays: do not ask again.')
            return out
        w(f'Open {q(work / "out" / "preview.html")} for the user (open / xdg-open / start; skip on a remote machine). Then send:')
        if f.get('stale_pick'):
            w('(The lineup changed since their last pick, so ask again.)')
        w('  the numbered list below with your recommended cut marked, and the private codename map (chat only, never a file).')
        out += ['  ' + x for x in pick_list(S, P)]
        lineup, cut = P.get('lineup') or [], P.get('pick') or []
        every = ['cover'] + [c for c in lineup if c not in ('cover', 'whew', 'summary')] + ['whew', 'summary']
        out += ask_block([question('Cards', 'Which cards go in your Wrapped?', [
            (f'My {len(cut)} picks', 'The cards marked * in the list', {'pick': cut}),
            (f'All {len(lineup)} cards', 'The whole long list', {'pick': every}),
            ('Let me change it', 'Type it, like: drop 4 and 9, add 12 back', {'pick': TYPED})])],
            'Here are your cards; the preview is open.', 'Reply in one line: looks good, drop 4 and 9, or add a card back.')
        w('Turn a typed answer into card ids (cover first, whew and summary last) and record it:')
        w('  ' + record_cmd(work, 'pick', cut))
        return out
    if n == 8:
        if not f.get('deck_ready'):
            w('Build the final deck from the user\'s pick:')
            w('  ' + cmd('build.py', work))
            return out
        value = 'both' if film_ready(D) else 'stills'
        w('No question here. Record it and go on:')
        w('  ' + record_cmd(work, 'export', value))
        return out
    # 9
    deck, outdir = work / 'out' / 'wrapped.html', work / 'out'
    if not done:
        flag = dict(film='--video', stills='--stills', both='').get(A.get('export'), '')
        render = ' '.join(['node', q(HERE / 'render.mjs'), q(deck), q(outdir)])
        w('Render. First the plan (seconds), then the export (the film takes minutes: run it in the background):')
        w('  ' + render + ' --check')
        w('  ' + render + (' ' + flag if flag else ''))
        w('When it finishes, run: ' + ' '.join([PY, q(HERE / 'next.py'), '--work', q(work)]))
        return out
    opener = 'open' if sys.platform == 'darwin' else 'start ""' if os.name == 'nt' else 'xdg-open'
    local = ((D.get('env') or {}).get('kind') or 'local') == 'local'
    w('Done. Hand it over:')
    if local:
        w(f'  1. Open the folder for them: {opener} {q(outdir)}')
    else:
        w(f'  1. This is a remote machine: give the folder {q(outdir)} and the scp line from references/remote.md.')
    w('  2. Give them this caption, ready to paste:')
    out += ['     ' + x for x in caption(work)]
    w('  3. Repeat the RECEIPT below to the user, then the delivery lines from SKILL.md (Deliver).')
    w('  Later changes ("swap card 6", "make it meaner"): edit profile.json, then run next.py again.')
    out += [''] + receipt(work)
    return out


def card_label(c, P):
    wild = {w.get('id'): w for w in P.get('wildcards') or [] if isinstance(w, dict)}
    text = (wild.get(c) or {}).get('headline') or ((P.get('copy') or {}).get(c) or {}).get('headline') or ''
    text = ' '.join(str(text).split())
    return c + (f' ("{text[:48]}{"..." if len(text) > 48 else ""}")' if text else '') + (' [wildcard]' if c in wild else '')


def pick_list(S, P):
    cut = set(P.get('pick') or [])
    L = [f'{i:>2}{"*" if c in cut else " "} {card_label(c, P)}' for i, c in enumerate(P.get('lineup') or [], 1)]
    L.append(f'    * = my recommended cut ({len([c for c in P.get("lineup") or [] if c in cut])} cards)')
    names = {p.get('id'): p.get('key') for p in S.get('projects') or [] if isinstance(p, dict)}
    cn = P.get('codenames') or {}
    if cn:
        L.append('    Your projects (private, for this chat only):')
        for pid, v in cn.items():
            title = v.get('title') if isinstance(v, dict) else v
            L.append(f'      {title} ← {names.get(pid, pid)}')
    return L


def caption(work):
    txt = ''
    try:
        txt = (work / 'out' / 'share.txt').read_text(encoding='utf-8').strip()
    except OSError:
        pass
    lines = [l for l in txt.splitlines() if l.strip()] or ['My year with AI, wrapped.']
    if 'make my ai wrapped' not in txt.lower():
        lines.append(SOCIAL)
    return lines


def receipt(work):
    A, S, P = load(work / 'answers.json') or {}, load(work / 'stats.json') or {}, load(work / 'profile.json') or {}
    D = load(work / 'detect.json') or {}
    rec = A.get('recorded') or {}
    L = ['RECEIPT (repeat this to the user)']
    if not A:
        L.append('  Questions asked: ✗ (no answers recorded)')
    elif A.get('asked') is False:
        L.append(f"  Questions asked: ✗ ({A.get('why_not')})")
    else:
        steps = [s for s in ('kickoff', 'pick') if rec.get(s)]
        L.append(f"  Questions asked: ✓ ({', '.join(steps)})")
    if A:
        L.append(f"  Picks: cover name {A.get('name') or 'You'} · roast {A.get('tone') or 'spicy'} · "
                 f"{'real' if A.get('real_names') else 'made-up'} project names" + (' · GitHub' if A.get('github') else ''))
    found = [s['label'] for s in D.get('sources') or [] if s.get('kind') == 'agent']
    used = [t.get('label') or t.get('key') for t in S.get('tools') or []]
    L.append(f"  Sources: {', '.join(used) or 'none yet'}" + (f" ({len(used)} of {len(found)} agents found)" if found else ''))
    if A.get('art') is False:
        L.append('  Custom pictures: off (the user said no)')
    elif S and P:
        need, missing, man = art_status(work, S, P)
        entry = lambda k: man[k] if isinstance(man.get(k), dict) else {}
        made = [k for k in need if k not in missing and entry(k).get('file') and entry(k).get('method') != 'library']
        methods = {}
        for k in need:
            if k not in missing:
                m = entry(k).get('method') or ('library' if not entry(k).get('file') else '?')
                methods[m] = methods.get(m, 0) + 1
        credits = sum(1 for k in need if entry(k).get('method') == 'stock' and 'by' in str(entry(k).get('license') or '').lower())
        seen = sum(1 for k in made if entry(k).get('checked'))
        L.append(f"  Custom pictures: {len(made)}/{len(need)}" + (f" ({', '.join(f'{METHOD_NAMES.get(m, m)} {n}' for m, n in methods.items())})" if methods else '')
                 + (f" · looked at: {seen}/{len(made)}" if made else '')
                 + (f" · stock credits: {credits} (in share.txt)" if credits else '')
                 + (f" · missing: {', '.join(missing)}" if missing else ''))
    else:
        L.append('  Custom pictures: not made yet')
    lineup = P.get('lineup') or []
    shipped = A.get('pick') or P.get('pick') or []
    wild = {w.get('id') for w in P.get('wildcards') or [] if isinstance(w, dict)}
    L.append(f'  Cards in the long list: {len(lineup)}')
    L.append(f"  Cards shipped: {len(shipped)}" + (f" · export: {A['export']}" if A.get('export') else ''))
    if A.get('export') == 'stills' and not film_ready(D):
        L.append('  Film: not made here (it needs ffmpeg and a browser). Add them, then: next.py --record export both')
    L.append(f"  Wildcards: {len(wild)} written, {len([c for c in shipped if c in wild])} shipped")
    under = []
    cov = S.get('coverage') or {}
    if cov.get('partial'):
        under.append(f"only {cov.get('span_days')} days of history")
    cost = S.get('cost') or {}
    if cost.get('not_counted'):
        under.append('API bill leaves out ' + ', '.join(cost['not_counted']))
    if cost.get('unpriced_models'):
        under.append(f"{len(cost['unpriced_models'])} model(s) without a known price")
    L.append('  Undercounted: ' + ('; '.join(under) if under else 'nothing known'))
    return L


def emit(work, after=''):
    """Print the NEXT block for this run. Called at the end of every step script; never raises."""
    if os.environ.get('AIW_NO_NEXT'):
        return
    try:
        work = Path(work).expanduser()
        notes = autopilot(work)
        n, done, f = state(work)
        b = block(work, n, done, f, after)
        say('\n' + '\n'.join(b[:1] + notes + b[1:]))
    except Exception as e:  # a NEXT block must never break the script that prints it
        say(f'\n── NEXT ──\nRun: {PY} {q(HERE / "next.py")} --work {q(work)}   (could not read the run: {type(e).__name__})')


# ---------------------------------------------------------------- --record

def fail(msg):
    say('NOT RECORDED: ' + msg)
    sys.exit(2)


def parse_value(raw):
    if raw == '-':
        raw = sys.stdin.read()
    try:
        return json.loads(raw)
    except ValueError:
        return raw.strip()


def validate(what, v, work, A):
    if what == 'kickoff':
        if not isinstance(v, dict):
            fail('kickoff needs a JSON object, like {"asked": true, "sources": "all", ...}.')
        miss = [k for k in ('asked', 'sources', 'tone', 'real_names', 'art') if k not in v]
        if miss:
            fail('kickoff is missing: ' + ', '.join(miss))
        if v['asked'] is False:
            if v.get('why_not') not in WHY_NOT:
                fail('"asked": false needs "why_not": "user said don\'t ask" or "automated test". Otherwise ask the user.')
        elif v['asked'] is True:
            v['why_not'] = None
        else:
            fail('"asked" must be true or false.')
        src = v['sources']
        if isinstance(src, str) and src != 'all':
            src = [s.strip() for s in src.split(',') if s.strip()]
        if src != 'all':
            if not isinstance(src, list) or not src or not all(isinstance(s, str) for s in src):
                fail('"sources" must be "all" or a list of tool keys, like ["claude", "codex"].')
            D = load(work / 'detect.json') or {}
            known = set(AGENTS) | {s['key'] for s in D.get('sources') or []} | {p.stem for p in (work / 'specs').glob('*.json')}
            src = [ALIAS.get(s.lower(), s.lower()) for s in src]
            bad = [s for s in src if s not in known]
            if bad:
                fail(f"unknown source {', '.join(bad)}. Use: {', '.join(sorted(known))} or \"all\".")
        v['sources'] = src
        if v['tone'] not in TONES:
            fail(f'"tone" must be one of {", ".join(TONES)}.')
        for k in ('real_names', 'art'):
            if not isinstance(v[k], bool):
                fail(f'"{k}" must be true or false.')
        v['github'] = bool(v.get('github'))
        if v.get('stock') is None and v['asked'] and v['art']:
            fail('"stock" must be true or false: the kickoff asks whether stock photos may be searched online.')
        if v.get('stock') is not None and not isinstance(v['stock'], bool):
            fail('"stock" must be true or false.')
        v['stock'] = v.get('stock')
        if v.get('engines') is not None:
            e = v['engines']
            e = [x.strip() for x in e.split(',') if x.strip()] if isinstance(e, str) else e
            if not isinstance(e, list) or not all(isinstance(x, str) for x in e):
                fail('"engines" must be a list in order, like ["codex", "agy"], or [] for none.')
            e = [{'antigravity': 'agy', 'openai': 'codex'}.get(x.lower(), x.lower()) for x in e]
            if [x for x in e if x not in ENGINE_NAMES]:
                fail('"engines" may hold only "codex" and "agy" (Antigravity), in the order the user wants.')
            v['engines'] = list(dict.fromkeys(e))
        if v.get('art_setup') not in (None, 'yes', 'no'):
            fail('"art_setup" must be "yes", "no" or null.')
        v['art_setup'] = v.get('art_setup')
        for k in ('name', 'focus'):
            if v.get(k) is not None and not isinstance(v[k], str):
                fail(f'"{k}" must be text or null.')
            v[k] = (v.get(k) or '').strip() or None
        return v
    if what == 'story':
        if not isinstance(v, str) or not v.strip():
            fail('story needs the user\'s words, or "skip".')
        return 'skip' if v.strip().lower() in ('skip', '"skip"') else v.strip()
    if what == 'pick':
        P = load(work / 'profile.json') or {}
        lineup = P.get('lineup') or []
        if isinstance(v, str):
            v = [s.strip() for s in v.split(',') if s.strip()]
        if not isinstance(v, list) or not all(isinstance(c, str) for c in v):
            fail('pick needs a list of card ids, like ["cover", "tally", "whew", "summary"].')
        if not lineup:
            fail('profile.json has no lineup yet.')
        bad = [c for c in v if c not in lineup]
        if bad:
            fail(f"not in the long list: {', '.join(bad)}. Card ids are: {', '.join(lineup)}")
        if len(set(v)) != len(v):
            fail('a card is listed twice.')
        if not v or v[0] != 'cover' or v[-2:] != ['whew', 'summary']:
            fail('pick must start with cover and end with whew, summary.')
        return v
    if what == 'export':
        v = str(v).strip().lower()
        if v not in EXPORTS:
            fail('export must be film, stills or both.')
        return v
    if what == 'art_setup':
        v = str(v).strip().strip('"').lower()
        if v not in ('yes', 'no'):
            fail('art_setup must be yes or no.')
        return v
    fail(f'unknown step {what}: use kickoff, story, pick, export or art_setup.')


def record(work, what, raw, quiet=False):
    A = load(work / 'answers.json') or {}
    v = validate(what, parse_value(raw), work, A)
    if what == 'kickoff':
        A.update({k: val for k, val in v.items()})
        A['version'] = 1
        for k in ('pick', 'export'):
            A.setdefault(k, None)
        if A.get('story') is None:
            A['story'] = 'skip'
    else:
        if not A:
            fail('record the kickoff answers first.')
        A[what] = v
    A.setdefault('recorded', {})[what] = datetime.datetime.now().astimezone().isoformat()
    order = ['version', 'asked', 'why_not', 'name', 'sources', 'tone', 'real_names', 'art', 'stock', 'engines', 'art_setup', 'github', 'focus', 'story', 'pick', 'export', 'recorded']
    A = {**{k: A[k] for k in order if k in A}, **{k: A[k] for k in A if k not in order}}
    work.mkdir(parents=True, exist_ok=True)
    tmp = work / 'answers.json.tmp'
    tmp.write_text(json.dumps(A, indent=1), encoding='utf-8')
    os.replace(tmp, work / 'answers.json')
    if not quiet:
        say(f'Recorded {what}.')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--work')
    ap.add_argument('--record', nargs=2, metavar=('STEP', 'VALUE'), help="kickoff|story|pick|export|art_setup and its JSON or text ('-' reads stdin)")
    ap.add_argument('--tweak', action='store_true', help='bring back the last run if WORK has no profile.json')
    ap.add_argument('--receipt', action='store_true', help='print the delivery receipt')
    ap.add_argument('--json', action='store_true', help='print {"step": n, "done": bool} only')
    a = ap.parse_args()
    work = Path(a.work).expanduser() if a.work else default_work()
    if a.receipt:
        say('\n'.join(receipt(work)))
        return
    if a.record:
        record(work, *a.record)
    if a.tweak:
        say(tweak(work))
    notes = autopilot(work)
    n, done, f = state(work)
    if a.json:
        print(json.dumps(dict(step=n, done=done)))
        return
    b = block(work, n, done, f)
    say('\n'.join(b[:1] + notes + b[1:]))


if __name__ == '__main__':
    main()
