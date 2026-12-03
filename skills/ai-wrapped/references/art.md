# Art

You are an art director briefing a photographer: one object per idea. Some cards carry one square picture of a single
object, shot as a dreamlike long exposure on a dark ground. The deck recolours every picture with a gradient-map filter
in the card's palette (`thermal`, `violet`, `ember`, `infrared`, `indigo`, `blaze`, `mint`; luminance → palette ramp),
so the source colours don't matter. What matters is one clear subject, contrast, silhouette, glow and grain.

You write the briefs. `SKILL/scripts/gen_art.py` checks them, runs or records the pictures, and keeps the manifest.

## Which keys get art

Every key below gets a picture made for this person. `gen_art.py --missing --work WORK` lists the ones still open.

- **`archetype`:** one object that *is* the persona, from its title and its habit (a night-shift lamp, a red pen for
  "Professional Second-Guesser").
- **`whew`:** this person at the end of their year, from their top habit (a laptop asleep on a pile of takeout boxes,
  a desk lamp left on at dawn).
- **`proj-1` … `proj-5`**: the `projects` card and the summary thumbnails, one per codename (up to 5).
- **`topic-1` …** for the `moonlighting` rows, when that card is in the lineup.
- **Each wildcard's own `art` key**, when the wildcard is in the lineup.
- **Fixed, never briefed:** the cover band, `flag` / `die` / `heartbreak` (complicated), `taximeter` (tokens), `cash`
  (api_cost) and `flame` (streak). A wildcard that names one of these needs nothing.

## No silent fallback

Every required key ends with a file or a reason in `WORK/art/manifest.json`:

```json
{"proj-1": {"method": "host-tool", "file": "art/proj-1.png", "reason": null, "from": 3},
 "proj-4": {"method": "stock", "file": "art/proj-4.svg", "reason": null, "from": 6,
            "source": "https://…", "license": "CC BY 4.0", "author": "…", "query": "paper boat"},
 "topic-2": {"method": "library", "file": null, "reason": "image cap hit, stock search off", "from": null}}
```

- `method`: `host-tool`, `codex-cli`, `antigravity-cli`, `gemini-cli`, `stock`, `drawn` or `library`.
- Only `gen_art.py` writes it (`--record`, `--stylize`, or a Codex CLI run). Never edit it by hand.
- `build.py` reads it, so `profile.json → art` needs nothing. Add a key there only to override a picture.
- Describe each finished custom illustration in `profile.json → art_alt`, using the same art key. Write one short
  phrase about what someone can see, such as `"proj-1": "A paper boat sailing across graph paper"`. These descriptions
  are public deck copy. Leave image prompts, private names and file paths out.
- `check.py` fails when a required key has neither a file nor a reason. The receipt shows the user "custom pictures
  n/m" with the method. A failed job records nothing and prints `FAILED: KEY`; never move on as if it worked.

## The ladder

```bash
python3 SKILL/scripts/gen_art.py --work WORK --check          # add --json for machines
```

It prints eight rungs with a status each, then the one next action. It spends no picture: the first real job is the
test. Take the first rung that works. When a key fails, try it on the next rung down; the library is last.

### Who may draw: the kickoff asks

`detect.py` finds which drawing engines are ready (Codex signed in with ChatGPT, Antigravity signed in, checked with
`codex login status` and `agy usage` only), and the kickoff's picture question offers exactly those, Codex first
because its pictures are better:

> Custom pictures? Codex draws them in our style, Antigravity as backup (recommended; only short object descriptions
> are sent, never names or prompts) · Antigravity only · Free stock photos only · No

The answer lands in `answers.json → engines` (`["codex", "agy"]`, `["agy"]` or `[]`). `gen_art.py` uses only those, in
that order. Inside Codex or Antigravity the question is simply yes or no: the host's own tool draws.

### One look, whoever draws

Every engine gets the same house prompt (`--prompts`, from `FRAMES` in `gen_art.py`), word for word. Every picture is
checked: `gen_art.py` refuses a file that isn't a real image, is under 512 px or isn't near square, and you look at each
one (one clear object, dark background, no text or letters). Make a bad one again once with the same prompt, else move
that key down the ladder. Then mark what you looked at: `gen_art.py --work WORK --looked KEY,KEY,...` (the receipt
shows "looked at n/m"). The deck then maps every picture, whatever made it, onto the card's palette.

### 1. Your own image tool (best)

- **Codex** (`host: codex`; `CODEX_THREAD_ID` or `CODEX_SANDBOX` is set): the built-in `image_gen.imagegen` tool, or
  write `$imagegen <prompt>`. Search your tools for "image" first if it is hidden. It needs a ChatGPT login (Plus or
  higher). Never run `gen_art.py jobs.json` here: a second Codex inside the sandbox has no network, so every job fails.
  After each picture: `gen_art.py --work WORK --record KEY --latest --method host-tool --from N`. `--latest` takes the
  newest PNG under `$CODEX_HOME/generated_images` (default `~/.codex`) from the last 30 minutes, prefers this
  session's folder, and refuses a picture already recorded for another key. So make one, record one.
