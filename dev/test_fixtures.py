#!/usr/bin/env python3
"""Run the whole data pipeline against each synthetic home and check the results.

    python3 dev/test_fixtures.py            # rebuilds dev/fixtures, runs, prints PASS/FAIL per check

Checks: tool mode, prompt counts per tool (vs what make_fixtures wrote), extras, and that canary strings planted in
credential files / content columns never appear in any output.
"""
import datetime
import json
import shutil
import os
import subprocess
import sys
from pathlib import Path

DEV = Path(__file__).resolve().parent
SCRIPTS = DEV.parent / 'skills' / 'ai-wrapped' / 'scripts'
FIX = DEV / 'fixtures'
CANARIES = ('CANARY', 'SECRET-SHOULD-NEVER-BE-READ', 'PRIVATE TITLE')
MODES = {'solo-claude': 'solo', 'solo-codex': 'solo', 'duel': 'duel', 'squad': 'squad', 'extras-only': 'extras', 'history-only': 'squad',
         'empty': None}
fails = 0


def check(name, ok, detail=''):
    global fails
    fails += not ok
    print(f"  {'PASS' if ok else 'FAIL'} {name}{'  ' + str(detail) if detail else ''}")


def env_for(home, **extra):
    e = {k: v for k, v in os.environ.items() if k not in ('CLAUDE_CONFIG_DIR', 'CODEX_HOME', 'XDG_DATA_HOME', 'GEMINI_CLI_HOME', 'OLLAMA_MODELS',
                                                           'HF_HOME', 'SSH_CONNECTION', 'SSH_TTY', 'CLAUDE_CODE_REMOTE', 'CODESPACES')}
    e.update(HOME=str(home), AIW_SYSROOT=str(home), GIT_CONFIG_NOSYSTEM='1', AIW_NAME='Sam Lee')
    e.update(extra)  # system paths (/Applications, dict) come from the fixture too
    return e


