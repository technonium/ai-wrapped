"""Shared helpers for AI Wrapped collectors. Stdlib only, Python 3.9+.

Privacy contract (every collector follows it):
- Read-only. SQLite is opened with mode=ro and queried by explicit column names.
- Credential-looking files are never opened (see DENY).
- Prompt text never leaves this process. A prompt becomes a feature record: counts, a short
  content-word list (for top words / topics), and a "hit" (only for prompts of 3 words or fewer).
"""
import datetime
import functools
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import unicodedata
from pathlib import Path

HOME = Path.home()
# folders people keep code in (not ~/Documents or ~/Desktop: reading those raises macOS privacy prompts)
CODE_DIRS = ('Projects', 'projects', 'Code', 'code', 'dev', 'Developer', 'src', 'repos', 'git', 'GitHub', 'work', 'workspace', 'Sites')
IDLE = 15 * 60          # gaps longer than this end an active stretch
PASTE_WORDS = 400       # longer than this is a pasted log/doc, not typing

DENY = re.compile(r'(^|/)(auth\.json|\.?credentials?(\.json)?|oauth_creds\.json|google_accounts\.json|\.env(\.[^/]*)?|config\.toml|'
                  r'\.netrc|\.npmrc|\.pypirc|\.git-credentials|hosts\.yml|[^/]*_history|'
                  r'[^/]*(token|secret|cookie|keychain|password|apikey|api_key)[^/]*|[^/]*\.pem|[^/]*\.key)$', re.I)
DENY_DIRS = ('/.codex/accounts', '/.codex/private', '/.ssh', '/Keychains', '/.gnupg', '/.aws', '/.docker', '/.kube', '/.config/gh')
# Stores this skill never reads, whatever a spec says: messaging, mail, browsers, password managers, personal media.
APP_DENY = re.compile(r'(^|[^a-z])(slack|whatsapp|telegram(?:desktop)?|signal|discord|messages|imessage|mail|outlook|thunderbird|spark|superhuman|'
                      r'google[- ]?chrome|chromium|firefox|mozilla|safari|brave(?:software)?|microsoft[- ]?edge|arc|vivaldi|opera|1password|bitwarden|keychains?|'
                      r'lastpass|dashlane|icloud|mobilesync|photos|contacts|calendar|address ?book|zoom|teams|skype|facetime|wechat|'
                      r'viber|messenger|instagram|facebook|steam|spotify|trash|atuin|dino)([^a-z]|$)', re.I)


def denied(path):
    """True for credential-looking files. Checks the path as given and where it really points (a symlink can't dodge it)."""
    for p in {str(path), os.path.realpath(path)}:
        p = p.replace('\\', '/')
        if DENY.search(p) or any(d in p for d in DENY_DIRS):
            return True
    return False


def read_text(path):
    """Every collector opens text files through this: credential-looking files are refused."""
    if denied(path):
        raise PermissionError(f'refusing to read {Path(path).name}')
    return open(path, encoding='utf-8', errors='ignore')


def sys_path(p):
    """An absolute system path (/Applications/..., /usr/share/...) under $AIW_SYSROOT (default /), so tests can fake the system."""
    return Path(os.environ.get('AIW_SYSROOT') or '/') / str(p).lstrip('/')


WORDS = None


def words():
    """Lowercase English words: the system dictionary when there is one, else the list shipped in assets/words.txt."""
    global WORDS
    if WORDS is None:
        WORDS = set()
        for f in [sys_path('/usr/share/dict/words'), sys_path('/usr/dict/words'), Path(__file__).resolve().parent.parent / 'assets' / 'words.txt']:
            if f.exists():
                WORDS = {w.strip().lower() for w in open(f, encoding='utf-8', errors='ignore')}
                break
    return WORDS


def ro(db):
    """Read-only SQLite connection. Falls back to immutable for WAL databases without -shm access."""
    if denied(db):
        raise PermissionError('refusing to open credential store')
    uri = Path(db).resolve().as_uri()
    try:
        c = sqlite3.connect(uri + '?mode=ro', uri=True)
        c.execute('select 1 from sqlite_master limit 1')
        return c
    except sqlite3.Error:
        return sqlite3.connect(uri + '?immutable=1', uri=True)


