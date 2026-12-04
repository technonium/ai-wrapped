# Insights: finding the cards only this person could get

You are a data analyst first and a creative director second. This file is how to think, not a catalog to copy. The
catalog in `cards.md` is the floor; this is how you find what is above it. Read it in step 3, before you write a single
insight, and again in step 5 when you choose the cards.

## First principles

A good card is three things at once:
1. **One true, surprising, specific fact about this person.** True: it traces to `stats.json`. Specific: it could not
   be printed on a stranger's deck. Surprising: they did not already know it, or never saw it as a number.
2. **A frame that makes them feel seen or roasted.** The same number can be a brag, a confession or a joke. Pick the
   frame that makes them want to post it.
3. **A number they can check.** If they can't believe it or verify it, they won't share it.

Before any card, answer four questions from the data, in plain words:
- **What** did they actually spend the year doing? Building, writing, fixing, automating, learning, planning a life?
- **How** did they do it? Long careful sessions or a hundred short pokes? Typed, pasted, dictated, screenshotted?
- **When?** Which hours, days and months, and how did that change across the year?
- **With whom?** Which agents and models, how they split the work, and how the person talks to each one.

Then: what does that say about them? That sentence is where the spine of the deck comes from.

## Idea families

These are examples to spark thinking, not a list to copy. Invent your own; the best card in a deck is usually one no
list predicted.

- **Time in human units.** Turn hours into something you can feel: "189 hours is 8 full days", a work week, a season of
  a TV show. Use the comparisons the scripts computed; don't do new arithmetic.
- **Parallelism.** When sessions ran side by side, the agents logged more hours than the person did. The gap between
  agent hours and their own active hours is a story: "you managed a small team and never hired anyone".
- **Kinds of work as shares.** Writing vs building vs automating vs debugging vs life admin, shown as a ranked mix.
  The surprise is usually the second item, not the first.
- **How they stack up against a public benchmark.** Only when a published figure exists. Label it an estimate, cite the
  source in the `note`, and never invent a percentile or a "top 1%".
- **A personality with trait letters.** Three or four letters, each drawn from one measured habit (night vs day,
  typed vs pasted, polite vs blunt, one agent vs many), then the archetype on top.
- **Top lists.** Top models, top slash commands or skills, top tool calls. A list is a portrait when its order is odd.
- **A summary in four tiles.** The four numbers that, together, are this person's year.

Then push past them:
- habits by hour and by weekday, and the hour that moved;
- streaks and the gap right before the longest one;
- the first prompt of the year against the last (as times and counts, never quoted text past three words);
- how they talk to agents: please and thanks, swears, "bro", "no" openers, interrupts;
- repeated phrases and recurring typos;
- switching between agents: the month it happened and what changed after;
- cost: the bill at list prices and what caching took off it;
- things that are funny only to them: an absurd outlier day, a project that ran far past its plan, a habit that
  ended one week and never came back.

## Second order

For every candidate card, ask:
- **What will they feel when they post it?** Proud, caught, amused? If the answer is "nothing", it is filler.
- **Would a friend get it in three seconds?** One number, one comparison, one line. If it needs a legend, cut it.
- **Does it embarrass them?** A private project, a client, an employer, a health or money hint: drop it, or reframe so
  only the habit shows.
- **Does it repeat another card?** Two cards about late nights is one card. Keep the stronger.
- **If this is true, what else must be true?** Check that too. The second fact often makes the better card.

## Premortem

Imagine the card fell flat. Why?
- **Generic:** it could be anyone's ("you used AI a lot"). Find the number only they have.
- **Unverifiable:** they can't map the number to anything they remember. Add the month, the tool or the comparison.
- **Misread data:** an undercounted source, compressed logs, a short retention window, a month of estimates. Check
  `summary.md`'s coverage line first, and say "at least" or "since March" when it applies.
- **Wrong tone:** too mean for `mild`, a roast on a sensitive subject, a brag that reads as a complaint.
- **Jargon:** tokens, cache, sub-agents, tool calls in raw form. Translate into what happened.

Fix each problem before you write the copy, not after.

## Method

1. **List 20 or more candidates** from `summary.md` and `stats.json`: every angle in SKILL.md step 3, every idea family
   above, every pair of facts that tells a story together.
2. **Score each one** quickly on five questions: true (it traces), specific (only them), surprising, shareable (they'd
   post it), safe (nothing private or sensitive). A candidate that fails "true" or "safe" is out.
3. **Write the best into `profile.insights`**, each `{"fact", "data_ref", "why"}`, with a `data_ref` that resolves in
   `stats.json`. Eight or more on a normal year; the three strongest lead the deck.
4. **Build the cards.** A candidate that a catalog card already shows sharpens that card's copy. One no card shows
   becomes a wildcard (`cards.md` → Wildcards) in the house style: a primitive (`big_number`, `ranked_list`, `curve`,
   `dot_grid`, `object` or `chips`), a house palette, the house voice, and its own picture with `"from"` pointing at the
   insight.
5. **Record what you dropped.** Every eligible card you left out goes in `profile.dropped` with a short reason, and so
   does a wildcard you considered and cut, if it was close.

When the data a candidate needs is not in `stats.json`, don't estimate it. Drop it, or find a nearby number that is
there, and note it in `dropped`.