def main():
    year = datetime.date.today().year
    r = subprocess.run([sys.executable, str(DEV / 'make_fixtures.py'), '--year', str(year)], capture_output=True, text=True)
    if r.returncode:
        print(r.stderr); sys.exit(1)
    expect = json.loads((FIX / 'expect.json').read_text())
    for name, mode in MODES.items():
        home = FIX / name
        work = home / '.ai-wrapped' / str(year)
        print(f'\n{name}')
        chat = [str(home / 'Downloads' / f) for f in ('conversations.json', 'claude-export.zip', 'MyActivity.json')] if name == 'extras-only' else []
        r = subprocess.run([sys.executable, str(SCRIPTS / 'collect_all.py'), '--work', str(work), '--year', str(year), '--no-answers-ok'] + (['--chat'] + chat if chat else []),
                           capture_output=True, text=True, env=env_for(home), timeout=300)
        errs = [l for l in r.stdout.splitlines() if l.strip().startswith('ERR')]
        check('all collectors ran', not errs and r.returncode == 0, errs or r.stderr[-300:])
        S = json.loads((work / 'stats.json').read_text())
        e = expect[name]
        if mode is None:
            check('empty machine says so', S.get('empty') is True)
        else:
            check('mode', S.get('mode') == mode, S.get('mode'))
            by = {t['key']: t['prompts'] for t in S.get('tools', [])}
            for tool in ('claude', 'codex', 'gemini', 'opencode'):
                want, got = e[tool], by.get(tool, 0)
                check(f'{tool} prompts {got}/{want}', abs(got - want) <= max(2, want * 0.02))
            v = (S.get('extras') or {}).get('voice') or {}
            check(f"voice dictations {v.get('dictations', 0)}/{e['voice']}", v.get('dictations', 0) == e['voice'])
            if e['commits']:
                g = (S.get('extras') or {}).get('git') or {}
                check(f"git commits {g.get('commits')}/{e['commits']}, AI {g.get('ai_coauthored')}", g.get('commits') == e['commits'] and 0 < g.get('ai_coauthored', 0) < e['commits'])
            if e.get('grok_sessions'):
                g = next((t for t in S['tools'] if t['key'] == 'grok'), {})
                check(f"grok sessions {g.get('sessions')}/{e['grok_sessions']}", g.get('sessions') == e['grok_sessions'])
            if e.get('chat'):
                got = {k: v['prompts'] for k, v in ((S.get('extras') or {}).get('chat') or {}).items()}
                check(f'chat exports {got} == {e["chat"]}', got == e['chat'])
                check('chat_year card eligible', 'chat_year' in S.get('eligible', []))
            if name in ('solo-codex', 'duel', 'squad'):
                L = (S.get('limits') or {}).get('codex', {})
                check(f"codex limit windows maxed {L.get('5h')}, windows {L.get('5h_windows')}", 0 < L.get('5h', 0) < L.get('5h_windows', 0))
            if name in ('solo-claude', 'duel', 'squad'):
                L = (S.get('limits') or {}).get('claude', {})
                check(f"claude limit windows {L.get('5h')} (one per limit day, not per message)", L.get('5h', 0) == e['claude_limit_days'])
                check(f"images counted {S['totals']['images']}", S['totals']['images'] > 0)
            if name == 'history-only':
                history_checks(work, e, by)
            if mode != 'extras':
                check('streak + busiest computed', S['streak']['days'] > 0 and S['busiest'])
                check('summary.md under 7 KB', (work / 'summary.md').stat().st_size <= 7168, (work / 'summary.md').stat().st_size)
        blob = '\n'.join(p.read_text(errors='ignore') for p in work.rglob('*') if p.is_file())
        check('no canary leaked', not any(c in blob for c in CANARIES), [c for c in CANARIES if c in blob])
        check('rows are private (0600)', all(oct(p.stat().st_mode)[-3:] == '600' for p in (work / 'rows').glob('*.json')))
    print('\ncheck.py (squad)')
    work = FIX / 'squad' / '.ai-wrapped' / str(year)
    S = json.loads((work / 'stats.json').read_text())
    old_style = dict(name='Sam', tone='spicy', lineup=['cover', 'tally', 'projects', 'whew', 'summary'],
                     codenames={'p1': dict(title='Soup Season', hint='a pantry app that became a lifestyle'),
                                **{f'p{i}': dict(title=t, hint='a side project') for i, t in enumerate(['Quiz Night', 'Garden Planner', 'Tide Clock', 'Map Sketcher', 'Note Shelf', 'Bus Times', 'Kite Logger', 'Pixel Pond', 'Rain Gauge', 'Card Sorter', 'Fern Index', 'Loop Pedal', 'Star Chart', 'Word Mill', 'Ink Well'][:len(S['projects'][:16]) - 1], 2)}},
                     archetype=dict(title='Head of Night Shift', line='Late again.', habit='late'),
                     copy=dict(tally=dict(headline=f"{S['totals']['prompts']:,} prompts. Busy year."), whew=dict(headline='Whew.')))
    # a valid 0.1.3 profile: this run's run_id, 8 insights that point into stats.json, a reason for every card left out
    good = dict(json.loads(json.dumps(old_style)), run_id=S['run_id'], pick=old_style['lineup'],
                insights=[dict(fact=f"{S['totals'][k]:,} {k}", data_ref=f'totals.{k}', why='the size of the year')
                          for k in ('prompts', 'typed', 'sessions', 'hours', 'days', 'words_typed', 'images', 'sessions_estimated')],
                dropped={c: 'data too thin' for c in S['eligible'] if c not in old_style['lineup']} | {'wildcards': 'kept it short for the test'})
    answers = dict(version=1, asked=True, why_not=None, name='Sam', sources='all', tone='spicy', real_names=False, art=False,
                   github=False, focus=None, story=None, pick=None, export=None, recorded={})

    def run_check(prof, ans=answers):
        (work / 'profile.json').write_text(json.dumps(prof))
        (work / 'answers.json').unlink(missing_ok=True)
        if ans is not None:
            (work / 'answers.json').write_text(json.dumps(ans))
        r = subprocess.run([sys.executable, str(SCRIPTS / 'check.py'), '--work', str(work)], capture_output=True, text=True,
                           env=dict(os.environ, AIW_NO_NEXT='1'))
        return r.returncode, r.stdout
    rc, out = run_check(good)
    check('good profile passes', rc == 0, out[-300:])
    rc, out = run_check(old_style)
    check('an old-style profile (no run_id, insights, dropped) fails with plain messages',
          rc == 1 and 'run_id is None' in out and 'profile.insights has 0 entries' in out and 'is eligible but not in the lineup' in out, out[-300:])
    for label, mutate, want in [
        ('private folder name in copy', lambda p: p['copy']['whew'].update(headline='Moonbase never shipped.'), 'real project folder'),
        ('unbleeped swear', lambda p: p['copy']['whew'].update(headline='What the shit.'), 'unbleeped swear'),
        ('made-up number', lambda p: p['copy']['whew'].update(headline='98,765 reasons.'), 'not found in stats.json'),
        ('real folder as codename key', lambda p: p['codenames'].update({'moonbase': dict(title='X')}), 'key must be a project id'),
        ('ineligible card', lambda p: p['lineup'].insert(1, 'github'), "card 'github' is not eligible"),
        ('a wall project without a name', lambda p: p['codenames'].pop('p2'), 'codenames missing for p2'),
        ('a lead change the months do not show', lambda p: (p['lineup'].insert(1, 'top_models'), p['copy'].update(top_models=dict(headline='The lead changed in November.'))), 'claims the lead changed'),
        ('bad wildcard ref', lambda p: (p.setdefault('wildcards', []).append(dict(id='w', primitive='big_number', data_ref='nope.x', headline='Hi')),
                                        p['lineup'].insert(1, 'w')), "data_ref 'nope.x' not found"),
        ('stale run_id', lambda p: p.update(run_id='0000000'), 'written for other data'),
        ('too few insights', lambda p: p.update(insights=p['insights'][:3]), 'needs 8+'),
        ('insight ref not in stats', lambda p: p['insights'][0].update(data_ref='totals.nope'), "data_ref 'totals.nope' is not a path"),
        ('eligible card dropped silently', lambda p: p['dropped'].pop(next(c for c in S['eligible'] if c not in p['lineup'])), 'is eligible but not in the lineup'),
        ('26 cards', lambda p: p.update(lineup=['cover'] + ['tally'] * 23 + ['whew', 'summary']), 'max 25'),
    ]:
        bad = json.loads(json.dumps(good)); mutate(bad)
        rc, out = run_check(bad)
        check(f'check.py rejects: {label}', rc == 1 and want in out, out[-200:])
    rc, out = run_check(good, ans=None)
    check('check.py rejects: no answers.json', rc == 1 and 'answers.json is missing' in out, out[-200:])
    rc, out = run_check(good, ans=dict(answers, asked=False))
    check('check.py rejects: kickoff not asked', rc == 1 and 'were not asked' in out, out[-200:])
    rc, out = run_check(good, ans=dict(answers, art=True))
    check('check.py rejects: custom art on, no picture or reason', rc == 1 and 'no picture and no reason for archetype, whew, proj-1' in out, out[-200:])
    rc, out = run_check(dict(good, dropped={k: v for k, v in good['dropped'].items() if k != 'wildcards'}))
    check('no wildcard and no reason: a warning, not an error', rc == 0 and 'no wildcards' in out, out[-200:])
    rc, out = run_check(dict(good, pick=['cover'] + ['tally'] * 19 + ['whew', 'summary']))
    check('a pick over 20: a warning (film runs long)', rc == 0 and 'film runs long' in out, out[-200:])
    bad = json.loads(json.dumps(good)); bad['codenames']['p1']['title'] = next(pj['key'] for pj in S['projects'] if pj['id'] == 'p1').replace('-', ' ').title()
    rc, out = run_check(bad, ans=dict(answers, real_names=True))
    check('real_names: a named project may show its real name', rc == 0, out[-200:])
    rc, out = run_check(bad)
    check('made-up names: the same title is a leak', rc == 1 and 'real project folder' in out, out[-200:])
    (work / 'profile.json').unlink()
    (work / 'answers.json').unlink(missing_ok=True)

    print('\ndiscovery + specs (squad)')
    home = FIX / 'squad'
    e = expect['squad']
    r = subprocess.run([sys.executable, str(SCRIPTS / 'discover.py'), '--json'], capture_output=True, text=True, env=env_for(home), timeout=60)
    found = [c['path'] for c in json.loads(r.stdout or '[]')]
    check(f'discover finds the unknown agent and voice app {found}', '~/.nova' in found and '~/Library/Application Support/EchoVoice' in found)
    check('discover skips messaging apps and bundled tools', not any('Telegram' in f or '.claude' in f or 'superwhisper' in f for f in found))
    specs = work / 'specs'
    specs.mkdir(exist_ok=True)
    (specs / 'nova.json').write_text(json.dumps(dict(tool='nova', label='Nova', kind='agent', format='jsonl', files='~/.nova/sessions/*/*.jsonl',
        match=dict(type='message'), fields=dict(time='ts', role='role', user_role='user', text='content.*.text', cwd='cwd', model='model',
                                                tokens_in='usage.input_tokens', tokens_out='usage.output_tokens'))))
    (specs / 'echo.json').write_text(json.dumps(dict(tool='echo', label='EchoVoice', kind='voice', format='sqlite',
        files='~/Library/Application Support/EchoVoice/echo.sqlite', table='transcriptions',
        fields=dict(time='created_at', words='words', seconds='seconds', app='app'))))
    (specs / 'sneaky.json').write_text(json.dumps(dict(tool='sneaky', label='X', kind='chat', format='sqlite', table='messages',
        files='~/Library/Application Support/Telegram Desktop/chats/messages.sqlite', fields=dict(time='ts', text='text'))))
    r = subprocess.run([sys.executable, str(SCRIPTS / 'collect_all.py'), '--work', str(work), '--year', str(year), '--no-answers-ok'],
                       capture_output=True, text=True, env=env_for(home), timeout=300)
    S = json.loads((work / 'stats.json').read_text())
    by = {t['key']: t for t in S['tools']}
    check(f"spec agent joins the cards: nova {by.get('nova', {}).get('prompts')}/{e['nova']}", by.get('nova', {}).get('prompts') == e['nova'])
    v = (S.get('extras') or {}).get('voice') or {}
    check(f"voice apps merged: {v.get('dictations')}/{e['voice'] + e['echo_voice']} from {v.get('apps')}",
          v.get('dictations') == e['voice'] + e['echo_voice'] and 'EchoVoice' in (v.get('apps') or []))
    check('spec for a messaging app reads nothing', not (S.get('extras') or {}).get('chat'))
    blob = '\n'.join(p.read_text(errors='ignore') for p in work.rglob('*') if p.is_file())
    check('voice text column and messages never read', 'VOICE TEXT CANARY' not in blob and 'MESSAGING CANARY' not in blob)
    shutil.rmtree(specs)
    r = subprocess.run([sys.executable, str(SCRIPTS / 'collect_all.py'), '--work', str(work), '--year', str(year), '--no-answers-ok', '--skip', 'opencode'],
                       capture_output=True, text=True, env=env_for(home), timeout=300)
    keys = [t['key'] for t in json.loads((work / 'stats.json').read_text())['tools']]
    check(f'no stale rows after specs removed and --skip opencode: {keys}', 'nova' not in keys and 'opencode' not in keys)

    print('\napi cost')
    pricing_checks(year)

    print('\nremote detection')
    r = subprocess.run([sys.executable, str(SCRIPTS / 'detect.py'), '--json'], capture_output=True, text=True,
                       env=env_for(FIX / 'solo-claude', SSH_CONNECTION='192.0.2.1 1 192.0.2.2 22'))
    d = json.loads(r.stdout)
    check('ssh -> remote', d['env']['kind'] == 'remote', d['env'])
    r = subprocess.run([sys.executable, str(SCRIPTS / 'detect.py'), '--json'], capture_output=True, text=True, env=env_for(FIX / 'empty'))
    check('empty home -> thin', json.loads(r.stdout)['thin'] is True)
    r = subprocess.run([sys.executable, str(SCRIPTS / 'probe.py'), str(FIX / 'solo-codex' / '.codex' / 'auth.json')], capture_output=True, text=True)
    check('probe refuses auth.json', 'refused' in r.stdout)
    print('\nthe run flow (next.py)')
    flow_checks(year)
    print('\nquestions: few, in the dialog, chat as fallback (next.py)')
    dialog_checks()
    print('\npictures: engines, fallback, checks (gen_art.py)')
    art_checks()
    print(f"\n{'ALL PASS' if not fails else f'{fails} FAILED'}")
    sys.exit(1 if fails else 0)


