#!/usr/bin/env python3
"""What AI history is on this machine, and where are we running? Metadata only: names, counts, sizes, dates.

    python3 detect.py [--work WORK] [--keep] [--json]

Prints a table, writes WORK/detect.json (same data as --json) and ends with the KICKOFF questions (next.py).
A new run starts clean: if WORK holds an earlier run (profile.json or answers.json), its files, out/ and art/ are MOVED
to WORK/previous-<date>/ (never deleted; `next.py --tweak` brings them back). --keep skips that.
--json prints the data and writes nothing. Exit code 0 always. Never opens file contents.
"""
import argparse
import datetime
import glob
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from lib import CODE_DIRS, HOME, can_read_zst, sys_path  # noqa: E402
from next import archive, emit  # noqa: E402

APPSUP = HOME / 'Library' / 'Application Support'
CL = Path(os.environ['CLAUDE_CONFIG_DIR']) if os.environ.get('CLAUDE_CONFIG_DIR') else HOME / '.claude'
CX = Path(os.environ.get('CODEX_HOME') or HOME / '.codex')
GM = Path(os.environ.get('GEMINI_CLI_HOME') or HOME) / '.gemini'
XDG = Path(os.environ.get('XDG_DATA_HOME') or HOME / '.local' / 'share')

# collector, label, kind, globs
SOURCES = [
    ('claude', 'Claude Code', 'agent', [str(CL / 'projects' / '*' / '*.jsonl'), str(HOME / '.config' / 'claude' / 'projects' / '*' / '*.jsonl'),
                                         str(APPSUP / 'Claude' / 'claude-code-sessions' / '**' / '*.json')]),
    ('codex', 'Codex', 'agent', [str(CX / 'sessions' / '*' / '*' / '*' / 'rollout-*'), str(CX / 'archived_sessions' / '**' / 'rollout-*'), str(CX / 'state_*.sqlite')]),
    ('gemini_cli', 'Gemini CLI', 'agent', [str(GM / 'tmp' / '*' / 'chats' / 'session-*')]),
    ('antigravity', 'Antigravity', 'agent', [str(HOME / '.gemini' / d / 'conversation_summaries.db') for d in ('antigravity', 'antigravity-cli', 'antigravity-ide')]),
    ('opencode', 'OpenCode', 'agent', [str(XDG / 'opencode' / 'opencode.db')]),
    ('kilo', 'Kilo', 'agent', [str(XDG / 'kilo' / 'kilo.db')]),
    ('cursor', 'Cursor', 'agent', [str(APPSUP / 'Cursor' / 'User' / 'globalStorage' / 'state.vscdb'), str(HOME / '.config' / 'Cursor' / 'User' / 'globalStorage' / 'state.vscdb'),
                                   str(HOME / '.cursor' / 'projects' / '*' / 'agent-transcripts' / '**' / '*.jsonl')]),
    ('grok', 'Grok Build', 'agent', [str(Path(os.environ.get('GROK_HOME') or HOME / '.grok') / 'sessions' / '*' / '*' / 'summary.json')]),
    ('voice', 'Voice dictation', 'extra', [str(APPSUP / 'superwhisper' / 'database' / 'superwhisper.sqlite'), str(APPSUP / 'Wispr Flow' / 'flow.sqlite'),
                                           str(HOME / 'superwhisper' / 'recordings' / '*' / 'meta.json')]),
    ('local_models', 'Local models', 'extra', [str(HOME / '.ollama' / 'models' / 'manifests' / '**' / '*'), str(HOME / '.lmstudio' / 'models' / '**' / '*.gguf'),
                                               str(HOME / '.cache' / 'huggingface' / 'hub' / '**' / '*.gguf')]),
]
# known but not collected by a bundled script: the agent may write a small collector (see references/sources.md)
LONG_TAIL = [
    ('GitHub Copilot CLI', [str(HOME / '.copilot' / 'session-state' / '*' / 'events.jsonl')]),
    # editor-extension agents (Cline, Roo, Kilo, Continue, Copilot Chat) in any VS Code-family editor: discover.py
    ('Goose', [str(XDG / 'goose' / 'sessions' / 'sessions.db')]),
    ('Qwen Code', [str(Path(os.environ.get('QWEN_HOME') or HOME / '.qwen') / d) for d in ('projects/*/chats/*.jsonl', 'tmp/*/chats/session-*.json')]),
    ('Kimi CLI', [str(HOME / '.kimi' / 'sessions' / '*' / '*' / 'context.jsonl'), str(HOME / '.kimi-code' / 'sessions' / '**' / 'wire.jsonl')]),
    ('Amp', [str(Path(os.environ.get('AMP_DATA_DIR') or XDG / 'amp') / 'threads' / '*.json')]),
    ('Hermes', [str(HOME / '.hermes' / 'state.db')]),
    ('OpenClaw', [str(HOME / '.openclaw' / 'agents' / '*')]),
    ('Kiro', [str(HOME / '.kiro' / 'sessions' / '**' / '*')]),
    ('Factory Droid', [str(HOME / '.factory' / 'sessions' / '**' / '*.jsonl')]),
    ('Zed AI', [str(APPSUP / 'Zed' / 'threads' / 'threads.db')]),
    ('Continue', [str(HOME / '.continue' / 'sessions' / '*.json')]),
    ('Aider', [str(HOME / d / '*' / '.aider.chat.history.md') for d in CODE_DIRS]),  # code folders only: ~/Documents etc. raise macOS prompts
    ('Ollama app chats', [str(APPSUP / 'Ollama' / 'db.sqlite')]),
]


