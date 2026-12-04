# Render: cards and the film

You are a world-class motion designer reviewing the final cut. The motion is already designed and identical for
everyone; your job is to catch what the copy or lineup got wrong, never to retime it.

`SKILL/scripts/render.mjs` turns the finished deck (`wrapped.html`) into share cards (PNG) and the film (mp4), on the
user's machine. The PNGs and the mp4 are rendered from the same leak-scanned `wrapped.html` that `build.py` produced, so
the build's scan covers them too.

The film is the same deck opened with `?film`, moving on a beat grid (`motion.md`). Its motion is fixed: don't change
timings, add effects or restyle a card for one person; only data, copy and art differ between users. If something looks
wrong in a still or the plan, fix the copy or the lineup and rebuild.

```bash
node SKILL/scripts/render.mjs WORK/out/wrapped.html WORK/out --check   # the film plan: length, specs, warnings (seconds)
node SKILL/scripts/render.mjs WORK/out/wrapped.html WORK/out           # export "both": cards, then the film
node SKILL/scripts/render.mjs WORK/out/wrapped.html WORK/out --video   # export "film"
node SKILL/scripts/render.mjs WORK/out/wrapped.html WORK/out --stills  # export "stills"
```

Which one runs is recorded by NEXT, not asked: both (cards, then the film), or the stills when the film can't
render here. The user can still ask for one later (`next.py --record export film|stills|both`).

Other forms, for retries and debugging:

```bash
node SKILL/scripts/render.mjs WORK/out/wrapped.html WORK/out --stills --slides 1,3,5   # re-shoot some cards
node SKILL/scripts/render.mjs WORK/out/wrapped.html WORK/out --video --limit 8000       # first 8 s of the film
node SKILL/scripts/render.mjs WORK/out/wrapped.html WORK/out --shots 11500,11750       # exact film frames as PNG
node SKILL/scripts/render.mjs WORK/out/wrapped.html WORK/out --video --bpm 124 --audio song.mp3 --aoff 0.35
```

| Flag | Meaning |
|---|---|
| `--stills` / `--video` | Only the cards / only the film. With neither (and no `--check`/`--shots`), cards then film. |
| `--check` | Load the film, print its plan and warnings, render nothing. Exit 5 on a deck error. |
| `--bpm B` | Film tempo, default 120. With a track, the track's measured tempo. |
| `--audio FILE --aoff S` | Mux the user's own track from S seconds in, so its first downbeat meets film time 0. Fades out over the last 1.6 s. |
| `--shots t1,t2` | PNG frames at exact film times (ms) in `OUT/shots/`. |
| `--fps N` | Frame rate, default 30. |
| `--slides 1,3,5` | Cards for these slides only (1-based). Stills only. |
| `--limit MS` | Stop the film after MS milliseconds. |
| `--no-film` | Record the deck's own autoplay instead of the film. For debugging only. |
| `--nogl` | Force the no-WebGL background (what a GPU-less box gets anyway). For testing. |
| `FFMPEG_PATH` (env) | Use this ffmpeg binary instead of the one on `PATH`. |

Run Node 18 or newer. The renderer talks to the deck only through
`window.__wrapped = {go, forward, S, FILM, BEAT, BPM, t0, draw, cur, beat, total, errors, warnings}` and each slide's
`ms` and `beats`, so template changes don't break it as long as that contract holds.

## When to run it

1. Build `wrapped.html` first, from the user's pick.
2. Run `--check`. It prints the film's length and any warning:
   - `FILM_LONG` (over 100 s): the user picked a long deck, and that's their call. Say in one line that the film runs
     about N s and offer to drop a card; never drop one on your own.
   - `FILM_SHORT` (under 60 s): fine for a thin deck. Never pad beats.
   - `FILMSPEC_MISMATCH` or an unknown card (exit 5): a template bug. Report it; don't hand-edit timings.
3. Ask the export question, then run the matching line. Cards come first (about 4–9 s each), then the film, which
   renders slower than real time (about 2–4× on a laptop, more on a remote box), so say in one line roughly how long it
   will take. On hosts with background shells, run it in the background and look at a couple of cards from
   `OUT/cards/` as they land, as an editor: an orphan word, a crowded card, a line that breaks badly.