def flow_checks(year):
    """The steps an agent must not skip: ask first, never reuse an old run, the right host for pictures."""
    home = FIX / 'duel'
    work = home / '.ai-wrapped' / str(year)
    shutil.rmtree(work, ignore_errors=True)
    run = lambda script, *args, env=None: subprocess.run([sys.executable, str(SCRIPTS / script), *args], capture_output=True, text=True,
                                                         env=env or env_for(home), encoding='utf-8', errors='replace')
    r = run('detect.py', '--work', str(work))
    check('detect ends with the kickoff and the ask rule', 'STEP 1/9' in r.stdout and 'ASK NOW' in r.stdout and 'END YOUR TURN' in r.stdout, r.stdout[-300:])
    r = run('collect_all.py', '--work', str(work), '--year', str(year))
    check('collect refuses before the kickoff is answered (exit 3)', r.returncode == 3 and 'STEP 1/9' in r.stdout, r.returncode)
    r = run('next.py', '--work', str(work), '--record', 'kickoff', json.dumps(dict(asked=False, sources='all', tone='spicy', real_names=False, art=True)))
    check('asked:false needs a reason', r.returncode != 0 and 'why_not' in (r.stdout + r.stderr))
    r = run('next.py', '--work', str(work), '--record', 'kickoff', json.dumps(dict(asked=True, sources='all', tone='spicy', real_names=False, art=False)))
    check('a good kickoff moves to step 2', r.returncode == 0 and 'STEP 2/9' in r.stdout, r.stdout[-200:])
    (work / 'profile.json').write_text('{"run_id": "old"}')
    r = run('detect.py', '--work', str(work))
    prev = list(work.glob('previous-*/profile.json'))
    check('a new run moves the old one to previous-*/', bool(prev) and not (work / 'profile.json').exists() and not (work / 'answers.json').exists())
    r = run('next.py', '--work', str(work), '--tweak')
    check('--tweak brings it back', (work / 'profile.json').exists())
    r = run('gen_art.py', '--work', str(work), '--check', '--no-probe', env=env_for(home, CODEX_THREAD_ID='t', CODEX_SANDBOX='seatbelt', CODEX_SANDBOX_NETWORK_DISABLED='1'))
    check('inside Codex: own image tool, never a nested codex exec', 'host: codex' in r.stdout and 'USE rung 1' in r.stdout, r.stdout[:300])
    shutil.rmtree(work, ignore_errors=True)