def stat_files(globs, cap=20000):
    files = []
    for g in globs:
        for f in glob.iglob(g, recursive=True):
            if os.path.isfile(f):
                files.append(f)
                if len(files) >= cap:
                    break
    if not files:
        return None
    mt = []
    size = 0
    for f in files:
        try:
            s = os.stat(f)
            mt.append(s.st_mtime); size += s.st_size
        except OSError:
            pass
    day = lambda t: datetime.datetime.fromtimestamp(t).strftime('%Y-%m-%d')
    return dict(files=len(files), mb=round(size / 1e6), oldest=day(min(mt)) if mt else None, newest=day(max(mt)) if mt else None)


def run(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired):
        return None, ''


def environment():
    sig = []
    if os.environ.get('SSH_CONNECTION') or os.environ.get('SSH_TTY'):
        sig.append('ssh')
    if os.path.exists('/.dockerenv') or os.environ.get('container'):
        sig.append('container')
    if os.environ.get('CLAUDE_CODE_REMOTE') == 'true':
        sig.append('claude-code-web')
    if os.environ.get('CODESPACES') or os.environ.get('GITPOD_WORKSPACE_ID'):
        sig.append('cloud-ide')
    if os.environ.get('CODEX_SANDBOX'):
        sig.append('codex-sandbox')
    kind = 'local' if not sig else ('cloud' if {'claude-code-web', 'cloud-ide'} & set(sig) else 'remote')
    return dict(kind=kind, signals=sig, os=platform.system(), host_is_mac=sys.platform == 'darwin')


def playwright_resolves():
    """Does the Playwright package resolve the way render.mjs looks for it (WORK, the skill, NODE_PATH, npm root -g)?
    Never installs anything. None when node is missing."""
    node = shutil.which('node')
    if not node:
        return None
    today = datetime.date.today()
    bases = [str(HOME / '.ai-wrapped' / str(today.year - (today.month == 1))), str(HERE.parent), str(HERE), str(HOME / '.ai-wrapped' / 'skill')] + [p for p in os.environ.get('NODE_PATH', '').split(os.pathsep) if p]
    if shutil.which('npm'):
        rc, out = run([shutil.which('npm'), 'root', '-g'], timeout=20)
        if rc == 0 and out:
            bases.append(out.splitlines()[-1].strip())
    js = ("const {createRequire} = require('module'), {join} = require('path');"
          "for (const b of process.argv.slice(1)) for (const n of ['playwright', 'playwright-core'])"
          " { try { createRequire(join(b, 'noop.js')).resolve(n, {paths: [b]}); console.log('yes'); process.exit(0); } catch (e) {} }")
    rc, out = run([node, '-e', js] + bases, timeout=20)
    return rc == 0 and 'yes' in out


def host():
    """Which agent is running us, from its environment variables. Best effort."""
    e = os.environ
    if e.get('CODEX_THREAD_ID') or e.get('CODEX_SANDBOX'):
        return 'codex'
    if e.get('ANTIGRAVITY_AGENT') or e.get('ANTIGRAVITY_CONVERSATION_ID'):
        return 'antigravity'
    if e.get('CLAUDECODE') == '1':
        return 'claude-code'
    if e.get('GEMINI_CLI') == '1':
        return 'gemini'
    if e.get('CURSOR_TRACE_ID') or e.get('CURSOR_AGENT'):
        return 'cursor'
    if e.get('OPENCODE') == '1':
        return 'opencode'
    return 'unknown'