def columns(con, table):
    return [r[1] for r in con.execute(f'pragma table_info("{table}")')]


def zst_lines(path):
    """Yield raw lines from .jsonl or .jsonl.zst (Python 3.14 compression.zstd, else the zstd CLI, else Node 22.15+)."""
    if denied(path):
        raise PermissionError(f'refusing to read {Path(path).name}')
    if str(path).endswith('.gz'):
        import gzip
        with gzip.open(path, 'rb') as fh:
            yield from fh
        return
    if not str(path).endswith('.zst'):
        with open(path, 'rb') as fh:
            yield from fh
        return
    try:
        from compression import zstd  # Python 3.14+
        with zstd.open(path, 'rb') as fh:
            yield from fh
        return
    except ImportError:
        pass
    from shutil import which
    if which('zstd'):
        cmd = ['zstd', '-dcq', str(path)]
    elif _node_zstd():   # Node 22.15+ ships zstd, and npx means Node is here
        cmd = [which('node'), '-e', _NODE_UNZSTD, str(path)]
    else:
        raise RuntimeError('zstd-unavailable')
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=1 << 20)
    yield from p.stdout
    p.wait()


_NODE_UNZSTD = ("const z=require('zlib'),fs=require('fs');"
                "fs.createReadStream(process.argv[1]).pipe(z.createZstdDecompress()).pipe(process.stdout)")
_node_ok = None


def _node_zstd():
    global _node_ok
    if _node_ok is None:
        from shutil import which
        node = which('node')
        try:
            _node_ok = bool(node) and subprocess.run(
                [node, '-e', "process.exit(typeof require('zlib').createZstdDecompress==='function'?0:1)"],
                capture_output=True, timeout=20).returncode == 0
        except Exception:
            _node_ok = False
    return _node_ok


def can_read_zst():
    try:
        import compression.zstd  # noqa
        return True
    except ImportError:
        from shutil import which
        return bool(which('zstd')) or _node_zstd()


# ---------------------------------------------------------------- time

def parse_ts(x):
    """ISO string / epoch s / epoch ms -> epoch seconds (float) or None."""
    if x is None or x == '':
        return None
    if isinstance(x, (int, float)):
        v = float(x)
        if v > 1e14:      # microseconds
            v /= 1e6
        elif v > 1e11:    # milliseconds
            v /= 1e3
        return v if 1.2e9 < v < 2.2e9 else None
    s = str(x).strip()
    if s.isdigit():
        return parse_ts(int(s))
    if s.startswith('0001'):
        return None
    s = re.sub(r'(T\d\d:\d\d:\d\d)\.(\d+)', lambda m: m.group(1) + '.' + (m.group(2) + '000000')[:6], s.replace(' ', 'T', 1))
    try:  # Python < 3.11 accepts only 3 or 6 fraction digits; the line above pads or trims to 6
        d = datetime.datetime.fromisoformat(s.replace('Z', '+00:00'))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return d.timestamp()


def window(year):
    """(start, end) epoch seconds for the year in the machine's local time, end capped at now."""
    start = datetime.datetime(year, 1, 1).timestamp()
    end = min(datetime.datetime(year + 1, 1, 1).timestamp(), datetime.datetime.now().timestamp())
    return start, end


def active_seconds(stamps):
    s = sorted(stamps)
    return sum(b - a for a, b in zip(s, s[1:]) if b - a <= IDLE)


# ---------------------------------------------------------------- text features