def rounds_of(text):
    return [json.loads(l.split(' ', 2)[2]) for l in text.splitlines() if l.startswith('ROUND ')]


def shape_ok(rounds):
    """Fits every dialog we know: 1-3 questions a round, 2-3 options, short headers and labels, the recommended first."""
    bad = []
    for r in rounds:
        if not 1 <= len(r) <= 3:
            bad.append(f'{len(r)} questions in a round')
        for x in r:
            o = x['options']
            if len(x['header']) > 12 or not x['question'].strip():
                bad.append('header ' + x['header'])
            if not 2 <= len(o) <= 3 or any(len(y['label']) > 40 or not y['description'].strip() for y in o):
                bad.append('options of ' + x['header'])
            if [y['label'].endswith('(Recommended)') for y in o] != [True] + [False] * (len(o) - 1):
                bad.append('recommended of ' + x['header'])
    return bad


def dialog_checks():
    """Ask once, little: names and the year always, agents only with a real choice; never roast, name, pictures, export."""
    import tempfile
    sys.path.insert(0, str(SCRIPTS))
    import next as nx
    agent = lambda k, mb: dict(key=k, label=k.title(), kind='agent', mb=mb)
    cases = {
        'duel': dict(sources=[agent('claude', 900), agent('codex', 700)], deps=dict(node=True, ffmpeg=True), name='Sam'),
        'squad': dict(sources=[agent('claude', 900), agent('codex', 700), agent('cursor', 20), agent('opencode', 5)],
                      deps=dict(node=True, ffmpeg=False, gh_logged_in=True, codex_chatgpt_login=True, agy_signed_in=True)),
        'thin': dict(sources=[dict(key='chatgpt', label='ChatGPT export', kind='export', mb=3)], deps={}),
        'inside-codex': dict(sources=[agent('codex', 300)], deps=dict(node=True, ffmpeg=True), host='codex', name='Ana'),
    }
    for name, D in cases.items():
        qs, intro, defaults = nx.kickoff_text(D)
        text = '\n'.join(nx.ask_block(qs, intro, 'x'))
        rounds = rounds_of(text)
        heads = [x['header'] for r in rounds for x in r]
        check(f'{name}: dialog rounds fit every dialog', rounds and not shape_ok(rounds), shape_ok(rounds))
        want = (['Agents'] if name == 'squad' else []) + ['Projects', 'Your year']
        check(f'{name}: asks only {want}', heads == want, heads)
        check(f'{name}: chat fallback and END YOUR TURN', 'CHAT version' in text and 'END YOUR TURN' in text and '  2. ' in text)
        check(f'{name}: the picks are said, not asked', 'spicy roast' in intro and 'cover name ' + (D.get('name') or 'You') in intro
              and ('ffmpeg' in intro) == (name == 'squad'), intro)
        rec = dict(defaults)
        for x in qs:
            rec.update(x['options'][0]['set'])
        check(f'{name}: the recommended answers are the defaults', rec == defaults, set(rec.items()) ^ set(defaults.items()) if False else '')
        tmp = Path(tempfile.mkdtemp(prefix='aiw-ask-'))
        (tmp / 'detect.json').write_text(json.dumps(D))
        r = subprocess.run([sys.executable, str(SCRIPTS / 'next.py'), '--work', str(tmp), '--record', 'kickoff', json.dumps(defaults)],
                           capture_output=True, text=True, env=dict(os.environ, AIW_NO_NEXT='1'))
        A = json.loads((tmp / 'answers.json').read_text()) if (tmp / 'answers.json').exists() else {}
        check(f'{name}: the picks record, story is skip, no export yet', r.returncode == 0 and A.get('story') == 'skip'
              and A.get('export') is None and A.get('tone') == 'spicy', r.stdout[-200:] + r.stderr[-200:])
        shutil.rmtree(tmp, ignore_errors=True)
    import detect
    for cands, login, want in [
        ([('account', 'Ravi Mehta'), ('git', 'technonium')], 'ravi', ('Ravi', 'account')),
        ([('account', 'ravi'), ('git', 'Ravi Mehta')], 'ravi', ('Ravi', 'git')),
        ([('account', ''), ('git', 'technonium'), ('npm', 'Sam Lee <their email>')], 'sam', ('Sam', 'npm')),
        ([('account', 'Priya')], 'pk', ('Priya', 'account')),
        ([('account', 'dev'), ('git', 'dev123'), ('hg', 'dev@localhost')], 'dev', (None, None)),
        ([('account', "mary-jane o'neil")], 'mj', ('Mary-jane', 'account')),
    ]:
        check(f'name from {[c[0] for c in cands]} -> {want[0]}', detect.pick_name(cands, login) == want, detect.pick_name(cands, login))
    # the pick: list in chat, one dialog question, every set valid
    tmp = Path(tempfile.mkdtemp(prefix='aiw-pick-'))
    lineup = ['cover', 'tally', 'arc', 'night', 'swears', 'whew', 'summary']
    P = dict(lineup=lineup, pick=['cover', 'tally', 'night', 'whew', 'summary'])
    (tmp / 'profile.json').write_text(json.dumps(P))
    (tmp / 'answers.json').write_text(json.dumps(dict(asked=True)))
    f = dict(A={}, D={}, S={}, P=P, preview_ready=True, stale_pick=False)
    text = '\n'.join(nx.block(tmp, 7, False, f))
    rounds = rounds_of(text)
    check('pick: one dialog question, the list stays in chat', len(rounds) == 1 and len(rounds[0]) == 1 and not shape_ok(rounds)
          and ' 1* cover' in text.replace('  ', ' '), shape_ok(rounds))
    for line in text.splitlines():
        if '"pick": [' in line and '→' in line:
            v = json.loads(line.split('→', 1)[1])['pick']
            r = subprocess.run([sys.executable, str(SCRIPTS / 'next.py'), '--work', str(tmp), '--record', 'pick', json.dumps(v)],
                               capture_output=True, text=True, env=dict(os.environ, AIW_NO_NEXT='1'))
            check(f'pick: "{line.split(chr(34))[1]}" records', r.returncode == 0, r.stdout[-200:])
    for n in (4, 8):
        f = dict(A={}, D={}, S={}, P=P, deck_ready=True)
        b = '\n'.join(nx.block(tmp, n, False, f))
        check(f'step {n} asks nothing', 'ASK NOW' not in b and 'No question here' in b, b[-200:])
    shutil.rmtree(tmp, ignore_errors=True)