def name_candidates():
    """Where a person's name sits on this machine, read locally, no network, no credential files: the login account's
    full name, then the name in git, Mercurial, Jujutsu and npm settings. [(source, text)], best source first."""
    if os.environ.get('AIW_NAME') is not None:  # tests and evals pin it, so a fixture never shows the real account name
        return [('pinned', os.environ['AIW_NAME'])]
    out = []
    if sys.platform == 'darwin':
        rc, txt = run(['id', '-F'])
        out.append(('account', txt if rc == 0 else ''))
    elif os.name == 'nt':
        user = os.environ.get('USERNAME') or ''
        ps = shutil.which('powershell') or shutil.which('pwsh')
        rc, txt = run([ps, '-NoProfile', '-Command', '(Get-LocalUser -Name $env:USERNAME).FullName']) if ps else (None, '')
        if rc != 0 or not txt.strip():
            rc, txt = run(['net', 'user', user]) if user else (None, '')
            txt = next((l.split(None, 2)[-1] for l in txt.splitlines() if l.lower().startswith('full name')), '') if rc == 0 else ''
        out.append(('account', txt))
    else:
        try:
            import pwd
            out.append(('account', pwd.getpwuid(os.getuid()).pw_gecos.split(',')[0]))
        except (ImportError, KeyError, OSError):
            pass
    for src, cmd in (('git', ['git', 'config', '--global', 'user.name']), ('hg', ['hg', 'config', 'ui.username']),
                     ('jj', ['jj', 'config', 'get', 'user.name']), ('npm', ['npm', 'config', 'get', 'init-author-name'])):
        if shutil.which(cmd[0]):
            rc, txt = run([shutil.which(cmd[0])] + cmd[1:], timeout=5)
            out.append((src, txt if rc == 0 else ''))
    return out


def pick_name(cands, login=''):
    """(first name, source) or (None, None). A full name (two words or more) wins over a single word; a single word
    counts only from the account and only when it is not just the login name. Emails, handles and digits never count."""
    def words(t):
        t = (t or '').split('<')[0].strip()  # "Sam Lee <their email>"
        w = t.split()
        ok = w and '@' not in t and all(x.replace('-', '').replace("'", '').replace('.', '').isalpha() for x in w)
        return w if ok and 1 < len(w[0]) < 20 else []
    cap = lambda w: w[:1].upper() + w[1:]
    for src, t in cands:
        w = words(t)
        if len(w) >= 2 or (w and src == 'pinned'):
            return cap(w[0]), src
    for src, t in cands:
        w = words(t)
        if src == 'account' and len(w) == 1 and w[0].lower() != (login or '').lower():
            return cap(w[0]), src
    return None, None


def first_name():
    import getpass
    try:
        login = getpass.getuser()
    except (KeyError, OSError, ImportError):
        login = ''
    return pick_name(name_candidates(), login)

