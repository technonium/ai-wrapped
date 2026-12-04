# Cards

You are the creative director here: pick the cards that tell this person's year as a 60–100 s story, then fill them.
`aggregate.py` decides which cards the data supports (`stats.json` → `eligible`, `skipped` with reasons). You write the
long list (`lineup`), your recommended cut (`pick`), what you left out and why (`dropped`) and the copy, all in
`profile.json`; the user picks from the preview. Layout, colour, type and motion are the template's, the same for
everyone. Where the ideas come from: `insights.md`.

## Lineup order

`cover` → tally → arc (time) → habits (how you talk) → life → output (what got made) → identity → `whew` → `summary`.

| Beat | Cards |
|---|---|
| tally | `tally` |
| arc | `arc`, `time_machine`, `prime_time`, `streak`, `wall` |
| habits | `on_repeat`, `complicated`, `swear_curve` / `clean_mouth`, `typos`, `screenshots` |
| life | `moonlighting`, `voice`, `chat_year`, `open_relationship` |
| output | `projects`, `github`, `coauthors`, `agents`, `orchestrator`, `tokens`, `api_cost`, `top_models`, `local_models`, `apps` |
| identity | `archetype`, `letter` (the letter goes last, right before `whew`) |

The beat table decides the order; within a beat, order for rhythm. Start with `cover`, end with `whew`, `summary`,
and open with the strongest number. A wildcard goes in the beat its number belongs to.

**How many cards.** There is no card count to hit, no minimum and no target. The recommended cut (`pick`) is about 17,
the house default; most cards run 4–6 s, so that is a film of roughly 80–100 s. The long list (`lineup`) may grow past
that, up to 25, only when the extra cards have real data worth showing; a thin year ships fewer. The user decides at
the pick, and a longer pick just makes a longer film. `check.py` errors only past 25.

**Nothing eligible goes missing silently.** Every card in `stats.json → eligible` that is not in the long list goes in
`profile.dropped` with a short reason ("data too thin", "repeats the streak card", "kept out at the kickoff").
The personal cards (`api_cost`, `moonlighting`, `swear_curve` or `clean_mouth`, `on_repeat`, `typos`) are what make it
*their* Wrapped: drop one only with a real reason.

## Tool modes

`stats.json → mode` frames every card that compares tools:
- `solo` (one coding agent): no versus; compare the user with themselves (first month vs peak, weekdays vs weekends).
- `duel` (two): a rivalry: who led which month, the switch month, eras in `hours.eras`.
- `squad` (three+): a rotation: the main two get names in copy, the rest are "the bench".
- `extras` (no coding agent, but dictation, local models or AI commits): a short deck (cover, extras cards, apps,
  whew, summary); say up front that no agent history was found.

## Card catalog

Each entry: what the card says, its `stats.json` fields, the copy slots you fill, and an invented example line. Reuse
an example only if it fits this person's data exactly; twenty decks with the same jokes are no fun to share.

### Always
- **`cover`**: name, year, tool chips. Copy: `kicker` (optional).
- **`tally`**: the year in four numbers (`totals.hours`, `prompts`, `sessions`, `days`). Copy: `headline` that makes
  one number physical: "That's a part-time job you didn't apply for." If `months_backfill` exists, say the early months
  are estimated.
- **`whew`**: the exhale (`late.n`, `late.latest`, `streak`). Copy: `headline`, `sub` (a send-off joke).
- **`summary`**: the share card, built from the other cards (top projects and hits appear only if `projects` /
  `on_repeat` are in the lineup: the deck carries only what its cards draw). No copy; the credit footer is fixed.