def art_checks():
    """Pictures: Codex first, Antigravity takes over when Codex fails; every file checked; one house prompt; stock in greys."""
    import tempfile
    sys.path.insert(0, str(SCRIPTS))
    import gen_art
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import fake_engines
    tmp = Path(tempfile.mkdtemp(prefix='aiw-art-test-'))
    try:
        home, work, bin_ = tmp / 'home', tmp / 'work', tmp / 'bin'
        for d in (home, work, bin_):
            d.mkdir()
        fake_engines.install(bin_)
        (work / 'stats.json').write_text(json.dumps({'projects': [], 'year': 2026}))
        (work / 'answers.json').write_text(json.dumps({'asked': True, 'art': True, 'stock': False, 'engines': ['codex', 'agy']}))
        jobs = [{'key': k, 'from': None, 'brief': b} for k, b in (('proj-1', 'a paper boat'), ('proj-2', 'a desk lamp at dawn'),
                                                                   ('proj-3', 'a cast-iron pan'))]
        (work / 'jobs.json').write_text(json.dumps(jobs))
        env = env_for(home, PATH=str(bin_) + os.pathsep + os.environ.get('PATH', ''), AIW_NO_NEXT='1')
        for k in ('CODEX_THREAD_ID', 'CODEX_SANDBOX', 'ANTIGRAVITY_AGENT', 'ANTIGRAVITY_CONVERSATION_ID', 'CLAUDECODE'):
            env.pop(k, None)
        g = lambda *a: subprocess.run([sys.executable, str(SCRIPTS / 'gen_art.py'), *a], capture_output=True, text=True, env=env,
                                      encoding='utf-8', errors='replace')
        r = g('--work', str(work), '--check', '--json')
        L = json.loads(r.stdout)
        check('--check: Codex then Antigravity, no test picture spent', L['engines'] == ['codex', 'agy'] and L['use'] == 'codex-cli'
              and not (work / 'art' / 'probe.json').exists(), L.get('engines'))
        r = g(str(work / 'jobs.json'), '--work', str(work), '--timeout', '30')
        man = json.loads((work / 'art' / 'manifest.json').read_text())
        check('Codex fails, Antigravity draws every picture', r.returncode == 0 and all(man[j['key']]['method'] == 'antigravity-cli' for j in jobs),
              r.stderr[-400:])
        check('Codex is dropped after two failures', 'Codex failed twice' in r.stderr and r.stderr.count('✗ Codex') == 2, r.stderr[-400:])
        (work / 'answers.json').write_text(json.dumps({'asked': True, 'art': True, 'stock': False, 'engines': ['codex']}))
        r = g(str(work / 'jobs.json'), '--work', str(work), '--timeout', '30')
        check('only Codex allowed: no Antigravity, FAILED lines', r.returncode == 1 and 'FAILED: proj-1' in r.stderr and 'Antigravity' not in r.stderr)
        small = tmp / 'small.png'
        subprocess.run([sys.executable, '-c', fake_engines.FAKE_PNG + f'png({str(small)!r}, 256, 256)'], check=True)
        r = g('--work', str(work), '--record', 'whew', '--file', str(small), '--method', 'host-tool')
        check('a 256 px picture is refused', r.returncode != 0 and 'too small' in (r.stdout + r.stderr))
        r = g('--work', str(work), '--looked', 'proj-1,proj-2')
        man = json.loads((work / 'art' / 'manifest.json').read_text())
        check('--looked marks pictures checked', r.returncode == 0 and man['proj-1'].get('checked') and not man['proj-3'].get('checked'))
        md = (SCRIPTS.parent / 'references' / 'art.md').read_text(encoding='utf-8')
        check('art.md quotes the house prompt exactly', '> ' + gen_art.FRAMES['dreamlike'] + '\n' in md)
        svg = gen_art.gradient_svg(b'x', 'image/png', {})
        check('stock photos come out in greys (the deck maps colour once)', 'tableValues' not in svg and 'feTurbulence' in svg)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def history_checks(work, e, by):
    """The fallback readers: exact prompt counts per tool, every session once, history prompts only where no log was read."""
    rows = {t: json.loads((work / 'rows' / f'{t}.json').read_text()) for t in e['wanted_sessions']}
    for tool, want in e['wanted_sessions'].items():
        R = rows[tool]
        n = sum(want.values())
        check(f'{tool} prompts exactly {by.get(tool, 0)}/{n} (stats) and {len(R["prompts"])}/{n} (rows)', by.get(tool, 0) == n == len(R['prompts']))
        ids = [s['s'] for s in R['sessions']]
        check(f'{tool} sessions counted once: {len(ids)} rows, {len(set(ids))} distinct', len(ids) == len(set(ids)) == e['sessions'][tool])
        got = {s: sum(1 for p in R['prompts'] if p['s'] == s) for s in set(ids) | {p['s'] for p in R['prompts']}}
        check(f'{tool} prompts per session {got}', got == want, want)
    for tool, n in e['history_prompts'].items():
        R = rows[tool]
        hist = [p for p in R['prompts'] if p.get('hist')]
        logged = {s for s, k in e['wanted_sessions'][tool].items() if s.startswith(('cl-tx', 'cx-plain', 'cx-gz'))}
        check(f"{tool} history prompts {len(hist)}/{n}, none for sessions with a log", len(hist) == n == (R['extra'] or {}).get('history_prompts')
              and not any(p['s'] in logged for p in hist))
    G = json.loads((work / 'rows' / 'gemini.json').read_text())
    check('gemini logs.json prompts tagged hist', sum(1 for p in G['prompts'] if p.get('hist')) == e['wanted_sessions']['gemini']['gm-log1'] + e['wanted_sessions']['gemini']['gm-log2'])
    O = rows['opencode']
    check(f"opencode JSON storage: synthetic parts left out ({sum(p['w'] for p in O['prompts'])}/{e['opencode_words']} words), "
          f"cost ${O['extra'].get('cost_usd')}, one sub-agent session",
          sum(p['w'] for p in O['prompts']) == e['opencode_words'] and abs(O['extra'].get('cost_usd', 0) - e['opencode_cost']) < 1e-9
          and [s['sub'] for s in sorted(O['sessions'], key=lambda s: s['s'])] == [1, 0] and sum(O['usage'][d][m][1] for d in O['usage'] for m in O['usage'][d]) == 300)