STOP = set("""a about above after again against all am an and any are aren't as at be because been before being below between both
but by can can't cannot could couldn't did didn't do does doesn't doing don't down during each few for from further had hadn't has
hasn't have haven't having he he'd he'll he's her here here's hers herself him himself his how how's i i'd i'll i'm i've if in into is
isn't it it's its itself let's me more most mustn't my myself no nor not of off on once only or other ought our ours ourselves out
over own same shan't she she'd she'll she's should shouldn't so some such than that that's the their theirs them themselves then
there there's these they they'd they'll they're they've this those through to too under until up very was wasn't we we'd we'll we're
we've were weren't what what's when when's where where's which while who who's whom why why's will with won't would wouldn't you
you'd you'll you're you've your yours yourself yourselves also just like okay ok yeah yes so um uh get got going go gonna want
wanna need make one also really thing things see now know think something way even well right still use using kind sort actually
can't i'm it's let us lets im dont thats whats its youre theres ive id ill also could would should might much
many every there's maybe please thank thanks hey hi oh then than been being able also into onto via per etc
""".split())
WORD = re.compile(r"[a-z][a-z']+")
# English swears the first list missed: (root, the forms that count as it). Left out on purpose, because they collide
# with code or everyday words: fuk (Fukushima), bloody, dick, mist.
SWEAR_FORMS = (
    ('damn', r'dammit'), ('goddamn', r'goddamm?it'), ('fuck', r'fck(?:ing|in|ed|s|n)?|fk(?:ing|in|n)'),
    ('piss', r'piss(?:ed|es|ing|y)?'), ('dickhead', r'dickheads?'), ('bollocks', r'bollocks'), ('wanker', r'wankers?'),
    ('cunt', r'cunts?'), ('dumbass', r'dumbass(?:es)?'), ('jackass', r'jackass(?:es)?'), ('arsehole', r'arseholes?'), ('stfu', r'stfu'),
)
SWEAR = re.compile(r"\b(fuck\w*|motherf\w*|shit\w*|bullshit\w*|goddamn\w*|damn\w*|wtf|ffs|crap\w*|bitch\w*|asshole\w*|bastard\w*|"
                   + '|'.join(f for _, f in SWEAR_FORMS) + r")\b", re.I)
SWEAR_FORM_RX = [(root, re.compile(f, re.I)) for root, f in SWEAR_FORMS]
BRO = re.compile(r'\b(bro|bruh|bruv|dude|mate|bhai)\b', re.I)
NO_OPEN = re.compile(r"(no|nope|nah|don'?t|do not|never|stop|wrong)\b")
POLITE = re.compile(r'\b(please|pls|plz|thanks|thank you|thx|ty)\b', re.I)
SHELL_PASTE = re.compile(r'^(Last login:|\S+@\S+[:\s~]|\$ |PS [A-Z]:\\|Traceback \(most recent|\s*at \S+\(|\{\s*"|\[\d{4}-)')

ROOTS = (('motherf', 'motherf**ker'), ('bullshit', 'bullsh*t'), ('goddamn', 'godd*mn'), ('fuck', 'f**k'), ('shit', 'sh*t'),
         ('damn', 'd*mn'), ('crap', 'cr*p'), ('bitch', 'b*tch'), ('asshole', 'a**hole'), ('bastard', 'b*stard'), ('wtf', 'wt*'), ('ffs', 'f*s'))


def swear_root(w):
    w = w.lower()
    for r, _ in ROOTS:
        if w.startswith(r):
            return r
    for root, rx in SWEAR_FORM_RX:  # chutiye -> chutiya, dammit -> damn
        if rx.fullmatch(w):
            return root
    return w


VOWELS = 'aeiouáàâäãéèêëíìîïóòôöõúùûü'


def bleep(w):
    """Keep the shape and the last letter: fucking -> f**king, shit -> sh*t, dammit -> d*mmit."""
    lw = w.lower()
    for r, b in ROOTS:
        if lw.startswith(r):
            return b if r == 'motherf' else b + w[len(r):]
    if not SWEAR.fullmatch(w):
        return w
    m = re.match(rf'(.[^{VOWELS}]*)([{VOWELS}]+)(.+)', w, re.I)  # first vowel run after the opening letters
    out = m.group(1) + '*' * len(m.group(2)) + m.group(3) if m else w[0] + '*' * (len(w) - 2) + w[-1]
    i = 1
    while SWEAR.search(out) and i < len(out) - 1:  # never leave a word the swear check would still catch
        out = out[:i] + '*' + out[i + 1:]
        i += 1
    return out


def clean(t):
    t = re.sub(r'```.*?```', ' ', t, flags=re.S)
    t = '\n'.join(l for l in t.split('\n') if not l.lstrip().startswith('>'))
    t = re.sub(r'"[^"\n]{40,}"|“[^”\n]{40,}”', ' ', t)
    t = re.sub(r'\[[@$][^\]]*\]\([^)]*\)|https?://\S+|\S+/\S+|\S+\\\S+|\S+\.\w{2,4}\b|\S*@\S+', ' ', t)  # links, paths (/ and \\), files, emails
    return t


