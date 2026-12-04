#!/usr/bin/env python3
"""Make the AI Wrapped pictures, and record every one in WORK/art/manifest.json.

Stdlib only. Every picture key ends with a file or an honest reason; nothing falls back silently.

    gen_art.py --check [--work WORK] [--json]
        The ladder, best first, and the one next action:
        1 your own image tool (inside Codex: image_gen.imagegen; inside Antigravity: generate_image; elsewhere any
          image tool or MCP in your list)
        2 the Codex CLI from this script (outside Codex, signed in with ChatGPT)
        3 the Antigravity CLI from this script (agy -p; outside Antigravity, signed in)
        4 Gemini CLI with the nanobanana extension
        5 offer to set up Codex (the user says yes, the agent installs it, the user signs in)
        6 a stock photo + the house gradient map (only when answers.stock is true)
        7 a simple SVG the agent draws itself
        8 bundled pictures, with a reason recorded per key

    gen_art.py jobs.json --prompts [--work WORK]
        jobs.json: [{"key": "proj-1", "from": 3, "brief": "a pair of dice tumbling"}]
        "from" is the profile.insights index the picture is about. Prints [{key, from, prompt}] and runs nothing.

    gen_art.py --work WORK --record KEY (--file PATH | --latest | --reason "why") [--method M] [--from N]
        --file copies PATH to WORK/art/KEY.png (PNG, JPEG, WebP, GIF) or KEY.svg (a safe SVG: no scripts, no links
        out, no text). --latest takes the newest PNG under $CODEX_HOME/generated_images (default ~/.codex), made in
        the last 30 minutes. --reason records a bundled picture and why. M: host-tool, codex-cli, gemini-cli, stock,
        antigravity-cli, drawn or library.

    gen_art.py --work WORK --stylize KEY --file PHOTO --source URL --license L [--author A] --query "WORDS" [--from N]
        Makes WORK/art/KEY.svg: the photo (base64) in the house look (ghost trails, glow, deep darks, grain,
        vignette), in greys; the deck maps it onto the card's palette like every other picture. Only CC0, public
        domain or CC BY (with --author). The search words are leak-scanned.

    gen_art.py --missing --work WORK [--json]
        The picture keys this deck needs (required_art_keys) that have neither a file nor a reason yet.

    gen_art.py jobs.json [OUT_DIR] [--work WORK] [--engine auto|codex|agy] [--timeout 240] [--parallel 3]
        Draws each job with the engines the user allowed (answers.engines, Codex first by default): `codex exec`
        and/or `agy -p`, each given the same house prompt word for word. A job that fails on one engine moves to the
        next; an engine that fails twice is dropped for the run. Each picture is checked (a real image, at least
        512 px, near square) and recorded (method codex-cli or antigravity-cli); a job no engine could make prints
        a FAILED line.

    gen_art.py --work WORK --looked KEY[,KEY...]
        After you looked at the pictures (one clear object, dark background, no text): marks them checked.

check.py imports required_art_keys(stats, profile) from here, so both agree on the list.

Privacy: this script lists PNG names under CODEX_HOME/generated_images and copies the one picture it records. It
never opens auth.json, accounts/, private/ or any other Codex or Gemini file. Briefs and search words are the only
text that leaves the machine, and each is first leak-scanned like the deck (check.py): text that names a project
folder, a home path, the account name or an email is refused. The private names come from WORK/stats.json.
"""

import argparse
import concurrent.futures as cf
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from lib import denied  # noqa: E402  (check.py is imported lazily: it imports this file)

# The one frame the cards use: a long-exposure, dreamlike photograph of one object on a dark
# ground. The deck recolours it with a gradient map, so the source colours don't matter.
# Keep in sync with references/art.md.
FRAMES = {
    "dreamlike": (
        "Image brief: {brief}, rendered as a dreamlike, ethereal photograph: the subject "
        "partly dissolves into soft blurred gradient light, long-exposure ghosting trails, "
        "heavy film grain, glowing edges, abstract and moody, single subject centred and "
        "clearly recognisable, plain dark background, high contrast between subject and "
        "background. No text, no letters, no logos, no numbers anywhere."
    ),
}

# Only for the CLI engines: where to save the picture. The image prompt itself is image_prompt(), unchanged.
WRAP = (
    "{tag}Use your image generation tool to create ONE square image. Give the tool the prompt between the "
    "<prompt> tags word for word: add nothing, remove nothing, change nothing. Then save the image as "
    "{path} (copy the generated file there) and reply only with that path.\n<prompt>{prompt}</prompt>"
)
ENGINES = {"codex": "codex-cli", "agy": "antigravity-cli"}          # engine -> manifest method
ENGINE_NAMES = {"codex": "Codex", "agy": "Antigravity"}
ENGINE_SLOTS = {"codex": 3, "agy": 2}                                # pictures at once per engine
DEFAULT_ENGINES = ["codex", "agy"]                                   # Codex draws better; Antigravity is the backup
MIN_SIDE = 512

KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
METHODS = ("host-tool", "codex-cli", "antigravity-cli", "gemini-cli", "stock", "drawn", "library")
LATEST_MAX_AGE = 30 * 60      # --latest: only a picture made in the last 30 minutes
TOOL_WORDS = ("generate_image, image, gpt-image, imagen, nano-banana, flux, fal, replicate, seedream, "
              "or an MCP server that makes images")


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def images_dir() -> Path:
    return codex_home() / "generated_images"


def snapshot() -> set:
    """Paths of every PNG under generated_images (names only, contents never read)."""
    root = images_dir()
    if not root.is_dir():
        return set()
    return {str(p) for p in root.rglob("*.png") if p.is_file()}


def default_work() -> Path:
    t = datetime.date.today()
    return Path.home() / ".ai-wrapped" / str(t.year if t.month > 1 else t.year - 1)  # as collect_all.py


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def emit_next(work, to_stderr=False):
    """The NEXT block (next.py, owned by Flow). JSON modes send it to stderr so stdout stays parseable."""
    sys.stdout.flush()
    try:
        from next import emit
        with contextlib.redirect_stdout(sys.stderr) if to_stderr else contextlib.nullcontext():
            emit(Path(work), "art")
    except Exception:
        pass


# ---------------------------------------------------------------- host

def detect_host() -> str:
    """Which agent runs us: codex, antigravity, claude, gemini, cursor, opencode or unknown (best effort, env only)."""
    e = os.environ
    if e.get("CODEX_THREAD_ID") or e.get("CODEX_SANDBOX") or e.get("CODEX_SESSION_ID"):
        return "codex"
    if e.get("ANTIGRAVITY_AGENT") or e.get("ANTIGRAVITY_CONVERSATION_ID"):
        return "antigravity"
    if e.get("CLAUDECODE"):
        return "claude"
    if e.get("GEMINI_CLI"):
        return "gemini"
    if e.get("CURSOR_TRACE_ID") or e.get("CURSOR_AGENT"):
        return "cursor"
    if e.get("OPENCODE"):
        return "opencode"
    return "unknown"


# ---------------------------------------------------------------- required keys + manifest

