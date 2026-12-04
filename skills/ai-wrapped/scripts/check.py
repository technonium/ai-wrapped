#!/usr/bin/env python3
"""Check profile.json against stats.json and answers.json before anything is built or shared. Exit 1 on any error.

    python3 check.py --work WORK [--no-answers-ok]

Exit 0: no errors. 1: errors to fix. 2: nothing to check (no stats.json, or nothing was found on this machine).
--no-answers-ok is for tests only: it lets a run without WORK/answers.json through.

Errors (must fix):
- answers.json missing or unreadable, or the kickoff questions were not asked (asked: false without an allowed why_not)
- run_id: profile.run_id must equal stats.json run_id (a profile from another run never attaches to new data)
- insights: profile.insights needs 8+ entries when typed prompts >= 200 (3+ for thin data), each {fact, data_ref, why},
  every data_ref a path that exists in stats.json
- lineup: a card that isn't eligible (and isn't a wildcard), cover/whew/summary out of place, more than 25 cards;
  the same eligibility for profile.pick and answers.pick (no minimum card count)
- dropped: every eligible card left out of the lineup needs a reason in profile.dropped {card: reason}
- copy: every card in the lineup or a pick that needs copy has it (a headline for most cards)
- art (answers.art true): every required picture key (archetype, whew, proj-1..8, topic-1..k when moonlighting runs,
  each wildcard's own art key) has a WORK/art/manifest.json entry with a file that exists or a reason; every manifest
  entry has a known method; "library" needs a reason, "stock" a source and a license
- codenames keyed by anything but the project ids p1, p2... from stats.json
- a private token anywhere in profile.json: see private_tokens() (build.py scans the built deck and share.txt the same way).
  With answers.real_names true the names of projects that have a codename may appear (the user chose real names);
  other folder names, home paths, the account name and email addresses still fail.
- a home path, the user's account name, or an email address
- a number in the copy that can't be traced to stats.json (formatting allowed: 1,234 / 1.2K / 46.9B / 50% / 11 pm)
- an unbleeped swear; any swear at all in tone 'clean'
- a wildcard whose data_ref doesn't resolve, or points at text (projects, hits, typos, topics, words, top_* lists...):
  a wildcard draws only a number, a list or map of numbers, or a list of [label, number] pairs
Warnings: no wildcard and no profile.dropped["wildcards"] reason when typed prompts >= 200; a pick over 20 cards (the
film runs long); long headlines/subs; a folder word that is also an ordinary English word; small untraced numbers (and
any untraced number in insights or dropped reasons).
Ends with the NEXT block (scripts/next.py), unless AIW_NO_NEXT is set.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import HOME, SWEAR, words  # noqa: E402

SKILL = Path(__file__).resolve().parent.parent

PRIMITIVES = {'big_number', 'ranked_list', 'curve', 'dot_grid', 'object', 'chips'}
FIXED = ('cover', 'whew', 'summary')
ART_METHODS = {'host-tool', 'codex-cli', 'antigravity-cli', 'gemini-cli', 'stock', 'drawn', 'library'}
WHY_NOT = ("user said don't ask", 'automated test')
MAX_CARDS, LONG_PICK = 25, 20
SLOTS = {'kicker', 'headline', 'sub', 'note', 'art', 'switch_note', 'body', 'title', 'line', 'variant', 'drop', 'keep'}
COST_VARIANTS = {'fare', 'receipt', 'strikethrough', 'by_model'}
TEXT_REFS = ('projects', 'hits', 'typos', 'misheard', 'topics', 'words', 'first_words')  # never wildcard material
BLEEPED = re.compile(r'\b[a-z]+\*+[a-z]*\b', re.I)
NUM = re.compile(r'(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(%|thousand\b|million\b|billion\b|[kKmMbB]\b|x\b|×)?', re.I)
CLOCK = re.compile(r'\b(1[0-2]|[1-9])(?::([0-5]\d))?\s*(am|pm)\b', re.I)


def words_dict():
    return words()  # the system dictionary, else assets/words.txt (Debian slim, Windows)


def public_terms(S):
    """Names that may appear even if a folder shares them: tools, apps, models, card words."""
    t = {'ai', 'agent', 'agents', 'claude', 'code', 'codex', 'gemini', 'cli', 'antigravity', 'opencode', 'cursor', 'grok', 'build',
         'chatgpt', 'copilot', 'superwhisper', 'wispr', 'flow', 'ollama', 'github', 'git', 'wrapped', 'app', 'apps'}
    for x in (S.get('tools') or []):
        t |= set(re.split(r'[^a-z0-9]+', x['label'].lower()))
    for a in ((S.get('extras') or {}).get('apps') or []):
        t |= set(re.split(r'[^a-z0-9]+', a.lower()))
    for m, _ in S.get('models') or []:
        t |= set(re.split(r'[^a-z0-9]+', m.lower()))
    return {x for x in t if x}


# words people name folders with that a plain dictionary lacks: ordinary, so a warning at most, never a build failure
TECH = {'json', 'html', 'css', 'api', 'apis', 'config', 'configs', 'docs', 'demo', 'demos', 'blog', 'notes', 'tests', 'tools',
        'utils', 'scripts', 'web', 'site', 'server', 'client', 'bot', 'bots', 'data', 'dashboard', 'backend', 'frontend', 'mobile',
        'infra', 'dotfiles', 'playground', 'sandbox', 'starter', 'template', 'templates', 'landing', 'website', 'game'}


def ordinary(tok, D):
    """A dictionary word, a plural or verb form of one (tools, tested), or a common tech word."""
    if tok in D or tok in TECH:
        return True
    for x in ('s', 'es', 'ed', 'ing', 'er', 'ers'):
        b = tok[:-len(x)]
        if tok.endswith(x) and len(b) >= 3 and (b in D or b + 'e' in D or b in TECH):
            return True
    return False


def private_tokens(S, allow=()):
    """(hard, soft): hard = whole folder names and distinctive (non-dictionary) folder words, 4+ letters;
    soft = folder words that are ordinary English words (warn only). Tool/app/model names are never private.
    allow: project keys the user chose to show by their real names (answers.real_names); their words are left out."""
    pub, D = public_terms(S), words_dict()
    hard, soft = set(), set()
    for key in [pj['key'] for pj in S.get('projects') or []] + list(S.get('more_project_keys') or []):  # stats.json keeps the top 16
        if key in allow:
            continue
        key = key.lower()
        if len(key) >= 4 and key not in pub:
            hard.add(key)
        toks = [t for t in re.split(r'[^a-z0-9]+', key) if t]
        if len(toks) > 1 and any(len(t) >= 4 and t not in pub for t in toks):  # the tidied name: "Tiny Ledger", "tinyledger"
            hard |= {' '.join(toks), ''.join(toks)}
        for tok in re.split(r'[^a-z0-9]+', key):
            if len(tok) < 4 or tok in pub or tok.isdigit():
                continue
            (soft if ordinary(tok, D) else hard).add(tok)
    return hard, soft - hard


def stats_numbers(S):
    out = []

    def walk(v):
        if isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            out.append(float(v))
        elif isinstance(v, str):
            for m in re.finditer(r'\d[\d,]*(?:\.\d+)?', v):
                try:
                    out.append(float(m.group().replace(',', '')))
                except ValueError:
                    pass
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            out.append(float(len(v)))  # "8 AI apps" is the length of a list
            for x in v:
                walk(x)
    walk(S)
    return out


def traced(n, unit, decimals, pool):
    scales = {'k': 1e3, 'm': 1e6, 'b': 1e9, 'thousand': 1e3, 'million': 1e6, 'billion': 1e9}
    for v in pool:
        cands = [v]
        if unit == '%':
            cands = [v, v * 100]
        elif unit and unit.lower() in scales:
            cands = [v / scales[unit.lower()]]
        for c in cands:
            if round(c, decimals) == n or (decimals == 0 and abs(c - n) <= max(0.5, abs(n) * 0.005)):
                return True
            if decimals == 0 and n >= 100:  # "about 800" for 812: allow rounding to 1-2 significant figures
                mag = 10 ** (len(str(int(n))) - 2)
                if n % mag == 0 and abs(c - n) <= mag:
                    return True
    return False


def api_cost_checks(c, cost, err, warn):
    """The API-cost card states what the tokens would cost at list prices; it never says the user paid it."""
    if not c.get('kicker') or not c.get('sub'):
        err("card 'api_cost' needs copy.kicker and copy.sub (the dollar figure itself comes from stats.json)")
    v = c.get('variant', 'fare')
    if v not in COST_VARIANTS:
        err(f"copy.api_cost.variant must be one of {', '.join(sorted(COST_VARIANTS))}")
    text = ' '.join(str(x) for x in c.values())
    if re.search(r"\byou(?:'ve)? (?:spent|paid|owe|were charged)\b|\byour (?:spend|spending)\b", text, re.I):
        err('copy.api_cost: never say the user spent or paid it; it is what the tokens would cost at API list prices')
    if re.search(r'subscription|plan|flat fee', text, re.I) and not cost.get('subscription'):
        err('copy.api_cost mentions a subscription but cost.subscription is not set (no limit windows were seen)')
    if v == 'receipt' and not cost.get('subscription'):
        err("copy.api_cost.variant 'receipt' prints 'paid with: a subscription' and needs cost.subscription")
    if cost.get('at_least') and not re.search(r'at least|or more|\+', text, re.I):
        warn('copy.api_cost: cost.at_least is true (unpriced models or tools without token logs); say "at least"')
    if (cost.get('cache_saved') or 0) <= 0 and re.search(r'cach', str(c.get('sub', '')), re.I):
        err('copy.api_cost.sub credits caching, but cost.cache_saved is not positive')


def strings(obj, path=''):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from strings(v, f'{path}.{k}' if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from strings(v, f'{path}[{i}]')


def resolve(S, ref):
    cur = S
    for part in ref.split('.'):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def has(S, ref):
    """True if the dotted path exists in stats.json (its value may be null or zero)."""
    cur = S
    for part in str(ref).split('.'):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return False
    return bool(ref)


def model_lead(S):
    """Who led the token count month by month: ('change', a, b, month) when the lead changed and held 2+ months on each
    side, ('same', a) when one model led every month, None when it is unclear (the deck's modelLead says the same)."""
    M = sorted((k, str(v[0]).split(' · ')[-1]) for k, v in (S.get('models_by_month') or {}).items() if v)
    if len(M) < 3:
        return None
    i = len(M) - 1
    while i > 0 and M[i - 1][1] == M[i][1]:
        i -= 1
    if i == 0:
        return ('same', M[0][1])
    j = i - 1
    while j > 0 and M[j - 1][1] == M[i - 1][1]:
        j -= 1
    return ('change', M[i - 1][1], M[i][1], M[i - 1][0]) if len(M) - i >= 2 and i - j >= 2 else None


def house_art():
    try:
        return set(json.load(open(SKILL / 'assets' / 'art' / 'index.json', encoding='utf-8')))
    except (OSError, ValueError):
        return set()


def required_art(S, cards, wild):
    """Picture keys the deck needs when custom art is on (next.py lists the same keys)."""
    keys = ['archetype', 'whew'] + [f'proj-{i}' for i in range(1, min(8, len(S.get('projects') or [])) + 1)]  # the list's 5 and the wall's first row and a half
    if 'moonlighting' in cards:
        n = sum(1 for v in (S.get('topics') or {}).values() if isinstance(v, (int, float)) and v >= 10)
        keys += [f'topic-{i}' for i in range(1, min(5, n) + 1)]
    house = house_art()
    keys += [w['art'] for wid, w in wild.items() if wid in cards and isinstance(w.get('art'), str) and w['art'] not in house]
    return list(dict.fromkeys(keys))


def art_file(work, rel):
    p = Path(str(rel)).expanduser()
    return p if p.is_absolute() else work / p


SVG_BAD = re.compile(r'<\s*script|<\s*foreignObject|\son[a-z]+\s*=|(?:href|src)\s*=\s*["\']?\s*(?:https?|file|javascript):|url\(\s*["\']?\s*(?:https?|file):', re.I)


def svg_problem(path):
    """None if an .svg is safe to embed in a deck people share: no scripts, no event handlers, no outside links."""
    try:
        t = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return 'not readable'
    if not re.search(r'<svg[\s>]', t[:2048], re.I):
        return 'not an SVG'
    if SVG_BAD.search(t):
        return 'has a script, an on* handler or an outside link'
    return None


def art_checks(work, S, A, cards, wild, err):
    try:
        man = json.load(open(work / 'art' / 'manifest.json', encoding='utf-8'))
    except FileNotFoundError:
        man = {}
    except (OSError, ValueError):
        err('art/manifest.json is not valid JSON: record the pictures again with gen_art.py --record')
        man = {}
    man = man if isinstance(man, dict) else {}
    for k, e in man.items():
        if not isinstance(e, dict):
            err(f"art/manifest.json '{k}': each entry is {{method, file, reason}}")
            continue
        m = e.get('method')
        if m not in ART_METHODS:
            err(f"art/manifest.json '{k}': method must be one of {', '.join(sorted(ART_METHODS))}")
        if m == 'library' and not str(e.get('reason') or '').strip():
            err(f"art/manifest.json '{k}': a library picture needs a reason (why no custom picture was made)")
        if m == 'stock' and not (str(e.get('source') or '').strip() and str(e.get('license') or '').strip()):
            err(f"art/manifest.json '{k}': a stock photo needs its source and license (gen_art.py --stylize ... --source URL --license L)")
    if A.get('art') is not True or os.environ.get('AIW_SKIP_ART'):  # next.py checks the cards before the art step
        return
    missing = []
    for k in required_art(S, cards, wild):
        e = man.get(k) if isinstance(man.get(k), dict) else {}
        f = art_file(work, e['file']) if e.get('file') else None
        if f and f.suffix.lower() == '.svg' and f.is_file() and svg_problem(f):
            err(f"art: '{k}' ({f.name}) {svg_problem(f)}: draw it again without it")
        elif not ((f and f.is_file()) or str(e.get('reason') or '').strip()):
            missing.append(k)
    if missing:
        err(f"art: no picture and no reason for {', '.join(missing)}. Make them (python3 scripts/gen_art.py --check shows how), "
            f"or record why not, one key at a time: python3 scripts/gen_art.py --work WORK --record KEY --reason \"...\"")


def wildcard_ref_problem(S, ref):
    """None if data_ref is fine for a wildcard: it resolves to a number, or a list or map of numbers (None allowed)."""
    if not isinstance(ref, str) or not ref:
        return 'missing'
    parts = ref.split('.')
    if parts[0] in TEXT_REFS or any(p.startswith('top_') for p in parts):
        return 'points at text (folder names, prompts, words); use a number, or a list or map of numbers'
    v = resolve(S, ref)
    if v is None:
        return 'not found in stats.json'
    num = lambda x: x is None or (isinstance(x, (int, float)) and not isinstance(x, bool))
    pair = lambda x: isinstance(x, list) and len(x) == 2 and isinstance(x[0], str) and num(x[1])  # work_mix: [[kind, pct], ...]
    if num(v) or (isinstance(v, list) and (all(num(x) for x in v) or all(pair(x) for x in v))) or (isinstance(v, dict) and all(num(x) for x in v.values())):
        return None
    return 'is not a number, a list or map of numbers, or a list of [label, number] pairs'


def leak_scan(text, where, hard, soft, err, warn):
    user = HOME.name
    if str(HOME) in text or re.search(r'/(Users|home)/[^/\s]+/', text):
        err(f'{where}: contains a home-folder path')
    if len(user) >= 3 and re.search(r'(?<![\w@./-])' + re.escape(user) + r'(?![\w])', text, re.I):
        (warn if ordinary(user.lower(), words_dict()) else err)(f'{where}: contains the account name')  # 'admin', 'dev': warn only
    for e in re.findall(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', text):
        if not e.endswith(('@anthropic.com', '@openai.com', '.invalid')):
            err(f'{where}: contains an email address')
    for t in hard:
        if re.search(r'(?<![a-z0-9])' + re.escape(t) + r'(?![a-z0-9])', text, re.I):
            err(f"{where}: contains '{t}', part of a real project folder name")
    for t in soft:
        if re.search(r'(?<![a-z0-9])' + re.escape(t) + r'(?![a-z0-9])', text, re.I):
            warn(f"{where}: uses '{t}', an ordinary word that is also part of a project folder name; fine unless it points at the project")


def load_answers(work, ok_missing, err):
    """WORK/answers.json, written only by next.py --record. {} when missing (an error unless ok_missing, tests only)."""
    try:
        A = json.load(open(work / 'answers.json', encoding='utf-8'))
    except FileNotFoundError:
        if not ok_missing:
            err('answers.json is missing: ask the kickoff questions, then record the answers with '
                'python3 scripts/next.py --work WORK --record kickoff \'{...}\' (never write the file by hand)')
        return {}
    except (OSError, ValueError):
        err('answers.json is not valid JSON: record the kickoff answers again with next.py --record kickoff')
        return {}
    if not isinstance(A, dict):
        err('answers.json is not valid: record the kickoff answers again with next.py --record kickoff')
        return {}
    if A.get('asked') is not True and A.get('why_not') not in WHY_NOT:
        err('answers.json: the kickoff questions were not asked. Ask them and record the answers '
            '(why_not "user said don\'t ask" only when the user said so)')
    return A


def finish(work, errors, warnings, code=None):
    for w in warnings:
        print('warn ', w)
    for e in errors:
        print('ERROR', e)
    if code is None:
        print(f'{len(errors)} error(s), {len(warnings)} warning(s)')
        code = 1 if errors else 0
    try:
        from next import emit
        emit(Path(work), 'check')
    except Exception:
        pass
    sys.exit(code)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', required=True)
    ap.add_argument('--no-answers-ok', action='store_true', help='tests only: run without WORK/answers.json')
    a = ap.parse_args()
    work = Path(a.work).expanduser()
    try:
        S = json.load(open(work / 'stats.json', encoding='utf-8'))
    except (OSError, ValueError):
        print(f'Nothing to check: no readable stats.json in {work}. Run collect_all.py first.')
        finish(work, [], [], 2)
    if S.get('empty'):
        print('Nothing to check: no AI history was found on this machine. See references/remote.md.')
        finish(work, [], [], 2)
    errors, warnings = [], []
    err, warn = errors.append, warnings.append
    try:
        prof = json.load(open(work / 'profile.json', encoding='utf-8'))
    except (OSError, ValueError) as e:
        finish(work, [f'profile.json: {type(e).__name__}: {e}'], [])
    A = load_answers(work, a.no_answers_ok, err)
    tone = prof.get('tone', 'spicy')
    lineup = prof.get('lineup') or []
    pick, final = prof.get('pick') or [], A.get('pick') or []
    wild = {w.get('id'): w for w in prof.get('wildcards') or [] if isinstance(w, dict)}
    eligible = set(S.get('eligible') or [])
    typed = (S.get('totals') or {}).get('typed') or 0
    cards = list(dict.fromkeys(lineup + pick + final))  # everything that can reach the preview or the final deck
    # ---- run_id: the profile belongs to this run's data
    rid = S.get('run_id')
    if not rid:
        err('stats.json has no run_id: run aggregate.py again')
    elif prof.get('run_id') != rid:
        err(f'profile.json run_id is {prof.get("run_id")!r}, but this run is "{rid}": the profile was written for other data. '
            f'Re-read summary.md, check every codename still fits its project id, then set "run_id": "{rid}"')
    named = {pj['key'] for pj in S.get('projects') or [] if pj.get('id') in (prof.get('codenames') or {})}
    real = (A['real_names'] if 'real_names' in A else prof.get('real_names')) is True  # the user's choice at kickoff
    hard, soft = private_tokens(S, allow=named if real else ())
    # ---- insights: the agent's reading of the data, written down and checked (never shown on cards)
    ins = prof.get('insights') if isinstance(prof.get('insights'), list) else []
    need = 8 if typed >= 200 else 3
    if len(ins) < need:
        err(f'profile.insights has {len(ins)} entries; this year needs {need}+. Read summary.md and write '
            '{"fact": ..., "data_ref": "path.in.stats", "why": ...} for each thing that stood out')
    for i, x in enumerate(ins):
        if not isinstance(x, dict):
            err(f'insights[{i}] must be {{"fact", "data_ref", "why"}}')
            continue
        if not str(x.get('fact') or '').strip():
            err(f'insights[{i}] needs a fact')
        if not str(x.get('why') or '').strip():
            err(f'insights[{i}] needs a why (why it matters for this person)')
        refs = x.get('data_ref') if isinstance(x.get('data_ref'), list) else [x.get('data_ref')]
        for r in refs:
            if not (isinstance(r, str) and has(S, r)):
                err(f"insights[{i}]: data_ref {r!r} is not a path in stats.json (e.g. totals.hours, standout.busiest_vs_median)")
    # ---- lineup (the preview long list), pick (your recommended cut), answers.pick (the user's final cut)
    if not lineup or lineup[0] != 'cover':
        err('lineup must start with cover')
    if lineup[-2:] != ['whew', 'summary']:
        err('lineup must end with whew, summary')
    if len(lineup) > MAX_CARDS:
        err(f'lineup has {len(lineup)} cards (max {MAX_CARDS}, wildcards included)')
    for c in cards:
        if c not in eligible and c not in wild:
            err(f"card '{c}' is not eligible: {(S.get('skipped') or {}).get(c, 'unknown card id')}")
    for c in pick:
        if c not in lineup:
            warn(f"pick has '{c}', which is not in the lineup: the preview won't show it")
    cut = final or pick
    if len(cut) > LONG_PICK:
        warn(f'{"answers.pick" if final else "pick"} has {len(cut)} cards: the film runs long (most cards run 4-6 s); '
             f'about 17 is the house default')
    # ---- every eligible card is in the long list or has a reason
    dropped = prof.get('dropped') if isinstance(prof.get('dropped'), dict) else {}
    for c in S.get('eligible') or []:
        if c in lineup or c in FIXED or (c == 'swear_curve' and tone == 'clean'):
            continue
        if not str(dropped.get(c) or '').strip():
            err(f"card '{c}' is eligible but not in the lineup: add it, or give the reason in profile.dropped "
                f"(\"dropped\": {{\"{c}\": \"data too thin\"}} is fine)")
    if typed >= 200 and not wild and not str(dropped.get('wildcards') or '').strip():
        warn('no wildcards: propose 1-3 cards only this person could get, each built on an insight, '
             'or say why none in profile.dropped["wildcards"]')
    if tone == 'clean' and 'swear_curve' in cards:
        err("tone 'clean' can't include swear_curve")
    copy = prof.get('copy') or {}
    for c in cards:
        if c in FIXED[:1] or c in ('projects', 'archetype', 'summary') or c in wild:
            continue
        if c == 'letter' and (copy.get(c) or {}).get('body'):
            continue  # the letter is all body
        if c == 'prime_time':  # a move is drawn only from two tools' eras or the year's two halves (3+ hours apart)
            h = S.get('hours') or {}
            said = re.sub(r'<[^>]+>', ' ', str((copy.get(c) or {}).get('headline') or '')).lower()
            if re.search(r'mov|shift|→|->|drift|from .* to ', said) and not h.get('halves') and len(h.get('eras') or []) < 2:
                warn('copy.prime_time.headline says your peak moved, but there is no move to draw; the deck shows '
                     '"Your prime time is X" with the 24-hour bars instead. Write the headline about the peak hour')
        if c == 'top_models':  # "the lead changed in November" only when the monthly leaders say so
            said = ' '.join(str(v) for v in (copy.get(c) or {}).values()).lower()
            if re.search(r'\blead\b|took over|overtook|dethron|new (number one|no\. ?1|favou?rite)|switched to', said) and (model_lead(S) or ('',))[0] != 'change':
                err('copy.top_models claims the lead changed, but stats.json models_by_month shows no lasting change '
                    '(one model on top 2+ months, then another 2+ months). Write about the top model instead')
        if c == 'api_cost':  # the dollar figure is the hero (from stats.json); the copy is kicker + sub (+ note)
            api_cost_checks(copy.get(c) or {}, S.get('cost') or {}, err, warn)
            continue
        if not (copy.get(c) or {}).get('headline'):
            err(f"card '{c}' has no copy.headline")
    for c, slots in copy.items():
        for k in slots or {}:
            if k not in SLOTS:
                warn(f"copy.{c}.{k}: unknown slot (allowed: {', '.join(sorted(SLOTS))})")
    # ---- art
    art_checks(work, S, A, cards, wild, err)
    # ---- codenames
    ids = {pj['id'] for pj in S.get('projects') or [] if 'id' in pj}
    for i, (k, v) in enumerate((prof.get('codenames') or {}).items(), 1):
        if k not in ids:  # don't echo the key: it may be a real folder name
            err(f'codenames entry #{i}: key must be a project id (p1, p2...) from stats.json, never the folder name')
        if not isinstance(v, dict) or not v.get('title'):
            err(f'codenames.{k} needs a title')
    if 'projects' in cards:  # the wall shows up to 16 tiles, each labelled; an unnamed one would read "Side Quest"
        shown = [pj['id'] for pj in (S.get('projects') or [])[:16] if 'id' in pj]
        miss = [k for k in shown if not ((prof.get('codenames') or {}).get(k) or {}).get('title')]
        if miss:
            err(f"codenames missing for {', '.join(miss)}: the projects card names every project it shows ({len(shown)}), "
                'read their words in summary.md and give each a title')
    titles = [(v.get('title', '').split() or [''])[0].lower() for v in (prof.get('codenames') or {}).values() if isinstance(v, dict) and v.get('title')]
    dup = {t for t in titles if titles.count(t) > 1 and t != 'the'}
    if dup:
        warn(f'codename titles share a first word: {", ".join(sorted(dup))}')
    # ---- wildcards
    for wid, w in wild.items():
        if w.get('palette') and w['palette'] not in ('thermal', 'violet', 'ember', 'infrared', 'indigo'):
            warn(f"wildcard '{wid}': palette '{w['palette']}' is not a house palette; the default is used")
        if w.get('primitive') not in PRIMITIVES:
            err(f"wildcard '{wid}': primitive must be one of {', '.join(sorted(PRIMITIVES))}")
        refs = w.get('data_ref') if isinstance(w.get('data_ref'), list) else [w.get('data_ref')]
        for r in refs:
            why = wildcard_ref_problem(S, r)
            if why:
                err(f"wildcard '{wid}': data_ref '{r}' {why}")
        if 'from' in w and not (isinstance(w['from'], int) and 0 <= w['from'] < len(ins)):
            warn(f"wildcard '{wid}': from should be the index of the insight it is built on (0 to {len(ins) - 1})")
    # ---- every string: leaks, swears, numbers, length
    pool = stats_numbers(S) + [float(S.get('year') or 0)]
    for path, text in strings(prof):
        if path in ('tone', 'name', 'portrait', 'run_id') or path.startswith(('lineup', 'pick', 'art.', 'copy.on_repeat.drop')) or path.endswith(('.primitive', '.data_ref', '.id', '.art', '.palette')) or '.data_ref[' in path:
            continue
        leak_scan(text, path, hard, () if path.startswith('codenames.') and path.endswith('.title') else soft, err, warn)
        if SWEAR.search(text):
            err(f'{path}: unbleeped swear')
        if tone == 'clean' and BLEEPED.search(text):
            err(f"{path}: tone 'clean' allows no swears, bleeped or not")
        notes = path.startswith(('insights', 'dropped'))  # the agent's own notes: an untraced number is a warning
        for m in CLOCK.finditer(text):
            h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == 'pm' else 0)
            if not traced(h, None, 0, pool):
                warn(f'{path}: time {m.group(0)} not found in stats.json')
        clean_text = CLOCK.sub(' ', text)
        for m in NUM.finditer(clean_text):
            raw, unit = m.group(1), m.group(2)
            n = float(raw.replace(',', ''))
            dec = len(raw.split('.')[1]) if '.' in raw else 0
            if not traced(n, unit, dec, pool):
                (warn if notes or (n <= 10 and not unit) else err)(f'{path}: number {m.group(0).strip()} not found in stats.json')
        if notes:
            continue
        words = len(text.split())
        if path.endswith('headline') and words > 12:
            warn(f'{path}: {words} words (headline max 12)')
        if path.endswith('.sub') and words > 20:
            warn(f'{path}: {words} words (sub max 20)')
    finish(work, errors, warnings)


if __name__ == '__main__':
    main()