def norm_hit(t):
    return re.sub(r'\s+', ' ', t.strip().lower().rstrip('.!?'))


def features(text, images=0):
    """Prompt text -> feature dict. Never includes the text, except a hit (prompts of 3 words or fewer)."""
    text = (text or '').strip()
    words = len(text.split())
    paste = words > PASTE_WORDS or bool(SHELL_PASTE.match(text))
    c = clean(text)
    toks = WORD.findall(c.lower().replace('’', "'"))
    content = [w for w in toks if w not in STOP and len(w) > 2]
    h = norm_hit(text)
    cn = unicodedata.normalize('NFC', c)  # a decomposed ñ/é/ß still matches the swear and polite lists
    f = dict(w=words, p=int(paste), img=images,
             k=content[:60] if not paste else [],
             f=toks[0] if toks else '',
             sw=[m.group(1).lower() for m in SWEAR.finditer(cn)] if not paste else [],
             bro=[m.lower() for m in BRO.findall(cn)] if not paste else [],
             no=int(bool(NO_OPEN.match(text.lower().lstrip(' "\'*-')))),
             pol=len(POLITE.findall(cn)) if not paste else 0,
             q=int(text.rstrip().endswith('?')),
             h=hashlib.sha1(h.encode()).hexdigest()[:12])
    if text and len(text) <= 25 and len(text.split()) <= 3 and re.fullmatch(r"[a-z][a-z' ?!.,]*", h):
        f['hit'] = h  # words only: no paths, numbers, codes or symbols ever kept
    return f


# ---------------------------------------------------------------- projects

# folders that hold projects; the project is the folder inside them
CONTAINERS = {'projects', 'code', 'dev', 'developer', 'src', 'source', 'repos', 'repositories', 'git', 'github', 'gitlab', 'work',
              'documents', 'desktop', 'workspace', 'workspaces', 'sites', 'coding', 'go'}
# folders that group several projects: keep the group with the child (clients/acme, not clients; not acme alone)
GROUPS = {'clients', 'client', 'customers', 'freelance', 'contracts', 'personal', 'side', 'side-projects', 'sideprojects', 'experiments',
          'playground', 'sandbox', 'labs', 'lab', 'oss', 'opensource', 'open-source', 'forks', 'archive', 'archived', 'old', 'learning',
          'courses', 'tutorials', 'school', 'uni', 'university', 'apps', 'prototypes', 'hackathons', 'demos', 'teams', 'orgs', 'company'}
OUTSIDE = {'var', 'www', 'usr', 'local', 'opt', 'srv', 'data', 'root', 'workspace', 'workspaces', 'code'}  # /app stays 'app'
HOST = re.compile(r'^[a-z0-9-]+(\.[a-z0-9-]+)*\.(com|org|net|io|dev|xyz|sh)$', re.I)   # ghq / GOPATH: github.com/<owner>/<repo>


PATHS = {}  # project key -> its folder on this machine (saved with the rows; aggregate.py reads the folder's own description)


def project_key(cwd):
    """A path -> a short local project key. Never published; the agent gives it a codename and may show the user
    "codename <- key" in chat.

    The key is the project folder below the usual containers, written the way the user would recognise it:
    - ~/Projects/foo, ~/code/foo/src/lib, /workspace/foo -> 'foo' (a subfolder of a project is the same project)
    - ~/code/clients/acme -> 'clients/acme' (a folder of projects keeps its name: clients/acme and clients/beta stay two
      projects, and 'acme' alone could clash with ~/Projects/acme). A group is a folder in GROUPS, or any folder whose
      child holds the shallowest .git when the path still exists on this machine (that repo root is the project).
    - ~/src/github.com/sam/repo -> 'repo' (host and owner folders are dropped)
    - outside home: /Volumes/<disk>/x, /mnt/<drive>/x, /media/<user>/<disk>/x, /var/www/x, /srv/x, D:\\work\\x -> 'x';
      C:\\Users\\<name>\\x or /home/<name>/x (another account) -> 'x'
    - a folder named after the account is dropped when it only holds projects (~/sam/site -> 'site'); a project folder
      that is itself named after the account keeps the name (it is private anyway, and check.py blocks it in copy).
    - '(home)', '(scratch)' for the home folder, temp folders and bare Documents/Downloads/Desktop.
    """
    return _project_key(cwd or '', str(HOME))