- **Antigravity** (`host: antigravity`; `ANTIGRAVITY_AGENT` is set): the built-in `generate_image` tool. Save each
  picture as `WORK/art/incoming/KEY.png`, then `--record KEY --file WORK/art/incoming/KEY.png --method host-tool --from N`.
  Never start a second `agy` from inside Antigravity.
- **Claude Code, Cursor, OpenCode:** any image tool or image MCP in your tool list (names or descriptions like
  `generate_image`, image, gpt-image, imagen, nano-banana, flux, fal, replicate, seedream).
- **Gemini CLI:** the nanobanana extension's image tool, if it is in your tool list.
- Give the tool the `--prompts` line exactly as printed. Outside Codex, save the file and record it:
  `--record KEY --file PATH --method host-tool --from N`.

### 2–3. The drawing engines from `gen_art.py`: Codex, then Antigravity

Outside Codex and Antigravity, when the user allowed them (`answers.engines`) and they are signed in:

```bash
python3 SKILL/scripts/gen_art.py WORK/art/jobs.json --work WORK    # --engine codex|agy to force one; --timeout 240
```

- **Codex CLI:** one `codex exec --enable image_generation` per job, stdin closed, up to 3 at a time.
- **Antigravity CLI:** one `agy -p … --print-timeout` per job, up to 2 at a time (about 40 s a picture). Its agent
  draws with its built-in `generate_image` tool, on the user's own Antigravity sign-in and quota (`agy usage`).
- Both get the house prompt in `<prompt>` tags with "give the tool this word for word", and save `KEY.png` into the
  job's own temp folder. Codex can also be found in the `generated_images` session folder its log names; it never
  guesses. Logs go to `WORK/art/logs/<key>.<engine>.attempt<N>.log`.
- **Fallback per picture:** a job that fails on the first engine goes to the next one at once. An engine that fails
  twice (no sign-in, quota spent, no network) is dropped for the rest of the run. With one engine, a job gets one
  retry. It prints one line per picture ("proj-2 ✓ Codex 38 s", "topic-1 ✗ Codex timeout → ✓ Antigravity 41 s").
- Each picture made lands in `WORK/art/<key>.png` and the manifest (`codex-cli` or `antigravity-cli`). A key no engine
  could make prints `FAILED: KEY`: take it down the ladder; don't loop.
- Each picture costs roughly 3–5× a normal turn and spends the user's plan allowance. The kickoff asks before any of this.

### 3b. Gemini CLI

**Gemini CLI with the nanobanana extension** (`gemini` on the PATH and a `~/.gemini/extensions/*nanobanana*` folder).
`--check` can't test it offline, so treat it as "if it works": for each prompt,
`gemini --yolo -p '/generate "PROMPT"'`, find the new PNG it saved (often `./nanobanana-output/`), then
`--record KEY --file PATH --method gemini-cli --from N`. It needs its own Gemini API key.

### 4. Offer to set up Codex

When rungs 1–3 can't draw and the user didn't turn the engines down, ask the user once (the kickoff may have asked already; `answers.art_setup`):

> Do you have ChatGPT Plus or higher? I can set up Codex to draw your pictures: install it with
> `npm i -g @openai/codex`, then you sign in with `codex login`.

Record the answer with `next.py`. On yes, run the install yourself; the user signs in in their own terminal. Never sign
in for them and never touch their credentials. Then run `--check` again: rung 2 tests it. On no, go down.

### 5. A stock photo in the house look

Only when the user said yes to online search (`answers.stock` is true).

- **Search words are generic:** plain object words from the brief ("paper boat", "desk lamp"). Never a project,
  codename, person, company, place or anything from their prompts.
- **Where:** your own web search or fetch tool, the Openverse API
  (`https://api.openverse.org/v1/images/?q=WORDS&license=cc0,pdm,by`, no key) or Wikimedia Commons.