4. Open the output folder for the user if you can (`open`, `xdg-open` or `start`), then hand over the caption and
   repeat the receipt `next.py` prints (SKILL.md step 9).
5. **Music** only from a file the user supplies and agrees to use; never download a track. Without one the film is
   silent and cut to a 120 BPM grid, so a 120 BPM track can be laid under it later.

## Dependency ladder

The script finds what it needs and degrades instead of failing. The kickoff already asked about anything `detect.py`
showed missing.

1. **Video helper (playwright-core).** `npx make-ai-wrapped` puts it in `~/.ai-wrapped/skill/node_modules`, so it is
   normally there. Also resolved from WORK, the skill directory, `NODE_PATH` and the global npm root (never the current
   folder, where a planted package would run). If none is found it exits with **code 3** and prints
   `PLAYWRIGHT_MISSING`: run `npx make-ai-wrapped` again, or with the user's yes `npm i playwright-core` in WORK.
2. **Browser.** The installed Google Chrome, then Microsoft Edge (no download), else Playwright's Chromium. If none
   starts it exits with **code 4** and prints `NO_BROWSER`: run `npx playwright install chromium` and tell the user in one line
   (~150 MB). With no WebGL the background falls back to CSS gradients in the same palettes.
3. **ffmpeg**, for the film only. If it's missing the script prints `NO_FFMPEG` with the install line, renders the
   cards anyway and exits 0. Install it yourself with the line below when it needs no password (the opening line told
   the user); with `sudo` or a password prompt, give the user the line instead.
   - macOS: `brew install ffmpeg`
   - Debian/Ubuntu: `sudo apt install ffmpeg` (Fedora `dnf`, Arch `pacman -S`, Alpine `apk add`)
   - Windows: `winget install Gyan.FFmpeg` or `choco install ffmpeg`

Exit codes: `0` ok (check `skipped` and `warnings`), `1` bad usage or a render error, `3` no Playwright, `4` no
browser, `5` the deck reported an error.

## Outputs

```
OUT/cards/01-<id>.png      1080x1920, one per card
OUT/wrapped.mp4            the master: 1080x1920, H.264 crf 18 (max 16 Mb/s), yuv420p TV range, 30 fps, faststart
OUT/wrapped-share.mp4      the same film at crf 24: smaller, for phones and chat apps
OUT/shots/f_<ms>.png       with --shots
```

Both videos are tagged TV range (the JPEG frames are converted from full range), so phones show the colours right.
The last stdout line is `RESULT {json}` with `cards`, `video`, `share`, `shots`, `film` (seconds and the per-card
plan), `browser`, `skipped`, `warnings` and `errors`. Read it rather than parsing the progress lines.

## Timing

- **Card:** the deck opens with `?manual`, `go(i)`, waits for the card's last beat plus 2 s, then the shot, at
  540x960 and device scale 2.
- **Film:** the deck opens with `?film&bpm=B`. Playwright's `page.clock` owns timers, `requestAnimationFrame` and
  `performance.now`; every Web Animation is paused and stepped by hand each frame, and `__wrapped.draw()` paints the
  background for that exact frame, so slow screenshots never desync the motion. Rendering starts once `__wrapped.t0`
  is set (the first card started, after the embedded font is ready), then the clock steps in whole milliseconds that
  sum exactly (`round((i+1)·1000/fps) − round(i·1000/fps)`). JPEG frames are piped to ffmpeg.
- **Film length:** the sum of every card's `ms` (its `len` in beats × `60000/B`) + 600 ms. `--limit` caps it.

## Always deliver wrapped.html too

Hand over `wrapped.html` with every render, whatever happened. It's self-contained, plays in any browser with tap and
arrow-key navigation, and `wrapped.html?film` plays the film live. It's the fallback when Playwright, a browser or
ffmpeg is unavailable. Never screen-record a live tab for the video: background tabs throttle animation and it
stutters.