def required_art_keys(stats, profile) -> list:
    """The picture keys a deck with art on must cover, each with a file or a recorded reason.

    archetype, whew; proj-1 .. proj-min(5, projects in stats); topic-1 .. topic-k for the moonlighting rows (themes
    with 10+ prompts, at most 5) when that card is in profile.lineup; then the own "art" key of each wildcard in the
    lineup (a house picture such as "flame" needs nothing). check.py's required_art lists the same keys."""
    stats, profile = stats or {}, profile or {}
    lineup = profile.get("lineup") or []
    keys = ["archetype", "whew"]
    keys += [f"proj-{i}" for i in range(1, min(5, len(stats.get("projects") or [])) + 1)]
    if "moonlighting" in lineup:
        topics = stats.get("topics") or {}
        rows = sum(1 for n in topics.values() if isinstance(n, (int, float)) and n >= 10) if isinstance(topics, dict) else 0
        keys += [f"topic-{i}" for i in range(1, min(5, rows) + 1)]
    house = read_json(HERE.parent / "assets" / "art" / "index.json", {}) or {}
    for w in profile.get("wildcards") or []:
        k = w.get("art") if isinstance(w, dict) and w.get("id") in lineup else None
        if isinstance(k, str) and k.strip() and k.strip() not in house:
            keys.append(k.strip())
    return list(dict.fromkeys(keys))


def manifest_path(work: Path) -> Path:
    return work / "art" / "manifest.json"


def read_manifest(work: Path) -> dict:
    m = read_json(manifest_path(work), {})
    return m if isinstance(m, dict) else {}


def write_entry(work: Path, key: str, entry: dict):
    """Merge one key into the manifest; written to a temp file, then swapped in (never half-written)."""
    art = work / "art"
    art.mkdir(parents=True, exist_ok=True)
    m = read_manifest(work)
    m[key] = entry
    fd, tmp = tempfile.mkstemp(prefix=".manifest-", suffix=".json", dir=art)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(m, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, manifest_path(work))


def entry_done(work: Path, e) -> bool:
    if not isinstance(e, dict):
        return False
    if e.get("file") and (work / e["file"]).is_file():
        return True
    return bool(str(e.get("reason") or "").strip())


def missing_keys(work: Path):
    """-> (required keys, the ones with neither a file nor a reason). Needs WORK/stats.json."""
    stats = read_json(work / "stats.json")
    if not isinstance(stats, dict):
        raise ValueError(f"no stats.json in {work}: run aggregate.py first")
    req = required_art_keys(stats, read_json(work / "profile.json", {}))
    m = read_manifest(work)
    return req, [k for k in req if not entry_done(work, m.get(k))]


def insight_count(work: Path):
    p = read_json(work / "profile.json", {})
    ins = p.get("insights") if isinstance(p, dict) else None
    return len(ins) if isinstance(ins, list) else None


def check_from(n, work: Path):
    """None when fine, else a plain error."""
    if n is None:
        return None
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        return f"from must be an insight index (0, 1, 2 ...), got {n!r}"
    have = insight_count(work)
    if have is not None and n >= have:
        return f"from {n}: profile.insights has only {have} entries (0 to {have - 1})"
    return None


# ---------------------------------------------------------------- --record

def sniff(path: Path):
    with open(path, "rb") as f:
        head = f.read(12)
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"GIF8"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def image_size(path: Path):
    """(width, height) from a PNG, JPEG, GIF or WebP header, or None. Reads only the header bytes."""
    import struct
    with open(path, "rb") as f:
        b = f.read(64 * 1024)
    try:
        if b.startswith(b"\x89PNG\r\n\x1a\n"):
            return struct.unpack(">II", b[16:24])
        if b.startswith(b"GIF8"):
            return struct.unpack("<HH", b[6:10])
        if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
            if b[12:16] == b"VP8X":
                return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
            if b[12:16] == b"VP8L":
                v = int.from_bytes(b[21:25], "little")
                return 1 + (v & 0x3FFF), 1 + ((v >> 14) & 0x3FFF)
            if b[12:16] == b"VP8 ":
                w, h = struct.unpack("<HH", b[26:30])
                return w & 0x3FFF, h & 0x3FFF
        if b.startswith(b"\xff\xd8"):
            i = 2
            while i + 9 < len(b):
                if b[i] != 0xFF:
                    i += 1
                    continue
                m = b[i + 1]
                if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", b[i + 5:i + 9])
                    return w, h
                if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                    i += 2
                    continue
                i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    except struct.error:
        return None
    return None


def picture_problem(path: Path):
    """None when a drawn picture is fit for a card: a real image, at least 512 px, near square. Else a plain reason."""
    kind = sniff(path)
    if not kind:
        return "it is not an image (PNG, JPEG, WebP or GIF)"
    size = image_size(path)
    if not size:
        return f"its size can't be read ({kind})"
    w, h = size
    if min(w, h) < MIN_SIDE:
        return f"it is too small ({w}x{h}; at least {MIN_SIDE} px a side)"
    if not 0.75 <= w / h <= 1.34:
        return f"it is not square enough ({w}x{h})"
    return None


def sha1(path: Path) -> str:
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()


def latest_image(work: Path) -> Path:
    """The newest PNG under generated_images made in the last 30 minutes, not already recorded for another key.
    Inside Codex, the folder of this session (CODEX_THREAD_ID / CODEX_SESSION_ID) is preferred."""
    root = images_dir()
    if not root.is_dir():
        raise ValueError(f"no {root} folder: no picture was made here. Pass --file PATH instead.")
    pngs = [Path(p) for p in snapshot()]
    for sid in (os.environ.get("CODEX_THREAD_ID"), os.environ.get("CODEX_SESSION_ID")):
        mine = [p for p in pngs if sid and p.parent.name == sid]
        if mine:
            pngs = mine
            break
    now = time.time()
    fresh = sorted((p for p in pngs if now - p.stat().st_mtime <= LATEST_MAX_AGE), key=lambda p: p.stat().st_mtime, reverse=True)
    if not fresh:
        raise ValueError(f"no picture under {root} from the last 30 minutes. Make it first, or pass --file PATH.")
    pick = fresh[0]
    taken = {e.get("sha1"): k for k, e in read_manifest(work).items() if isinstance(e, dict) and e.get("sha1")}
    skip = set((read_json(work / "art" / "probe.json", {}) or {}).get("skip") or [])
    fresh = [p for p in fresh if sha1(p) not in skip]  # the --check test picture is never a real one
    if not fresh:
        raise ValueError("the only new picture is the --check test picture. Make this key's picture first, or pass --file PATH.")
    pick = fresh[0]
    h = sha1(pick)
    if h in taken:
        raise ValueError(f"the newest picture is already recorded as '{taken[h]}'. Make this key's picture first, "
                         "or pass --file PATH.")
    return pick


MAX_BYTES = 4 * 1024 * 1024   # a recorded picture or stock photo: 4 MB at most
SVG_BAD_TAGS = {"script", "foreignobject", "iframe", "embed", "object", "audio", "video", "text", "tspan", "textpath"}
EXTERNAL_URL = re.compile(r"url\(\s*['\"]?\s*(?!#|data:image/)", re.I)