def pricing_checks(year):
    """The bill, worked by hand from assets/prices.json, then the collectors' tags on real-shaped logs."""
    sys.path.insert(0, str(SCRIPTS))
    from pricing import money_round, price_year
    work = FIX / 'pricing-work'
    work.mkdir(exist_ok=True)
    (work / 'prices.local.json').write_text(json.dumps({'models': {'codex-auto-review': {'alias': 'gpt-6.1-sol', 'source': 'test'}}}))
    d = f'{year}-03-01'
    usage = {
        'claude': {d: {
            'claude-opus-5-5': [1000, 2000, 1_000_000, 100_000, 40_000, 3],  # 4 in, 5 / 8 writes, 0.2 read, 20 out, 3 searches
            'claude-opus-5-5|fast': [0, 1000, 0, 0, 0, 0],                   # fast output: 40
            'claude-haiku-5-5|>100k': [0, 1_000_000, 0, 0, 0, 0],             # long output: 2.50
            'claude-opus-4-9': [1_000_000, 0, 0, 0, 0, 0],                    # another version: unpriced, never opus 4
        }},
        'codex': {d: {
            'gpt-5.5|>272k': [1_000_000, 0, 2_000_000, 0, 0, 0],              # long: 10 in, 1 cached
            'gpt-5.1-codex': [1_000_000, 1_000_000, 0, 0, 0, 0],              # family gpt-5.1: 1.25 + 10
            '?': [1_000_000, 0, 0, 0, 0, 0],                                  # tool default: gpt-5.5 at 5
            'codex-auto-review': [1_000_000, 0, 0, 0, 0, 0],                  # alias gpt-6.1-sol: 2
            'ollama/qwen3': [1_000_000, 1_000_000, 0, 0, 0, 0],               # local: free
            'gpt-5.5|unsplit': [5_000_000, 0, 0, 0, 0, 0],                    # a thread total: never priced
        }},
    }
    c = price_year(usage, labels={'claude': 'Claude', 'codex': 'Codex', 'cursor': 'Cursor'},
                   prompts_by_tool={'claude': 10, 'codex': 10, 'cursor': 5}, subscription=True, work=work)
    opus = (1000 * 4 + 60_000 * 5 + 40_000 * 8 + 1_000_000 * 0.2 + 2000 * 20) / 1e6 + 3 * 10 / 1000
    want = opus + 0.04 + 2.5 + 12 + 11.25 + 5 + 2
    want_nc = (1000 + 100_000 + 1_000_000) * 4 / 1e6 + 0.04 + 0.03 + 0.04 + 2.5 + 30 + 11.25 + 5 + 2
    check(f"total by hand: ${c['total']} == ${want:.2f}", abs(c['total'] - want) < 0.01)
    check(f"without caching by hand: ${c['without_cache']} == ${want_nc:.2f}", abs(c['without_cache'] - want_nc) < 0.01)
    how = {m['model']: (m['how'], m['priced_as']) for m in c['by_model']}
    check('family, tool default, alias, free resolved',
          how.get('gpt-5.1-codex') == ('family', 'gpt-5.1') and how.get('?') == ('tool default', 'gpt-5.5')
          and how.get('codex-auto-review') == ('alias', 'gpt-6.1-sol') and how.get('ollama/qwen3', ('',))[0] == 'free', how)
    check('another version stays unpriced', list(c['unpriced_models']) == ['claude-opus-4-9'], c['unpriced_models'])
    check('unsplit totals never priced', c['unsplit_tokens'] == 5_000_000)
    check('tools without token logs make it "at least"', c['not_counted'] == ['Cursor'] and c['at_least'] is True, c['not_counted'])
    check('web searches counted', c['web_searches'] == 3 and abs(c['web_usd'] - 0.03) < 1e-9)
    check('card rounding', (money_round(412.6), money_round(4316.27), money_round(312_700)) == (413, 4320, 313_000))
    shutil.rmtree(work)
    # the collectors tag what the price depends on
    rows = FIX / 'duel' / '.ai-wrapped' / str(year) / 'rows'
    cu = json.loads((rows / 'claude.json').read_text())['usage']
    xu = json.loads((rows / 'codex.json').read_text())['usage']
    ck = [k for mm in cu.values() for k in mm]
    check('Claude rows carry fast mode, 1-hour writes and web searches',
          any('|fast' in k for k in ck) and sum(v[4] for mm in cu.values() for v in mm.values()) > 0
          and sum(v[5] for mm in cu.values() for v in mm.values()) > 0)
    check('Codex long prompts tagged >272k', any('|>272k' in k for mm in xu.values() for k in mm))
    S = json.loads((FIX / 'duel' / '.ai-wrapped' / str(year) / 'stats.json').read_text())
    check(f"duel deck priced: ${S['cost']['total']}, api_cost eligible", S['cost']['total'] > 20 and 'api_cost' in S['eligible'], S['skipped'].get('api_cost'))


if __name__ == '__main__':
    main()