- **Licences:** only CC0, public domain, or CC BY (keep the author's name). Never BY-SA, NC or ND, never "all rights
  reserved", never a photo whose licence you can't see.
- **Pick for the house look:** one clear object near the middle of the frame, on a dark or plain background (add
  "black background" or "low key" to the search words), square or landscape. Skip bright, busy scenes: the filter
  can't turn a sunlit room into a glowing object on black. No people's faces, no text or logos in frame. Download a
  medium size (under 4 MB).

```bash
python3 SKILL/scripts/gen_art.py --work WORK --stylize KEY --file PHOTO \
  --source URL --license "CC BY 4.0" --author "NAME" --query "paper boat" --from N
```

It checks the licence (and the author for CC BY), leak-scans the search words, and writes `WORK/art/KEY.svg`: a square
1024×1024 SVG with the photo embedded as base64 (resized to 1024 px JPEG when `sips` exists) under a filter that gives
it the house look (long-exposure ghost trails, soft glow, deeper darks, film grain, a dark vignette) in greys. The
deck maps it onto the card's palette like every other picture, so its colours are mapped once. The manifest keeps
`source`, `license`, `author` and `query`; `build.py` puts CC BY credits in the share text. Tell the user which
pictures are stock photos.

### 6. Draw it yourself (SVG)

Always possible. Write a simple SVG: square `viewBox`, one object, flat shapes in greys (dark ground, mid-grey object,
light highlights), because the deck recolours by brightness. No text, no scripts, no `on…` handlers, no links out
(only `#id` and `data:image/` references). Then `--record KEY --file KEY.svg --method drawn --from N`; an unsafe SVG is
refused with the reason.

### 7. Bundled pictures, last

`--record KEY --reason "why"` (method `library`). The card then shows an abstract house tile or the shared house
picture. Use it only when no rung above could make that key, say why in plain words, and tell the user. These are never
presented as made for them.

## Jobs, prompts and `from`

```bash
python3 SKILL/scripts/gen_art.py WORK/art/jobs.json --prompts --work WORK   # [{key, from, prompt}], runs nothing
```

`WORK/art/jobs.json`:

```json
[
  {"key": "proj-1", "from": 3, "brief": "a paper boat sailing across a sheet of graph paper"},
  {"key": "whew", "from": 0, "brief": "a desk lamp still on beside a cold cup of tea at dawn"},
  {"key": "topic-1", "from": 6, "brief": "a cast-iron pan with a single egg, steam curling up"}
]
```

- **`key`:** lowercase letters, digits, `-` and `_`.
- **`from`:** the `profile.insights` index the picture is about. Every brief comes from an insight, so the pictures are
  about this person: a habit, a number, a phrase from their data (the 2 a.m. sessions, the 40 "try again"s, the month
  voice took over). A brief that could fit anyone is not done yet.
- **`brief`:** required; an empty one is refused. `frame` is optional and defaults to `dreamlike`.
- Every brief is leak-scanned against the private project words in `WORK/stats.json` before anything is printed or
  sent. A brief that hits is refused without printing the word: rewrite it.

## The frame

`FRAMES["dreamlike"]` in `SKILL/scripts/gen_art.py` is the source of truth. `--prompts` gives each image tool this:

> Image brief: {brief}, rendered as a dreamlike, ethereal photograph: the subject partly dissolves into soft blurred gradient light, long-exposure ghosting trails, heavy film grain, glowing edges, abstract and moody, single subject centred and clearly recognisable, plain dark background, high contrast between subject and background. No text, no letters, no logos, no numbers anywhere.

The engine runs (rungs 2–3) wrap it, unchanged, in `<prompt>` tags with one line that says where to save `<key>.png`. Don't add
glossy, 3D, chrome or holographic styles; the cards moved away from them.

## Writing briefs

Work from the codename, its hint, the insight and the aggregates in summary.md (habits, hours, months) only. A brief
is text that leaves the machine, so it never draws on real project names, repo contents or anything from PRIVATE beyond
what the codename already says.

- **Turn the story into an object you can hold.** A billing dashboard: *"a pocket calculator wrapped in a ribbon of
  receipts"*. A CLI tool: *"a pocket knife with one tiny blade open"*. Fixing flaky tests: *"a house of cards with one
  card held by a paperclip"*.
- **One twist** that makes it this user's, then stop: a state (*half-built, frosted, tangled*), a companion (*a pigeon
  carrying …*) or a setting (*under a crescent moon*).
- **10–20 words**, object recognisable. The frame already handles light, grain and background; don't repeat style words.
- **Vary the subjects** across the deck: not three screens, not three robots.

What never goes in a brief or a search, because it leaves the machine and the deck gets shared:

- text, logos, brands, readable UI, country flags;
- the user's name, company, repo, client, product or anyone else's name; faces or likenesses of real people;
- health, money amounts, employers, locations and relationships, even as metaphors the user didn't choose.

Before you send a job, check each brief: can someone picture it in one second? Is it free of text and names? Could the
user read it aloud without wincing? Any "no" means rewrite it.

## Privacy

`gen_art.py` lists PNG names under `generated_images` and copies only the picture it records. It never opens
`auth.json`, `accounts/`, `private/` or any other Codex or Gemini file, and refuses a credential-looking path. Only
briefs and stock search words leave the machine, each one leak-scanned first.