def is_svg(path: Path) -> bool:
    with open(path, "rb") as f:
        head = f.read(2048).lstrip(b"\xef\xbb\xbf \t\r\n")
    return head.startswith(b"<svg") or (head.startswith((b"<?xml", b"<!--")) and b"<svg" in head)


def svg_problem(path: Path):
    """None when the SVG is safe to put in a shared deck, else a plain reason. Refuses scripts, on* handlers,
    links out (only #ids and data:image/ URIs), DOCTYPE/entities, foreign HTML, and text (the house rule)."""
    import xml.etree.ElementTree as ET
    raw = path.read_text(encoding="utf-8", errors="replace")
    if re.search(r"<!DOCTYPE|<!ENTITY", raw, re.I):
        return "it has a DOCTYPE or ENTITY"
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        return f"it is not valid SVG XML ({e})"
    local = lambda s: s.rsplit("}", 1)[-1].lower()
    if local(root.tag) != "svg":
        return "the root element is not <svg>"
    for el in root.iter():
        tag = local(el.tag)
        if tag in SVG_BAD_TAGS:
            return f"it has a <{tag}> element" + (" (no text in pictures)" if tag in ("text", "tspan", "textpath") else "")
        if tag == "style" and el.text and (EXTERNAL_URL.search(el.text) or "@import" in el.text.lower()):
            return "its <style> loads something from outside"
        for k, v in el.attrib.items():
            name, val = local(k), (v or "").strip()
            if name.startswith("on"):
                return f"it has an event handler ({name})"
            if "javascript:" in val.lower():
                return "it has a javascript: link"
            if name in ("href", "src") and not (val.startswith("#") or val.lower().startswith("data:image/")):
                return "it links outside the file (only #ids and data:image/ are allowed)"
            if EXTERNAL_URL.search(val):
                return "it loads something from outside with url()"
    return None


def record(work: Path, key: str, file=None, latest=False, reason=None, method=None, frm=None) -> int:
    if not KEY_RE.match(key or ""):
        return fail(f"key must be lowercase letters, digits, - or _: {key!r}")
    err = check_from(frm, work)
    if err:
        return fail(err)

    if reason is not None:
        if not reason.strip():
            return fail("--reason is empty. Say why this key has no custom picture.")
        write_entry(work, key, {"method": method or "library", "file": None, "reason": reason.strip(), "from": frm,
                                "at": now_iso()})
        print(f"recorded {key}: no custom picture ({reason.strip()}). The deck uses a bundled picture for it.")
        return 0

    try:
        src = latest_image(work) if latest else Path(file).expanduser()
    except ValueError as e:
        return fail(str(e))
    if denied(src):
        return fail("that path looks like a credential file; it is never read")
    if not src.is_file():
        return fail(f"no file at {src}")
    if src.stat().st_size > MAX_BYTES:
        return fail(f"{src.name} is over 4 MB. Use a smaller picture.")
    kind = "svg" if is_svg(src) else sniff(src)
    if not kind:
        return fail(f"{src.name} is not an image (PNG, JPEG, WebP, GIF or SVG). Nothing recorded.")
    if kind == "svg":
        why = svg_problem(src)
        if why:
            return fail(f"{src.name} refused: {why}. Nothing recorded.")
        method = method or "drawn"
    else:
        why = picture_problem(src)
        if why:
            return fail(f"{src.name} refused: {why}. Make it again as one square picture. Nothing recorded.")

    art = work / "art"
    art.mkdir(parents=True, exist_ok=True)
    dest = art / f"{key}.{'svg' if kind == 'svg' else 'png'}"
    if kind not in ("png", "svg"):  # convert to PNG when sips (macOS) can; else keep the real format under its own extension
        ok = False
        if shutil.which("sips"):
            r = subprocess.run(["sips", "-s", "format", "png", str(src), "--out", str(dest)], capture_output=True)
            ok = r.returncode == 0 and dest.is_file() and sniff(dest) == "png"
        if not ok:
            dest = art / f"{key}.{kind}"
            shutil.copyfile(src, dest)
    elif not (dest.exists() and os.path.samefile(src, dest)):
        shutil.copyfile(src, dest)
    return finish(work, key, dest, {"method": method or "host-tool", "from": frm})


def finish(work: Path, key: str, dest: Path, entry: dict) -> int:
    rel = dest.relative_to(work).as_posix()
    write_entry(work, key, dict(entry, file=rel, reason=None, sha1=sha1(dest), at=now_iso()))
    frm = entry.get("from")
    print(f"recorded {key}: {rel} ({entry['method']}{'' if frm is None else f', insight {frm}'})")
    print("build.py reads it from art/manifest.json; profile.json needs no change.")
    if frm is None:
        print("note: add --from N next time (the profile.insights index this picture is about).")
    return 0


# ---------------------------------------------------------------- --stylize (stock photo + gradient map)

PUBLIC = re.compile(r"^(cc0|pdm|pd|public[\s-]?domain|cc[\s-]?0)(\s.*)?$", re.I)
CC_BY = re.compile(r"^(cc[\s-]?)?by([\s-]?\d(\.\d)?)?$", re.I)


def gradient_svg(data: bytes, mime: str, meta: dict) -> str:
    """A square SVG in the house look, in greys: the photo (base64) gets long-exposure ghost trails and a soft glow,
    is turned to luminance with deeper darks, then film grain and a dark vignette. The deck applies the card's
    gradient map, as it does for every picture, so the colours are mapped once."""
    import base64
    from xml.sax.saxutils import escape
    note = escape(" · ".join(f"{k}: {v}" for k, v in meta.items() if v))
    fade = lambda src, a, out: (f'<feComponentTransfer in="{src}" result="{out}"><feFuncA type="linear" slope="{a}"/>'
                                '</feComponentTransfer>\n')
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">\n'
        f"<title>{note}</title>\n"
        '<defs><filter id="gm" color-interpolation-filters="sRGB" x="0" y="0" width="100%" height="100%">\n'
        # long-exposure ghosting: two blurred, shifted copies and a wide glow, screened over a softened photo
        '<feGaussianBlur in="SourceGraphic" stdDeviation="1.5" result="base"/>\n'
        '<feGaussianBlur in="SourceGraphic" stdDeviation="12" result="soft"/>\n'
        '<feOffset in="soft" dx="-64" dy="8" result="g1"/>\n'
        '<feOffset in="soft" dx="48" dy="-14" result="g2"/>\n'
        '<feGaussianBlur in="SourceGraphic" stdDeviation="42" result="wide"/>\n'
        + fade("g1", .6, "g1a") + fade("g2", .45, "g2a") + fade("wide", .55, "wa") +
        '<feBlend in="g1a" in2="base" mode="screen" result="m1"/>\n'
        '<feBlend in="g2a" in2="m1" mode="screen" result="m2"/>\n'
        '<feBlend in="wa" in2="m2" mode="screen" result="m3"/>\n'
        # luminance and deeper darks (the deck adds the palette)
        '<feColorMatrix in="m3" type="matrix" values=".2126 .7152 .0722 0 0 .2126 .7152 .0722 0 0 .2126 .7152 .0722 0 0 0 0 0 1 0"/>\n'
        '<feComponentTransfer result="mapped"><feFuncR type="gamma" exponent="2"/><feFuncG type="gamma" exponent="2"/>'
        '<feFuncB type="gamma" exponent="2"/></feComponentTransfer>\n'
        # film grain
        '<feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="7" result="noise"/>\n'
        '<feColorMatrix in="noise" type="matrix" values=".33 .33 .33 0 0 .33 .33 .33 0 0 .33 .33 .33 0 0 0 0 0 0 .16" result="grain"/>\n'
        '<feBlend in="grain" in2="mapped" mode="overlay"/></filter>\n'
        '<radialGradient id="vg" cx="50%" cy="50%" r="72%"><stop offset="45%" stop-color="#000" stop-opacity="0"/>'
        '<stop offset="100%" stop-color="#000" stop-opacity=".92"/></radialGradient></defs>\n'
        f'<image width="1024" height="1024" preserveAspectRatio="xMidYMid slice" filter="url(#gm)" '
        f'href="data:{mime};base64,{base64.b64encode(data).decode()}"/>\n'
        '<rect width="1024" height="1024" fill="url(#vg)"/>\n'
        "</svg>\n"
    )