@functools.lru_cache(maxsize=None)
def _project_key(cwd, home_str):
    p = cwd.replace('file://', '').replace('%20', ' ').replace('\\', '/').rstrip('/')
    home_s = home_str.replace('\\', '/')
    win = bool(re.match(r'^/?[A-Za-z]:/', p) or re.match(r'^[A-Za-z]:/', home_s))
    if win:  # Windows: drive letters, case-insensitive
        p, home_s = p.lstrip('/').lower(), home_s.lower()
    if not p or p in (home_s, '/'):
        return '(home)'
    p = re.sub(r'/\.(claude|codex)/worktrees/[^/]+', '', p)
    p = re.sub(r'/\.claude/worktrees/.*$', '', p)
    full = [x for x in p.split('/') if x]
    parts = list(full)
    home = [x for x in home_s.split('/') if x]
    under_home = parts[:len(home)] == home
    if under_home:
        parts = parts[len(home):]
    # temp folders, tested after HOME is stripped (a HOME inside a temp folder, or a folder named ~/T, is not scratch);
    # the system's own /var/folders/../T/ lives outside HOME
    if re.search(r'(^|/)((private/)?tmp/|scratchpad)|/(?i:temp)/|scratch-workspaces', '/'.join(parts) if under_home else p) or (not under_home and '/T/' in p):
        return '(scratch)'
    if not parts:
        return '(home)'
    if parts[0].lower() in ('documents', 'downloads', 'desktop') and len(parts) == 1:
        return '(scratch)'
    low = lambda i: parts[i].lower() if i < len(parts) else ''
    if re.fullmatch(r'[a-z]:', low(0), re.I):
        parts = parts[1:] or ['(home)']
    if not under_home:  # mounted disks: the disk (and, under /media, the user) is never part of the key
        if low(0) == 'run' and low(1) == 'media':
            parts = parts[4:] or parts[-1:]
        elif low(0) == 'media':
            parts = parts[3:] or parts[-1:]
        elif low(0) in ('volumes', 'mnt') and len(parts) > 2:
            parts = parts[2:]
    if len(parts) >= 2 and low(0) in ('users', 'home'):  # someone else's home, or a path we couldn't anchor:
        parts = parts[2:] or ['(home)']                   # never keep a user name in a key
    if not under_home:
        while len(parts) > 1 and low(0) in OUTSIDE:
            parts = parts[1:]
    while len(parts) > 1 and low(0) in CONTAINERS:
        parts = parts[1:]
    if len(parts) > 2 and HOST.match(parts[0]):  # github.com/<owner>/<repo>
        parts = parts[2:]
    user = Path(home_str.replace('\\', '/')).name.lower()
    while len(parts) > 1 and user and low(0) == user:
        parts = parts[1:]
    key = parts[:1]
    root = None if win else full[:len(full) - len(parts)]  # the real folders above parts[0], when it's a POSIX path
    if root is not None:
        for depth in range(1, min(3, len(parts)) + 1):  # the shallowest repo root (at most 3 folders deep) is the project
            if os.path.exists('/' + '/'.join(root + parts[:depth] + ['.git'])):
                key = parts[:depth]
                break
        else:
            root = None
    if root is None and len(parts) >= 2 and low(0) in GROUPS:
        key = parts[:2]
    if parts and full[len(full) - len(parts):] == parts:  # remember where the project lives (best effort)
        PATHS.setdefault('/'.join(key), ('' if win else '/') + '/'.join(full[:len(full) - len(parts)] + key))
    return '/'.join(key)


