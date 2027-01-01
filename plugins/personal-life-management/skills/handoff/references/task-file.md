# Task File Template

One living file per multi-session Linear ticket, at `<repo>/vault/tasks/PS-N.md`. The ticket ID alone
gives the path, so nobody has to find the project first. A "let's work on PS-N" session reads it before
anything else and must be able to take the next step from it (plus the ticket) without asking Alex the same
thing twice. Rewrite it in place at every stop: it holds current state, not a history. The history is vault git.

No `refresh` field: task files are keyed by ticket, not calendar, so they stay out of the freshness
table and the preflight's stale list.

```markdown
---
title: "PS-N — <ticket title>"
ticket: PS-N
project: <Linear project slug, or omit>
parent: PS-M            # omit if none
status: in-progress     # todo | in-progress | blocked | done — mirror Linear
created: YYYY-MM-DD
as_of: YYYY-MM-DD       # the last session that updated this file
session: <claude session id>   # that session; `claude --resume <id>`. Omit if unknown
tags: [task]
---

# PS-N — <ticket title>

Project: [[projects/<name>/overview]]. Last session: [[session-handoffs/<file>]] (whichever exist)

## Goal
<one or two lines, plus the "done when" test>

## Done
- <outcome> — <sha / PR link / vault path> (YYYY-MM-DD)

## Pending
- [ ] <remaining work, in order>

## Decisions
- <decision> — <why>. <Alex's call | Bob's call> (YYYY-MM-DD)

## Blockers
- <what> — waiting on <who/what>, or "none"

## Next step
<the single concrete action the next session starts with: a file, a command, or a question for Alex>

## Recommended Improvements
- <skill / vault / config suggestion> (omit the section if none)
```

## Rules

- **Replace, don't append.** Finished Pending items move to Done; dropped ones are deleted, with the
  reason under Decisions. Blockers and Next step are replaced every time.
- **Decisions must survive.** Record every call Alex made on this ticket so no session asks again.
  They are the last thing to trim.
- **Next step is the contract.** "Continue the work" defeats the file. Every Done claim is verified (SKILL.md Step 2).
- **No figures a vault file already holds.** Link the file.
- **Recommended Improvements** are ideas for Bob's own setup. Carry existing bullets forward word for word on every
  rewrite, and drop one only when it was done or Alex turned it down. One line each.
- **Sensitive tickets:** if the work touched `sensitive: true` files, describe it abstractly.
  A task file is derivative content.
- **Ticket closed:** set `status: done`, make Next step say what comes after (or "none"), and close
  `PS-N.prompt.md` with `open_items.py close-prompt` if one exists. Leave the file where it is.

## Cap: ≤400 words, checked with `wc -w`

It is read in full at the start of every session on the ticket. Over 400, trim in this order and re-check:

1. Drop Pending items that are done or dropped, and resolved Blockers.
2. Collapse each Done item to one line: outcome plus sha/path. The narrative belongs in the Linear
   comment and the journal.
3. Merge Done items from earlier sessions into one line per milestone.
4. Replace any figure or explanation a vault doc holds with a link to it.
5. Shorten Decision wording, but keep every decision and its reason.

The optional starter prompt sits next to it as `vault/tasks/PS-N.prompt.md` (rules in `templates.md`).