### When the data supports it
- **`arc`**: *Number go up.* Prompts per month stacked by tool (`months`, `switch`, `switches`, `partial_month`,
  `growth`). Copy: `headline`, `switch_note` (the switch as a feeling: "Somewhere in September, you caught
  feelings."). Solo: first month → peak month.
- **`prime_time`**: the hour curve (`hours.overall`, `hours.peak`, `hours.eras`, `standout.peak_hour_from/to/moved_in`).
  Copy: `headline` "Your prime time moved 9 pm → 1 am." when it moved, else the peak as a habit; `sub` a two-line
  contrast ("Codex got your evenings.\nClaude got your nights."); late nights (`late.n`, `late.latest`) as a third
  line if strong. One measure per card: with a switch, the tool eras (an era holds every prompt from the months that
  tool led); otherwise the half-year drift. Never X from one and Y from the other.
- **`streak`**: longest run of days (`streak.days/start/end/live`, `busiest`). Copy: `headline` ("The longest
  relationship you had this year."); if `live`, say it's still going; `note` the busiest day.
- **`projects`**: with more than 5 projects, a wall of up to 16 named tiles first, then the top 5 as a list (name and
  hint only). Copy: codenames for every project shown (`voice.md`): the project's own name made safe, the twist in the
  hint; no headline.
- **`on_repeat`**: *Your top hits*: whole prompts sent 3+ times, plain words only (`hits`, `words`, `first_words`).
  Copy: `headline` (optional), `kicker`. Drop any hit that could be personal (`drop` below) rather than reword it.
- **`complicated`**: *It's complicated.* "No" openers, interrupts, rejected tool calls (`pushback`). Copy: `headline`,
  `sub`.
- **`swear_curve`**: how much they swear in everything they typed (agent prompts plus chat exports; `swears.in_chats`), per 100 prompts by month, top 3 bleeped plus the total (`swears`,
  `standout.swear_peak_month/per100`, and when the gap is real `standout.calmest_tool/angriest_tool`). Copy:
  `headline`; `sub` blames the tool, not the person ("It wasn't you. It was Codex."), only when that standout exists.
  Off in `clean`. Eligible from 10 swears; with few, roast the restraint ("Twelve swears. All in March.").
- **`clean_mouth`**: under 10 swears, lots of please/thanks (`polite`, `swears.total`). Copy: `headline`.
- **`tokens`**: total tokens, years to read, cache share (`tokens.total`, `read_years`, `books`, `cache_share`,
  `models[:3]`). Copy: `headline` with the reading-time comparison; the models are "them": "93% of it was them
  re-reading their own notes."
- **`api_cost`**: *At API prices, that's about…* The year's tokens at official list prices (`pricing.md`); the
  template draws the dollars (`cost.total_round`). Copy: `kicker` ("At API prices, that's about", "…at least" when
  `cost.at_least`); `sub` the turn, usually caching (`cost.cache_saved_round`, `cost.cache_saved_x`): "All that
  re-reading? Caching took $38K off the bill."; `note` only when `cost.subscription`: "Good thing it was a
  subscription." Optional `variant`: `fare` (default), `strikethrough` (`cost.without_cache_round` struck out),
  `by_model`, `receipt` (needs `cost.subscription`). Never "you spent" or "you paid": nobody was billed this. Best
  right after `tokens`: the meter, then the fare.
- **`wall`**: *You hit the wall.* Usage-limit windows maxed out, per tool (`limits`: `5h`, `week`, `spend`; `_near` =
  90–99%). Copy: `headline` ("48 times, Codex said 'come back later'. You didn't."), `sub` for the second tool.
- **`archetype`**: the persona (`habit_rank`, `habits`). Copy: top-level `archetype` (`voice.md`). With custom art,
  brief an `archetype` image of the persona itself (`art.md`); the card picks it up.

### When the source exists
- **`voice`**: dictation (`extras.voice`: `words`, `hours`, `wpm`, `streak`, `top_apps`; `standout.voice_took_over`,
  `standout.voice_full_days`). Copy: `headline` "In March, you stopped typing." when voice took over, else spoken vs
  typed (`totals.words_typed`); `sub` the full days of talking.
- **`github`**: contribution calendar and totals (`extras.github`). Copy: `headline` ("Your GitHub had a glow up."
  when the second half beats the first), `sub` first month vs peak ("March: 4. October: 312.").
- **`coauthors`**: share of commits with an AI co-author (`extras.git`). Copy: `headline`.
- **`moonlighting`**: life outside code (`topics`, after step 3's `topics.json` rerun; eligible when 3 themes reach 10+
  prompts). Copy: name each theme as the **job your AI did**: "Gym coach", "Sous-chef", "Travel agent". A role names
  what the AI did, never the user's condition: "Nutritionist" is fine, a diagnosis is not.
- **`local_models`**: GB of models, how many, which runner (`extras.local_models`). Copy: `headline`.
- **`chat_year`**: chat apps from exports (`extras.chat` per app). Copy: `headline` comparing chat with agents ("You
  asked ChatGPT 1,200 questions and told Codex what to do 9,000 times.").
- **`apps`**: AI apps installed (`extras.apps`). Copy: `headline` ("9 AI apps. Monogamy is overrated."). Count a tool
  that also has its own card once.

### Spotify-style extras
- **`top_models`**: Top Artists, with models (`models`, `models_by_month`, `distinct_models`). Copy: `headline` ("You
  went through more models than playlists.").
- **`screenshots`**: images pasted into prompts (`totals.images`). Copy: `headline` ("2,000 screenshots. You stopped
  explaining and started pointing.").
- **`open_relationship`**: days using two or more agents, duel/squad only (`totals.both_days`). Copy: `headline` ("64
  days you saw both of them. Neither knows.").
- **`typos`**: *Autocorrect knows you* (`typos`: `meant`, `typos`, `count`; `misheard`: tool names a voice keyboard
  got wrong). These are candidates: keep obvious misspellings of ordinary words or tool names (`keep` below); drop
  product names, code words, British spellings and anything that could hint at a project or a name. Copy: `headline`.

### Optional (good in long decks)
- **`agents`**: tool calls by kind, lines added/removed, commits, ssh (`agents`).
- **`orchestrator`**: sub-agents spawned, questions the agents asked you (`agents.subagents`, `agents.asked_you`).
- **`time_machine`**: first active month vs peak month (`first_month`, `peak_month`, `growth`).
- **`letter`**: a short letter in the voice of their most-used tool. Copy: `body`.

## Wildcards

Cards you invent for this person: the catalog is a starting kit, not the menu. Anything their data says that no
catalog card shows (a 312-prompt Sunday, 1,900 ssh commands, the week two agents traded places) can be its own page,
with its own copy, layout primitive, picture and colour.

With 200 or more typed prompts, propose one to three. Each one comes from an entry in `profile.insights` (`from` is
its index), with its own `art` key (a picture made for it) and a `palette` that fits its mood. If none is worth it,
write why in `profile.dropped["wildcards"]`; `check.py` warns, never errors. In the recommended cut a strong wildcard
usually replaces a weaker catalog card. Start from your insights and `Standouts` in `summary.md`, then look for a
combination of two facts (`insights.md` has the method). A good wildcard is one number, one comparison, one line. It
needs no entry in `eligible`; put its `id` in `lineup`. The look stays the house style: same type, motion and
palettes, so an invented page sits in the deck as if it was always there.

Fields `build.py` accepts:
- `id` (used in `lineup`) and `primitive`: `big_number`, `ranked_list`, `curve`, `dot_grid`, `object` or `chips`.
- `data_ref`: the `stats.json` path of its number (`standout.longest_break_days`), or a list of paths. Numbers (or
  lists and maps of numbers) only: `check.py` rejects anything that holds text, like projects, hits, words or `top_*`.
- `headline`, `kicker`, `sub`: copy, same limits as any card. `unit`: the word under the number.
- `labels`: display names, one per path when `data_ref` is a list (also the `chips` labels).
- `from`: the index of the insight in `profile.insights` it is built on.
- `art`: a picture key from `profile.json → art`, with a picture made for this card (`art.md`). A house object such as
  `flame` only when no picture could be made, with the reason recorded in the art manifest.
- `palette`: `thermal`, `violet`, `ember`, `infrared` or `indigo`, to match the card's mood. Default: rotates.

Same palette, leak scan and numbers check as every card.

## profile.json

Write `WORK/profile.json`. `build.py` merges it with `stats.json`; `check.py` verifies it.

```json
{
  "run_id": "3f9a1c2e",
  "name": "Sam",
  "tone": "spicy",
  "real_names": false,
  "insights": [{"fact": "312 prompts on one Sunday in March, 9x a normal day", "data_ref": "busiest.prompts",
                "why": "one day ate a week: the wildcard"}],
  "lineup": ["cover", "tally", "arc", "prime_time", "sunday", "projects", "on_repeat", "swear_curve", "tokens", "archetype", "whew", "summary"],
  "pick": ["cover", "tally", "arc", "sunday", "projects", "on_repeat", "swear_curve", "archetype", "whew", "summary"],
  "dropped": {"streak": "repeats the Sunday card", "typos": "only two typos, both product names"},
  "codenames": {"p1": {"title": "Budget App", "hint": "counts every coffee, twice"},
                "p2": {"title": "Lunch Bot", "hint": "three weeks for one sandwich"}},
  "archetype": {"title": "Head of Night Shift", "line": "1,204 prompts after midnight. Your agent works nights because you do.", "habit": "late"},
  "copy": {
    "tally": {"headline": "812 hours. That's a part-time job you didn't apply for."},
    "arc": {"headline": "May was a warm-up.", "switch_note": "September: Claude took the lead."}
  },
  "art": {"proj-1": "art/proj-1.png", "sunday": "art/sunday.png"},
  "wildcards": [{"id": "sunday", "primitive": "big_number", "data_ref": "busiest.prompts", "headline": "312 prompts on a Sunday.",
                 "from": 0, "art": "sunday", "palette": "ember"}]
}
```

- **Codenames** are keyed by project id (`p1`...), never the folder name. Name every project `projects` shows (up to
  16; `check.py` errors on a gap) and any you mention elsewhere; the rest roll into "Side Quests".
- **Copy slots:** `kicker` (any card), `headline` (all but `cover`, `projects`, `archetype`, `summary`), `sub`, `note`
  (small print: an estimate or caveat), `switch_note` (`arc`), `body` (`letter`), `variant` (`api_cost`). Other slots
  are ignored with a warning. Lengths: `voice.md`.
- **List filters:** `copy.on_repeat.drop` (hits to leave out) and `copy.typos.keep` (the `meant` words to show).
- **`run_id`:** copied from `stats.json`. `check.py` errors when they differ: the data changed, so the codenames and
  picks you wrote may no longer fit. Reread `summary.md` and redo them.
- **`insights`:** your synthesis (`insights.md`), 8 or more on a normal year (fewer under 200 typed prompts), each
  `{fact, data_ref, why}`. Every `data_ref` must resolve in `stats.json`. Never shown on cards.
- **`lineup`:** the long list for the preview (25 at most). **`pick`:** your recommended cut of it (card ids, same
  order), marked in the preview. The final build uses the user's pick from `answers.json`.
- **`dropped`:** `{card_id: reason}` for every eligible card not in `lineup`, plus `"wildcards"` when you propose none.
- **`real_names`:** `true` only when the user chose their real project names at the kickoff.
- **Optional keys:** `portrait` (a photo the user gave you, on the summary card), `share` (the `share.txt` caption;
  the credit line is added), `art` (picture key → file in WORK; `art.md`).

`check.py` checks that lineup cards are eligible or wildcards, the `run_id` matches, insights resolve, every eligible
card is in the lineup or `dropped`, numbers trace, no project key, home path, email or username appears, and swears are
bleeped (absent in `clean`).

## Reading the numbers right

Every number in the copy comes from `stats.json`, rounded the way the deck rounds (`812` → "812" or "about 800",
`0.96` → "96%", `31.7B`, `18,402`). Physical comparisons (years to read, full days of talking) come from fields the
scripts computed; don't do new arithmetic. `check.py` rejects a number it can't trace.

- **Coverage.** If `coverage.partial` is true (under about 4 months), say "since <first month>", never "this year",
  with the reason in a `note` (Claude Code keeps 30 days by default). Estimated months (`backfill`) get "about".
- **Weekdays** are Monday-first (index 0). **Peak hour** ties go to the earlier hour; "11 pm" is 23:00–23:59.
- **Tokens** are mostly cache reads (`tokens.cache_share`): the model *re-read* context. "Read" or "chewed through",
  never "you wrote".
- **API cost** is a what-if at list prices as of `cost.as_of`, standard tier, no discounts, and a floor: tools with no
  token logs (`cost.not_counted`) and unpriced models add nothing, so when `cost.at_least` is true say "at least".
  When `cost.estimated_share` (family or stand-in prices) is above about 10%, say "about". OpenCode's `cost_usd` is
  real money; don't add it to the what-if.
- **Limits** are windows, not messages: "hit the wall 29 times" means 29 separate windows maxed out.