def stylize(work: Path, key: str, file, palette, source, license_, author=None, query=None, frm=None) -> int:
    if not KEY_RE.match(key or ""):
        return fail(f"key must be lowercase letters, digits, - or _: {key!r}")
    err = check_from(frm, work)
    if err:
        return fail(err)
    lic = (license_ or "").strip()
    by = CC_BY.match(lic)
    if not (PUBLIC.match(lic) or by):
        return fail(f"licence {lic!r} is not allowed. Use only CC0, public domain or CC BY (no SA, NC or ND).")
    lic = ("CC BY " + by.group(2).strip(" -")).strip() if by and by.group(2) else "CC BY" if by else \
        "CC0" if re.match(r"(?i)^cc[\s-]?0", lic) else "Public domain"
    if by and not (author or "").strip():
        return fail("a CC BY photo needs --author NAME (the attribution)")
    if not re.match(r"^https?://\S+$", source or ""):
        return fail("--source must be the photo's web page (http or https)")
    if not (query or "").strip():
        return fail('--query "WORDS" is required: the words you searched (they are checked for private names)')
    _, refused = screen([{"key": key, "brief": query}], work)
    if refused:
        return fail("the search words name something private. Search again with plain object words.")
    src = Path(file).expanduser()
    if denied(src) or not src.is_file():
        return fail(f"no photo at {src}")
    if src.stat().st_size > MAX_BYTES:
        return fail(f"{src.name} is over 4 MB. Download a smaller size.")
    kind = sniff(src)
    if kind not in ("png", "jpg", "webp"):
        return fail(f"{src.name} is not a JPEG, PNG or WebP photo")
    data, mime = src.read_bytes(), {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}[kind]
    if shutil.which("sips"):  # smaller deck: 1024 px JPEG when macOS can make one
        tmp = Path(tempfile.mkdtemp(prefix="aiw-"))
        try:
            out = tmp / "a.jpg"
            r = subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "80", "-Z", "1024", str(src),
                                "--out", str(out)], capture_output=True)
            if r.returncode == 0 and out.is_file() and sniff(out) == "jpg":
                data, mime = out.read_bytes(), "image/jpeg"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    meta = {"photo": source, "licence": lic, "author": (author or "").strip() or None}
    dest = work / "art" / f"{key}.svg"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(gradient_svg(data, mime, meta), encoding="utf-8")
    if palette:
        print("note: --palette is no longer needed; the deck colours every picture with its card's palette.")
    return finish(work, key, dest, {"method": "stock", "from": frm, "source": source, "license": lic,
                                    "author": meta["author"], "query": query.strip()})


def now_iso() -> str:
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def fail(msg) -> int:
    print(f"[gen_art] error: {msg}", file=sys.stderr)
    return 2


# ---------------------------------------------------------------- --check (the ladder)