def deps():
    d = dict(python=platform.python_version(), zstd=can_read_zst(), node=bool(shutil.which('node')), ffmpeg=bool(shutil.which('ffmpeg')),
             git=bool(shutil.which('git')), gh=bool(shutil.which('gh')), codex=bool(shutil.which('codex')))
    d['chrome'] = any(p.exists() for p in [sys_path(x) for x in ('/Applications/Google Chrome.app', '/Applications/Microsoft Edge.app', '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/microsoft-edge')]
                      + [Path(os.path.expandvars(x)) for x in (r'$PROGRAMFILES/Google/Chrome/Application/chrome.exe', r'${PROGRAMFILES(X86)}/Microsoft/Edge/Application/msedge.exe', r'$PROGRAMFILES/Microsoft/Edge/Application/msedge.exe')])
    pbp = os.environ.get('PLAYWRIGHT_BROWSERS_PATH')
    d['playwright_browsers'] = any(Path(p).exists() for p in [HOME / 'Library' / 'Caches' / 'ms-playwright', HOME / '.cache' / 'ms-playwright',
                                                              Path(os.environ.get('LOCALAPPDATA') or HOME) / 'ms-playwright']
                                   + ([Path(pbp)] if pbp and pbp != '0' else []))  # '0': inside the package, unknown here
    d['playwright'] = playwright_resolves()  # the video render (render.mjs) needs this package and one browser below
    d['render_browser'] = 'chrome' if d['chrome'] else 'chromium' if d['playwright_browsers'] else None
    if d['gh']:
        # `gh auth status` asks GitHub's API, and nothing goes online before a yes: only check that gh has a login file
        cfg = Path(os.environ.get('GH_CONFIG_DIR') or (Path(os.environ['APPDATA']) / 'GitHub CLI' if os.name == 'nt' and os.environ.get('APPDATA')
                                                         else Path(os.environ.get('XDG_CONFIG_HOME') or HOME / '.config') / 'gh'))
        d['gh_logged_in'] = bool(os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')) or (cfg / 'hosts.yml').is_file()
    # a drawing CLI other than Codex, best effort and metadata only: Gemini CLI with the nanobanana extension
    d['image_cli'] = 'gemini-nanobanana' if shutil.which('gemini') and glob.glob(str(GM / 'extensions' / '*nano*banana*')) else None
    if d['codex']:
        rc, out = run([shutil.which('codex'), 'login', 'status'])
        d['codex_chatgpt_login'] = rc == 0 and 'chatgpt' in out.lower()
    # Antigravity CLI: `agy usage` prints quota lines only when signed in (no token file is read)
    d['agy'] = bool(shutil.which('agy'))
    if d['agy']:
        rc, out = run([shutil.which('agy'), 'usage'], timeout=30)
        d['agy_signed_in'] = rc == 0 and '%' in out
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work')
    ap.add_argument('--json', action='store_true', help='print the data as JSON and write nothing')
    ap.add_argument('--keep', action='store_true', help="don't move an earlier run aside")
    a = ap.parse_args()
    year = datetime.date.today().year if datetime.date.today().month > 1 else datetime.date.today().year - 1
    res = dict(sources=[], long_tail=[], env=environment(), host=host(), deps=deps(), year=year)
    res['name'], res['name_from'] = first_name()
    for key, label, kind, globs in SOURCES:
        s = stat_files(globs)
        if s:
            res['sources'].append(dict(key=key, label=label, kind=kind, **s))
    for label, globs in LONG_TAIL:
        s = stat_files(globs, cap=2000)
        if s:
            res['long_tail'].append(dict(label=label, **s))
    agents = [s for s in res['sources'] if s['kind'] == 'agent']
    res['thin'] = not agents or all((s['files'] < 5) for s in agents)
    if a.json:
        print(json.dumps(res, indent=1))
        return
    work = Path(a.work).expanduser() if a.work else HOME / '.ai-wrapped' / str(year)
    moved = None
    if not a.keep and ((work / 'profile.json').exists() or (work / 'answers.json').exists()):
        moved = archive(work)
    work.mkdir(parents=True, exist_ok=True)
    os.chmod(work.parent, 0o700) if work.parent.name == '.ai-wrapped' else None
    os.chmod(work, 0o700)
    (work / 'detect.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    if moved:
        print(f"An earlier run was here: moved it to {moved.name}/ (nothing deleted). This is a fresh start.\n")
    print(f"Environment: {res['env']['kind']} ({res['env']['os']}){' — ' + ', '.join(res['env']['signals']) if res['env']['signals'] else ''}")
    print(f"host: {res['host']}")
    print(f"Year: {res['year']}\n")
    print(f"{'source':<18}{'files':>8}{'MB':>8}  {'oldest':<11} {'newest':<11}")
    for s in res['sources']:
        print(f"{s['label']:<18}{s['files']:>8}{s['mb']:>8}  {s['oldest'] or '':<11} {s['newest'] or '':<11}")
    if res['long_tail']:
        print('\nAlso found (no bundled collector yet): ' + ', '.join(s['label'] for s in res['long_tail']))
    print('\nTools: ' + ', '.join(f'{k}={v}' for k, v in res['deps'].items()))
    d = res['deps']
    print(f"Video render: Playwright {'found' if d['playwright'] else 'not found' if d['playwright'] is False else 'n/a (no node)'}, "
          f"browser {dict(chrome='Chrome or Edge', chromium='Playwright Chromium').get(d['render_browser'], 'none')}")
    if res['thin']:
        none = not any(x.get('files') for x in res.get('sources') or []) if isinstance(res.get('sources'), list) else False
        print('\n' + ('No AI history found here.' if none else 'Very little AI history here.')
              + ' If you use your agents on another machine, run this there (see references/remote.md).')
    emit(work, 'detect')


if __name__ == '__main__':
    main()