def claude_dir_project(dirname):
    """Claude Code encodes cwd as the dir name with / and . replaced by -. Best effort: strip the home prefix."""
    d = dirname
    for home in ('-' + str(HOME).strip('/').replace('/', '-').replace('.', '-'),       # /Users/sam -> -Users-sam
                 re.sub(r'[:\\/.]', '-', str(HOME))):                                 # C:\Users\sam -> C--Users-sam
        if d.lower().startswith(home.lower()):
            d = d[len(home):]
            break
    else:
        d = re.sub(r'^(-?[A-Za-z]-)?-?(Users|home)-[^-]+', '', d)  # another account's home: drop the user name
    d = re.sub(r'--claude-worktrees-.*$', '', d).lstrip('-')
    if not d:
        return '(home)'
    if 'scratch' in d.lower() or d.startswith(('private-tmp', 'tmp-', 'var-folders')):
        return '(scratch)'
    for c in ('Projects-', 'projects-', 'Code-', 'code-', 'dev-', 'Developer-', 'src-', 'repos-', 'git-', 'work-', 'Documents-', 'Desktop-', 'GitHub-'):
        if d.startswith(c) and len(d) > len(c):
            d = d[len(c):]
            break
    if d in ('Documents', 'Downloads', 'Desktop', 'Projects'):
        return '(scratch)'
    return d


# ---------------------------------------------------------------- output

def out_path(work, name):
    p = Path(work) / 'rows'
    p.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass
    return p / f'{name}.json'


def save(work, name, data):
    p = out_path(work, name)
    if isinstance(data, dict) and 'prompts' in data and PATHS:
        data = dict(data, paths=dict(PATHS))
    with open(p, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, separators=(',', ':'), default=str)
    os.chmod(p, 0o600)
    return p


def empty_source(tool, label):
    """The shape every collector returns."""
    return dict(tool=tool, label=label, found=False, notes=[],
                prompts=[],            # [{t, s(session), proj, **features}]
                sessions=[],           # [{s, proj, start, end, active, sub(0/1)}]
                usage={},              # 'YYYY-MM-DD' -> model -> [in, out, cache_read, cache_write]
                tools={}, events={},   # tool-call names -> n ; interrupts/rejections/... -> n
                extra={})


PROMPT_TIERS = (272000, 200000, 100000)  # the long-context thresholds providers price by (OpenAI, Google, Claude Haiku 5.5)


def add_usage(src, ts, model, i=0, o=0, cr=0, cw=0, cw1=0, web=0, prompt=None, fast=False, unsplit=False):
    """Token counts for one request (or one session when that is all a tool logs), by day and model.

    usage[day][key] = [input (uncached), output (incl. reasoning), cache read, cache write (all), cache write 1h, web searches]
    key is the model id, plus suffixes that change its price (pricing.py reads them, every other card ignores them):
      |>100k, |>200k, |>272k  the request's whole prompt (input + cache read + cache write) passed that size
      |fast                   billed at the provider's fast/priority rate
      |unsplit                a total with no input/output split (only a session total was logged): never priced
    """
    if ts is None:
        return
    day = datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d')
    key = model or '?'
    if unsplit:
        key += '|unsplit'
    else:
        if prompt is None:  # one request's counts: its prompt is everything it read
            prompt = int(i or 0) + int(cr or 0) + int(cw or 0)
        for th in PROMPT_TIERS if prompt else ():
            if prompt > th:
                key += f'|>{th // 1000}k'
                break
        if fast:
            key += '|fast'
    m = src['usage'].setdefault(day, {}).setdefault(key, [0, 0, 0, 0, 0, 0])
    m.extend([0] * (6 - len(m)))
    for n, v in enumerate((i, o, cr, cw, cw1, web)):
        m[n] += int(v or 0)


def model_of(key):
    """'claude-opus-5-5|>200k|fast' -> 'claude-opus-5-5'"""
    return (key or '?').split('|')[0]


def bump(d, k, n=1):
    d[k] = d.get(k, 0) + n


def cli(argv=None):
    """Common args: --work DIR --year N."""
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default=str(HOME / '.ai-wrapped' / str(datetime.date.today().year if datetime.date.today().month > 1 else datetime.date.today().year - 1)))
    ap.add_argument('--year', type=int, default=None)
    a = ap.parse_args(argv)
    if a.year is None:
        a.year = int(Path(a.work).name) if Path(a.work).name.isdigit() else datetime.date.today().year
    return a


def log(*a):
    print(*a, file=sys.stderr, flush=True)
