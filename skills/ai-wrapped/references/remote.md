# Remote, cloud and other agents

AI history lives on the machine where the agent ran. This skill reads only the machine it runs on and never uploads anything.

## Where am I?

`detect.py` prints `Environment:` with one of:

| kind | signals | What it means |
|---|---|---|
| `local` | none | The user's own computer. The normal case. |
| `remote` | `ssh`, `container`, `codex-sandbox` | An SSH box, a dev container or a sandbox. History here is only what ran here. |
| `cloud` | `claude-code-web`, `cloud-ide` | Claude Code on the web, Codespaces, Gitpod. Usually a fresh VM: almost no history. |

`thin: true` means fewer than 5 files for every agent: very little history here.

## What to tell the user

**Local, thin:** "I found only N days of history here. If you use your agents on another machine, run this there."
Mention Claude Code's 30-day cleanup if Claude is one of their tools (see `sources.md`).

**Remote with real history** (a dev box where they live in Codex or Claude): go ahead as normal. At delivery, give the
absolute output paths and one copy command for their laptop:

```bash
scp -r <host>:~/.ai-wrapped/<year>/out ./ai-wrapped-<year>
```

Rendering video on a headless box: `render.mjs` uses Playwright's Chromium (no display needed). If there's no ffmpeg
and no permission to install, deliver cards + `wrapped.html` and say the film can be rendered on the laptop instead.
The laptop needs the skill folder too (the README's install line puts it there), plus Node, Playwright and ffmpeg;
then copy `wrapped.html` over and run `node SKILL/scripts/render.mjs wrapped.html out --video` there.

**Nothing found (cloud, a fresh box, or a machine they don't use agents on):** don't fake a deck. Say plainly that
there is no history here, then offer:
1. Run the same prompt on the computer where they use their agents (the install line is in the README).
2. Or copy the history folders here: `~/.claude/projects`, `~/.codex/sessions` + `~/.codex/state_*.sqlite`,
   `~/.gemini/tmp`, `~/.local/share/opencode/opencode.db`. Point `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `XDG_DATA_HOME`
   at the copies if they are not in `~`.
3. Or add chat exports (ChatGPT, Claude.ai, Google Takeout for Gemini) with `collect_all.py --chat FILE` for a chat
   deck.

Never ask for passwords, tokens or API keys. Never offer to upload logs anywhere.

## Several machines

Run the skill on each machine with the same year. Each produces `~/.ai-wrapped/<year>/rows/*.json`. To merge, copy
one machine's `rows/` files into the other's `rows/` under new names (`claude-laptop.json`, `claude-server.json`) and
rerun `aggregate.py`. Prompts are de-duplicated by tool, hash and minute, so overlap is safe. Each file's `tool` field
must stay the real tool key. Token totals simply add up, so never copy the same machine's rows twice. A fresh
`collect_all.py` run replaces only this machine's own files (`claude.json`, `spec_*.json`...), so renamed copies stay.
Run `discover.py` on each machine too: specs live in that machine's `WORK/specs/`.

## Running inside other agents

The skill is plain Markdown plus stdlib Python and optional Node, so it runs in any agent with a shell: Claude Code,
Codex, OpenCode, Gemini CLI / Antigravity, Cursor, Copilot CLI, Hermes (`~/.hermes/skills`), OpenClaw. `detect.py`
prints `host:` with the agent it recognised (or `unknown`).

- **Follow NEXT.** Every script ends with a NEXT block that says what to run or ask. This is what keeps the run the
  same on every agent; don't skip a step because your host works differently.
- **Ask in a question dialog.** Most agents have a tool that shows the user a question with options to pick
  (`AskUserQuestion`, `request_user_input` in Codex's normal mode too, `ask_user`, `question`; yours may have another
  name). Search your tool list for it first if tools load on demand. Send each ROUND from NEXT as one call.
- **No question dialog, or it is refused here:** send NEXT's CHAT version as your whole message and end your turn.
  Wait for the answer.
- **Running without questions** happens only when the user said so in words ("don't ask me anything") or it is an
  automated test. Record it at the kickoff with `"asked": false` and `"why_not"`; the receipt shows it. A host that runs
  non-interactively (`codex exec`, a script, CI) is not by itself a reason: never decide this on your own.
- **Sandboxed agents** (Codex `workspace-write`, read-only modes): reading `~/.claude`, `~/.codex` and friends may need
  approval. Ask for read access to those folders only. Writes go to `~/.ai-wrapped/` only.
- **Pictures inside a sandbox:** a nested `codex exec` usually can't reach the network or write to `~/.codex` from
  inside Codex. Use your own image tool first (`art.md` → the ladder); `gen_art.py --check` says which rung works here.