def codex_cli_state() -> dict:
    """Codex CLI installed and logged in with ChatGPT? Runs only `codex --version` and `codex login status`."""
    exe = shutil.which("codex")
    out = {"codex": bool(exe), "path": exe, "version": None, "login": "none", "note": ""}
    if not exe:
        out["note"] = "not installed"
        return out
    try:
        v = subprocess.run([exe, "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=20)
        out["version"] = (v.stdout or v.stderr).strip() or None
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        s = subprocess.run([exe, "login", "status"], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
        text = (s.stdout + "\n" + s.stderr).lower()
    except (OSError, subprocess.TimeoutExpired):
        out["login"], out["note"] = "unknown", "`codex login status` did not answer"
        return out
    if "chatgpt" in text and "not logged" not in text:
        out["login"] = "chatgpt"
    elif "api key" in text or "api_key" in text:
        out["login"], out["note"] = "api_key", "logged in with an API key, which can't make pictures; `codex login` with ChatGPT"
    elif "not logged" in text:
        out["note"] = "not logged in; run `codex login` (ChatGPT Plus or higher)"
    else:
        out["login"], out["note"] = "unknown", "could not read `codex login status`"
    return out


def gemini_state() -> dict:
    """gemini on PATH and a nanobanana extension folder? Lists folder names only, opens no Gemini file."""
    ext = Path.home() / ".gemini" / "extensions"
    names = [p.name for p in ext.iterdir() if p.is_dir() and "nanobanana" in p.name.lower()] if ext.is_dir() else []
    return {"gemini": bool(shutil.which("gemini")), "nanobanana": bool(names)}


HOST_NOTES = {
    "claude": "Claude Code has no built-in image tool: look for an image MCP in your tool list",
    "gemini": "Gemini CLI: the nanobanana extension's image tool, if it is in your tool list",
    "cursor": "Cursor: an image tool from an MCP server, if it is in your tool list",
    "opencode": "OpenCode: an image tool from an MCP server, if it is in your tool list",
}
BUILT_IN = {"codex": "image_gen.imagegen (or write $imagegen)", "antigravity": "generate_image"}
SETUP_QUESTION = ("Do you have ChatGPT Plus or higher? I can set up Codex to draw your pictures: install it with "
                  "`npm i -g @openai/codex`, then you sign in with `codex login`.")
RUNG_NAMES = {1: "your own image tool", 2: "Codex CLI from gen_art.py", 3: "Antigravity CLI from gen_art.py",
              4: "Gemini CLI + nanobanana", 5: "offer to set up Codex", 6: "stock photo, house look",
              7: "draw it yourself (SVG)", 8: "bundled pictures"}
NO = (False, "no", "declined", "skip")


def agy_state() -> dict:
    """Antigravity CLI installed and signed in? Runs only `agy usage` (quota lines), never opens its files."""
    exe = shutil.which("agy")
    out = {"agy": bool(exe), "signed_in": False, "left": None, "note": "not installed" if not exe else ""}
    if not exe:
        return out
    try:
        r = subprocess.run([exe, "usage"], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
        text = r.stdout + "\n" + r.stderr
    except (OSError, subprocess.TimeoutExpired):
        out["note"] = "`agy usage` did not answer"
        return out
    left = [int(x) for x in re.findall(r"(\d{1,3})%", text)]
    if r.returncode == 0 and left:
        out.update(signed_in=True, left=min(left))
        out["note"] = f"signed in; {min(left)}% of its allowance left" + (" (low: a few pictures at most)" if min(left) < 10 else "")
    else:
        out["note"] = "not signed in: the user runs `agy` once and signs in"
    return out


def allowed_engines(answers: dict) -> list:
    """The CLI engines the user allowed, in their order (answers.engines). Older runs: Codex, then Antigravity."""
    e = answers.get("engines")
    if not isinstance(e, list):
        return list(DEFAULT_ENGINES)
    return [x for x in e if x in ENGINES]


def ladder(work: Path, probe=True) -> dict:
    """Eight rungs, best first, each with a status: yes / check / maybe / ask / do / no. No picture is spent here:
    the first real job is the test, and gen_art.py jobs falls back to the next engine by itself."""
    host = detect_host()
    answers = read_json(work / "answers.json", {})
    answers = answers if isinstance(answers, dict) else {}
    allowed = allowed_engines(answers)
    rungs = []

    def rung(method, status, note):
        rungs.append({"rung": len(rungs) + 1, "method": method, "status": status, "note": note})

    # 1: the host's own image tool
    if host in BUILT_IN:
        rung("host-tool", "yes", f"you are inside {host.capitalize()}: {BUILT_IN[host]} is built in")
    else:
        rung("host-tool", "check", f"{HOST_NOTES.get(host, 'look in your tool list')}: {TOOL_WORDS}")

    # 2: the Codex CLI from this script
    cx = {"codex": bool(shutil.which("codex")), "login": None}
    if host == "codex":
        rung("codex-cli", "no", "inside Codex a nested `codex exec` has no network and can't write ~/.codex; never run jobs here")
    elif not cx["codex"]:
        rung("codex-cli", "no", "Codex CLI not installed")
    else:
        st = codex_cli_state()
        cx.update(login=st["login"], version=st["version"])
        if st["login"] != "chatgpt":
            rung("codex-cli", "no", st["note"])
        elif "codex" not in allowed:
            rung("codex-cli", "no", "the user did not choose Codex for pictures (answers.engines)")
        else:
            rung("codex-cli", "yes", "signed in with ChatGPT; the first picture is the test")

    # 3: the Antigravity CLI from this script (its agent draws with generate_image)
    ag = agy_state()
    if host == "antigravity":
        rung("antigravity-cli", "no", "inside Antigravity: use your own generate_image tool, not a second agy")
    elif not ag["agy"] or not ag["signed_in"]:
        rung("antigravity-cli", "no", "Antigravity CLI (agy): " + ag["note"])
    elif "agy" not in allowed:
        rung("antigravity-cli", "no", "the user did not choose Antigravity for pictures (answers.engines)")
    else:
        rung("antigravity-cli", "yes", ag["note"] + "; the first picture is the test")

    # 4: Gemini CLI + nanobanana
    g = gemini_state()
    if g["gemini"] and g["nanobanana"]:
        rung("gemini-cli", "maybe", "installed, not tested here (it needs its own Gemini API key)")
    else:
        rung("gemini-cli", "no", "Gemini CLI with the nanobanana extension is not installed")

    # 5: offer to set up Codex (the user signs in themselves)
    st = {r["method"]: r["status"] for r in rungs}
    if host in BUILT_IN:
        rung("setup", "no", f"not needed inside {host.capitalize()}")
    elif "yes" in (st["codex-cli"], st["antigravity-cli"]):
        rung("setup", "no", "an engine is ready")
    elif answers.get("art_setup") in NO:
        rung("setup", "no", "the user said no to setting up Codex")
    elif answers.get("art_setup") != "yes" and answers.get("engines") == []:
        rung("setup", "no", "the user chose no drawing engine (answers.engines)")
    elif cx["codex"] and cx["login"] == "chatgpt":
        rung("setup", "no", "Codex is set up, but the user did not choose it")
    elif answers.get("art_setup") == "yes":
        rung("setup", "do", "the user said yes: " + ("" if cx["codex"] else "install Codex, then ") + "they sign in with `codex login`")
    else:  # never a question mid-run: the receipt says how to add Codex next time
        rung("setup", "no", "not offered mid-run; the user can ask for it (they sign in with `codex login` themselves)")

    # 6: stock photo, only with the user's yes to online search
    if answers.get("stock") is True:
        rung("stock", "yes", "the user allowed online search: CC0, public domain or CC BY photos, generic search words only")
    else:
        rung("stock", "no", "the user did not allow online search (answers.stock)")

    rung("drawn", "yes", "write a simple SVG yourself: one object, no text")
    rung("library", "yes", "last: only with a reason recorded per key")

    st = {r["method"]: r["status"] for r in rungs}
    ready = [e for e in allowed if st[ENGINES[e]] == "yes"]
    if host in BUILT_IN:
        use = "host-tool"
    elif ready:
        use = ENGINES[ready[0]]
    else:
        use = next(m for m, ok in (("gemini-cli", ("maybe",)), ("setup", ("ask", "do")), ("stock", ("yes",)), ("drawn", ("yes",)))
                   if st[m] in ok)
    return {"host": host, "first": "host-tool" if host in BUILT_IN else "host-tool-if-listed", "use": use,
            "engines": ready, "rungs": rungs, "image_gen_ready": bool(ready),
            "setup_question": SETUP_QUESTION if st["setup"] == "ask" else None,
            "codex": cx, "antigravity": ag, "gemini": g, "generated_images_dir": str(images_dir()), "work": str(work)}


def engine_line(engines: list) -> str:
    names = [ENGINE_NAMES[e] for e in engines]
    return names[0] + (f" ({', '.join(names[1:])} as backup)" if names[1:] else "")


def steps(r: dict) -> list:
    """The one recommended next action, as exact plain lines."""
    py = f"python3 {HERE / 'gen_art.py'}"
    W = r["work"]
    jobs = f"{W}/art/jobs.json"
    rec = f"{py} --work {W} --record KEY"
    head = [f"Write {jobs}: one job per key that `{py} --missing --work {W}` lists,",
            '  each {"key", "from": <insight index>, "brief"}; the brief turns a habit, number or phrase from this person into one object.',
            f"Then: {py} {jobs} --prompts --work {W}   (prints key, from and the house prompt to send, word for word)"]
    look = [f"Look at every new picture yourself: one clear object, dark background, no text or letters. A bad one: make it",
            "  again once (same prompt), else go down the ladder for that key. Then mark the good ones:",
            f"  {py} --work {W} --looked KEY,KEY,..."]
    tail = [f"Last: {py} --missing --work {W}   (must list nothing)",
            "A key no rung could make: " + rec + ' --reason "why" (bundled picture), and tell the user.']
    if r["host"] in BUILT_IN:
        tool = BUILT_IN[r["host"]]
        save = (f"  2. {rec} --latest --method host-tool --from N" if r["host"] == "codex" else
                f"  2. save it as {W}/art/incoming/KEY.png, then {rec} --file {W}/art/incoming/KEY.png --method host-tool --from N")
        return [f"USE rung 1: your own image tool, {tool}. Do not run gen_art.py jobs here.",
                "If no image tool shows, search your tools for 'image' first (it may be deferred).", *head,
                "For each job, one at a time:",
                f"  1. call {tool.split(' ')[0]} with that prompt exactly as printed (one square picture);", save,
                *look, *tail]
    use = r["use"]
    n = next(x["rung"] for x in r["rungs"] if x["method"] == use)
    if use in ("codex-cli", "antigravity-cli"):
        k = len(r["engines"])
        return ["USE the drawing engines from this script: " + engine_line(r["engines"]) + ".", *head[:2],
                f"Tell the user one line first, like \"Drawing N pictures with {engine_line(r['engines'])}, about M minutes.\"",
                f"Then: {py} {jobs} --work {W}",
                "  It sends the house prompt to " + ("each engine in turn; a picture that fails on one goes to the next" if k > 1
                                                    else "the engine (one retry)") + ", checks each file, records it,",
                "  and prints one line per picture. Read every FAILED line.", *look, *tail]
    out = ["USE rung 1 if your tool list has an image tool. It is the best path:", *head,
           "  For each job: call your image tool with that prompt exactly as printed (one square picture), save the file, then",
           f"  {rec} --file PATH --method host-tool --from N",
           f"No image tool? USE rung {n} ({RUNG_NAMES[n]}):"]
    if use == "gemini-cli":
        out += ["  Gemini CLI with nanobanana, if it works (not tested here): for each prompt,",
                "  gemini --yolo -p '/generate \"PROMPT\"', find the new PNG it saved (often ./nanobanana-output/), then",
                f"  {rec} --file PATH --method gemini-cli --from N",
                "  If it fails, run --check again with answers.art_setup recorded, or go down the ladder."]
    elif use == "setup":
        if r["setup_question"]:
            out += ["  ASK the user, then wait for the answer:", f"  \"{SETUP_QUESTION}\"",
                    "  Record it: python3 " + str(HERE / "next.py") + f" --work {W} --record art_setup '<yes|no>'"]
        else:
            out += ["  The user already said yes to setting up Codex."]
        out += ["  On yes: if `codex` is missing, run `npm i -g @openai/codex` yourself; then the user runs `codex login`",
                "  in their own terminal (never sign in for them). On no: run --check again; it moves down the ladder.",
                f"  Then: {py} --check --work {W}"]
    elif use == "stock":
        out += ["  Search with plain object words from the brief only (never a project, name, place or company):",
                "  https://api.openverse.org/v1/images/?q=WORDS&license=cc0,pdm,by (no key), Wikimedia Commons, or your web search.",
                "  Add \"black background\" to the words. Pick one object near the middle on a dark, plain background;",
                "  skip bright busy scenes. Keep only CC0, public domain or CC BY (note the author). Download it, then:",
                f"  {py} --work {W} --stylize KEY --file PHOTO --source URL --license by --author NAME "
                "--query \"WORDS\" --from N"]
    else:
        out += ["  Write a simple SVG yourself: square viewBox, one object, flat shapes in greys (dark ground, mid-grey",
                "  object, light highlights; the deck recolours by brightness), no text, no scripts, no links. Then:",
                f"  {rec} --file KEY.svg --method drawn --from N"]
    return out + (look if use == "gemini-cli" else []) + tail


def print_ladder(r: dict):
    print("AI Wrapped pictures: what can draw here")
    print(f"host: {r['host']}")
    for x in r["rungs"]:
        print(f"  {x['rung']}. {RUNG_NAMES[x['rung']]:<27} {x['status'].upper():<7} {x['note']}")
    print()
    for line in steps(r):
        print(line)


# ---------------------------------------------------------------- jobs

def image_prompt(job: dict) -> str:
    """Frame + brief: what an image tool gets."""
    frame = job.get("frame") or "dreamlike"
    tmpl = FRAMES.get(frame, frame)
    if "{brief}" not in tmpl:
        raise ValueError(f"unknown frame {frame!r} (use {', '.join(FRAMES)} or text with {{brief}})")
    return tmpl.replace("{brief}", job["brief"].strip().rstrip("."))


def load_jobs(path: str, work: Path) -> list:
    jobs = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(jobs, list):
        raise ValueError("jobs file must be a JSON list")
    seen = set()
    for j in jobs:
        if not isinstance(j, dict) or not j.get("key"):
            raise ValueError(f"each job needs a key and a brief: {j!r}")
        if not isinstance(j.get("brief"), str) or not j["brief"].strip():
            raise ValueError(f"job '{j['key']}' has an empty brief. Write one object from this person's data.")
        if not KEY_RE.match(j["key"]):
            raise ValueError(f"key must be lowercase letters, digits, - or _: {j['key']!r}")
        if j["key"] in seen:
            raise ValueError(f"duplicate key {j['key']!r}")
        seen.add(j["key"])
        err = check_from(j.get("from"), work)
        if err:
            raise ValueError(f"job '{j['key']}': {err}")
        if j.get("from") is None:
            print(f"[gen_art] {j['key']}: warn, no \"from\" (the insight this picture is about)", file=sys.stderr)
        image_prompt(j)  # validates the frame
    return jobs


def cli_prompt(job: dict, engine: str, path: Path) -> str:
    """What a CLI engine gets: where to save, then the house prompt untouched."""
    return WRAP.format(tag="$imagegen " if engine == "codex" else "", path=path, prompt=image_prompt(job))


class Runner:
    """Draws jobs with the CLI engines in the user's order. A job that fails on one engine moves to the next; an
    engine that fails twice is dropped for the rest of the run (no sign-in, no quota, no network)."""

    def __init__(self, out: Path, timeout: int, engines: list):
        self.out = out
        self.logs = out / "logs"
        self.logs.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        self.engines = list(engines)
        self.lock = threading.Lock()
        self.claimed = set()   # generated_images paths already assigned to a job
        self.baseline = snapshot()
        self.fails = {e: 0 for e in self.engines}
        self.slots = {e: threading.BoundedSemaphore(ENGINE_SLOTS[e]) for e in self.engines}
        self.proven = set()                                    # engines that made a picture in this run
        self.trial = {e: threading.Lock() for e in self.engines}  # until then, one job at a time tries it

    def live(self):
        with self.lock:
            return [e for e in self.engines if self.fails[e] < 2]

    def _find_image(self, key: str, tmp: Path, before: set, log_text: str, engine: str):
        # 1. The picture the engine was asked to save in its own temp folder (any image format).
        named = tmp / f"{key}.png"
        if named.is_file() and sniff(named):
            return named, "workdir"
        pics = sorted((p for p in tmp.rglob("*") if p.is_file() and sniff(p)), key=lambda p: p.stat().st_mtime, reverse=True)
        if pics:
            return pics[0], "workdir"
        if engine != "codex":
            return None, "no image saved"
        with self.lock:
            fresh = [p for p in snapshot() - before - self.baseline - self.claimed]
            # 2. A new PNG inside the session folder this job's log names.
            ids = set(UUID_RE.findall(log_text.lower()))
            mine = [p for p in fresh if Path(p).parent.name.lower() in ids]
            if mine:
                pick = max(mine, key=lambda p: os.path.getmtime(p))
                self.claimed.add(pick)
                return Path(pick), "generated_images (session match)"
            # No session match: don't guess. A lone new image may come from another Codex session the user runs at the
            # same time, and it would end up in a deck they share.
        return None, f"no image found ({len(fresh)} unattributed new images)"

    def command(self, engine: str, tmp: Path, prompt: str) -> list:
        if engine == "codex":
            return [shutil.which("codex") or "codex", "exec", "--enable", "image_generation", "-s", "workspace-write",
                    "--skip-git-repo-check", "-C", str(tmp), prompt]
        return [shutil.which("agy") or "agy", "-p", prompt, "--print-timeout", f"{self.timeout}s"]

    def attempt(self, job: dict, n: int, engine: str = "codex"):
        key = job["key"]
        tmp = Path(tempfile.mkdtemp(prefix=f"aiw-{key}-"))
        prompt = cli_prompt(job, engine, tmp / f"{key}.png")
        log_path = self.logs / f"{key}.{engine}.attempt{n}.log"
        before = snapshot() if engine == "codex" else set()
        cmd = self.command(engine, tmp, prompt)
        t0 = time.time()
        status = "ok"
        try:
            with self.slots.get(engine) or contextlib.nullcontext(), open(log_path, "w", encoding="utf-8") as log:
                log.write(f"# job {key} attempt {n} engine {engine}\n# prompt: {prompt}\n\n")
                log.flush()
                proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                        cwd=str(tmp), start_new_session=True)
                try:
                    proc.wait(timeout=self.timeout + 15)
                except subprocess.TimeoutExpired:
                    status = f"timeout after {self.timeout}s"
                    if os.name == "nt":  # no process groups on Windows
                        proc.kill()
                        proc.wait()
                    else:
                        try:
                            os.killpg(proc.pid, signal.SIGTERM)
                            proc.wait(timeout=10)
                        except (ProcessLookupError, subprocess.TimeoutExpired):
                            try:
                                os.killpg(proc.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            proc.wait()
            if status == "ok" and proc.returncode != 0:
                status = f"{engine} exited {proc.returncode}"
            log_text = log_path.read_text(encoding="utf-8", errors="replace")
            img, how = self._find_image(key, tmp, before, log_text, engine)
            if img is None:
                return None, status if status != "ok" else how
            why = picture_problem(img)
            if why:
                return None, f"bad picture: {why}"
            dest = self.out / f"{key}.png"
            if sniff(img) == "png" or not shutil.which("sips"):
                dest = dest if sniff(img) == "png" else self.out / f"{key}.{sniff(img)}"
                shutil.copyfile(img, dest)
            else:
                subprocess.run(["sips", "-s", "format", "png", str(img), "--out", str(dest)], capture_output=True)
                if sniff(dest) != "png":
                    dest = self.out / f"{key}.{sniff(img)}"
                    shutil.copyfile(img, dest)
            return {"key": key, "file": str(dest), "source": how, "engine": engine,
                    "seconds": round(time.time() - t0, 1)}, None
        except OSError as e:
            return None, f"error: {e}"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def run(self, job: dict):
        reasons, path, n = [], [], 0
        tries = self.live()
        if len(tries) == 1:
            tries = tries * 2   # one engine: one retry
        for engine in tries:
            if engine not in self.live():
                continue
            n += 1
            with contextlib.nullcontext() if engine in self.proven else self.trial[engine]:
                if engine not in self.live():  # dropped while this job waited for its turn
                    continue
                res, err = self.attempt(job, n, engine)
                if res:
                    self.proven.add(engine)
            if res:
                res["attempts"] = n
                res["path"] = path
                return res, None
            spent = re.search(r"timeout|usage limit|rate limit|quota|not logged|sign in", str(err), re.I)
            with self.lock:
                self.fails[engine] = 2 if spent else self.fails[engine] + 1
                dropped = self.fails[engine] == 2
            reasons.append(f"{ENGINE_NAMES[engine]}: {err}")
            path.append(f"{ENGINE_NAMES[engine]} {err}")
            if dropped:
                print(f"[gen_art] {ENGINE_NAMES[engine]} " + ("is out of time or allowance" if spent else "failed twice")
                      + ": not used for the rest of this run", file=sys.stderr)
        if not n:
            reasons.append("every engine was dropped after failing twice")
        return None, {"key": job["key"], "reason": "; ".join(reasons),
                      "logs": str(self.logs / f"{job['key']}.*.log")}


def screen(jobs: list, work: Path) -> tuple:
    """Leak-scan every brief against the user's private names. -> (jobs that may be sent, refused [{key, reason}])."""
    from check import leak_scan, private_tokens  # here, not at the top: check.py imports this file
    S = read_json(work / "stats.json")
    if not isinstance(S, dict):
        print(f"[gen_art] no stats.json at {work}; pass --work", file=sys.stderr)
        sys.exit(2)
    hard, soft = private_tokens(S)
    ok, refused = [], []
    for j in jobs:
        errs, warns = [], []
        frame = j.get("frame") or "dreamlike"
        text = j["brief"] if frame in FRAMES else j["brief"] + " " + frame  # only what the agent wrote, never the house frame
        leak_scan(text, "brief", hard, soft, errs.append, warns.append)
        if errs:  # never echo the private name itself
            print(f"[gen_art] {j['key']}: refused, the brief names something private (a project folder, home path, account name or email)",
                  file=sys.stderr)
            refused.append({"key": j["key"], "reason": "brief names something private; rewrite it"})
            continue
        if warns:
            print(f"[gen_art] {j['key']}: warn, the brief uses an ordinary word that is also part of a project folder name", file=sys.stderr)
        ok.append(j)
    return ok, refused


def loud_failures(failed: list):
    for f in failed:
        print(f"FAILED: {f['key']} — no custom picture. Retry, use your own image tool, or record a reason.", file=sys.stderr)


def run_jobs(jobs: list, refused: list, out: Path, work: Path, a, engines: list) -> int:
    out.mkdir(parents=True, exist_ok=True)
    runner = Runner(out, a.timeout, engines)
    ok, failed = [], list(refused)
    order = {j["key"]: i for i, j in enumerate(jobs + refused)}
    src = {j["key"]: j for j in jobs}
    width = sum(ENGINE_SLOTS[e] for e in engines)
    print(f"[gen_art] drawing {len(jobs)} picture(s) with {engine_line(engines)}", file=sys.stderr)
    with cf.ThreadPoolExecutor(max_workers=max(1, min(width, a.parallel))) as pool:
        futs = {pool.submit(runner.run, j): j for j in jobs}
        for f in cf.as_completed(futs):
            res, err = f.result()
            if res:
                ok.append(res)
                before = "".join(f"✗ {p} → " for p in res["path"])
                print(f"[gen_art] {res['key']} {before}✓ {ENGINE_NAMES[res['engine']]} {res['seconds']} s", file=sys.stderr)
            else:
                failed.append(err)
                print(f"[gen_art] {err['key']} ✗ {err['reason']}", file=sys.stderr)
    for res in ok:  # every picture made lands in WORK/art and the manifest
        dest = work / "art" / Path(res["file"]).name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not (dest.exists() and os.path.samefile(res["file"], dest)):
            shutil.copyfile(res["file"], dest)
        write_entry(work, res["key"], {"method": ENGINES[res["engine"]], "file": dest.relative_to(work).as_posix(),
                                       "reason": None, "from": src[res["key"]].get("from"), "sha1": sha1(dest),
                                       "at": now_iso()})
    ok.sort(key=lambda r: order[r["key"]])
    failed.sort(key=lambda r: order[r["key"]])
    print(f"[gen_art] done: {len(ok)} made, {len(failed)} failed", file=sys.stderr)
    print(json.dumps({"ok": ok, "failed": failed}, indent=2))
    loud_failures(failed)
    return 0 if not failed else 1


def looked(work: Path, keys: str) -> int:
    """Mark recorded pictures as looked at by the agent (one clear object, dark background, no text)."""
    m = read_manifest(work)
    names = [k.strip() for k in (keys or "").split(",") if k.strip()]
    bad = [k for k in names if not (isinstance(m.get(k), dict) and m[k].get("file"))]
    if bad:
        return fail(f"no recorded picture for: {', '.join(bad)}")
    for k in names:
        write_entry(work, k, dict(m[k], checked=True))
    print(f"checked: {', '.join(names)}")
    return 0


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("jobs", nargs="?", help="JSON job list [{key, from, brief}]")
    ap.add_argument("out", nargs="?", help="output folder for a Codex CLI run (default WORK/art)")
    ap.add_argument("--work", help="the run's folder (default ~/.ai-wrapped/<year>)")
    ap.add_argument("--check", action="store_true", help="print the ladder: what can draw here, and the path to use")
    ap.add_argument("--json", action="store_true", help="with --check or --missing: JSON for machines")
    ap.add_argument("--no-probe", action="store_true", help=argparse.SUPPRESS)  # kept for older runs: --check draws nothing now
    ap.add_argument("--prompts", action="store_true", help="print each job's prompt and run nothing")
    ap.add_argument("--missing", action="store_true", help="list required picture keys with no file and no reason")
    ap.add_argument("--record", metavar="KEY", help="record one key in the manifest")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--file", help="with --record: the picture to copy in")
    src.add_argument("--latest", action="store_true", help="with --record: the newest PNG under $CODEX_HOME/generated_images")
    src.add_argument("--reason", help="with --record: why this key has no custom picture")
    ap.add_argument("--method", choices=METHODS, help="with --record: how the picture was made")
    ap.add_argument("--from", dest="frm", type=int, help="with --record or --stylize: the profile.insights index it is about")
    ap.add_argument("--stylize", metavar="KEY", help="turn a stock photo (--file) into WORK/art/KEY.svg in the house look")
    ap.add_argument("--palette", help=argparse.SUPPRESS)  # older runs passed it; the deck colours every picture now
    ap.add_argument("--source", help="with --stylize: the photo's web page")
    ap.add_argument("--license", help="with --stylize: CC0, public domain (pdm) or CC BY")
    ap.add_argument("--author", help="with --stylize: the photographer (required for CC BY)")
    ap.add_argument("--query", help="with --stylize: the words you searched (leak-scanned)")
    ap.add_argument("--timeout", type=int, default=240, help="seconds per attempt (default 240)")
    ap.add_argument("--parallel", type=int, default=5, help="pictures at once in all (Codex 3, Antigravity 2 at most)")
    ap.add_argument("--engine", choices=("auto", "codex", "agy"), default="auto",
                    help="jobs: auto = the engines the user allowed (answers.engines), in order")
    ap.add_argument("--looked", metavar="KEYS", help="mark recorded pictures as looked at: KEY,KEY,...")
    a = ap.parse_args()
    work = Path(a.work).expanduser().resolve() if a.work else default_work()

    if a.check:
        r = ladder(work)
        if a.json:
            print(json.dumps(dict(r, steps=steps(r)), indent=2))
        else:
            print_ladder(r)
        emit_next(work, to_stderr=a.json)
        return 0

    if a.stylize:
        if not a.file:
            return fail("--stylize needs --file PHOTO")
        if not work.is_dir():
            return fail(f"no run folder at {work}; pass --work")
        rc = stylize(work, a.stylize, a.file, a.palette, a.source, a.license, a.author, a.query, a.frm)
        emit_next(work)
        return rc

    if a.record:
        if not (a.file or a.latest or a.reason is not None):
            return fail("--record needs --file PATH, --latest or --reason \"why\"")
        if not work.is_dir():
            return fail(f"no run folder at {work}; pass --work")
        rc = record(work, a.record, a.file, a.latest, a.reason, a.method, a.frm)
        emit_next(work)
        return rc

    if a.looked:
        rc = looked(work, a.looked)
        emit_next(work)
        return rc

    if a.missing:
        try:
            req, miss = missing_keys(work)
        except ValueError as e:
            return fail(str(e))
        answers = read_json(work / "answers.json", {})
        off = isinstance(answers, dict) and answers.get("art") is False
        if a.json:
            print(json.dumps({"art": not off, "required": req, "missing": [] if off else miss}, indent=2))
        elif off:
            print("answers.art is false: no pictures needed.")
        elif miss:
            print(f"{len(miss)} of {len(req)} picture keys have no file and no reason: {', '.join(miss)}")
            print('Make each one (gen_art.py --check shows how), or record why not: --record KEY --reason "why".')
        else:
            print(f"all {len(req)} picture keys are done: {', '.join(req)}")
        emit_next(work, to_stderr=a.json)
        return 1 if miss and not off else 0

    if not a.jobs:
        ap.print_usage(sys.stderr)
        return 2
    try:
        jobs = load_jobs(a.jobs, work)
    except (OSError, ValueError, KeyError) as e:
        return fail(f"bad jobs file: {e}")
    jobs, refused = screen(jobs, work)

    if a.prompts:
        print(json.dumps([{"key": j["key"], "from": j.get("from"), "prompt": image_prompt(j)} for j in jobs], indent=2))
        loud_failures(refused)
        emit_next(work, to_stderr=True)
        return 0 if not refused else 1

    host = detect_host()
    if host in BUILT_IN:
        print(f"[gen_art] You are inside {host.capitalize()}. A second copy started from here can't draw (no network or "
              f"a nested sign-in). Use your own image tool, {BUILT_IN[host]}: run gen_art.py --check for the steps.",
              file=sys.stderr)
        loud_failures(refused + [{"key": j["key"]} for j in jobs])
        return 2
    answers = read_json(work / "answers.json", {})
    engines = [a.engine] if a.engine != "auto" else allowed_engines(answers if isinstance(answers, dict) else {})
    engines = [e for e in engines if shutil.which(e)]
    if not engines:
        why = "no drawing engine the user allowed is installed (codex, agy)"
        failed = refused + [{"key": j["key"], "reason": why} for j in jobs]
        print(json.dumps({"ok": [], "failed": failed}, indent=2))
        loud_failures(failed)
        print(f"[gen_art] {why}. Run gen_art.py --check: it shows the next rung.", file=sys.stderr)
        return 1
    out = Path(a.out).expanduser().resolve() if a.out else work / "art"
    rc = run_jobs(jobs, refused, out, work, a, engines)
    emit_next(work, to_stderr=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
