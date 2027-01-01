# Handoff Templates

Every section except the task file (`task-file.md`). Skip sections with no content.

## Printed (Phase 1, in conversation)

```
## Session Summary: <topic>
**Focus:** <one line>
**Tickets:** PS-N — <state> (one per ticket worked; omit if none)

### Completed
- <concrete, verified accomplishment>

### Errors & Debugging
- <error> → <fix or workaround>

### Key Decisions
- <decision>: <rationale> (<Alex's | Bob's> call)

### Learnings
- <non-obvious insight>

### Artifacts
**PRs:** <title> — <created/merged> — <full GitHub URL>
**Linear:** PS-N — <status change or action>
**Vault files:** <path> (<created/updated>)
**Code:** <repo>:<branch or main> — <sha> <summary>

### Recommended Improvements
- **Vault:** <specific suggestion>
- **Skill `<skill>`:** <specific change>
- **CLAUDE.md:** <suggestion>

### What's Next
**Pick up:** <one line: where the next session starts (task file, prompt or ticket)>. Repo: <pushed | N unpushed on <branch>: <shas>>; CI: <green | red <link> | pending | none>
**New-session prompts:** <slug> — <workstream> [parallel with: <slug> | after: <slug>]
**Tickets to create?** <candidates, one per line, asked once; created only on Alex's yes>
```

A blocker goes in the task file's Blockers, or as a line on its ticket; nothing else waits here.

## Dated handoff (cross-cutting or non-ticket work)

Path: `<repo>/vault/session-handoffs/<YYYYMMDD-HHMM>-<session-name>.md`, time from Step 4. At every session
start, the preflight hook names the two newest files here by the date in the filename (not mtime, so striking a
candidate doesn't move a file up), and lists the unstruck bullets under `## Candidate tickets` across the last 14 days
of them (`open_items.py`), so keep that heading and the filename format.

```markdown
---
title: "Session handoff: <YYYY-MM-DD> <session-name>"
created: YYYY-MM-DD
updated: YYYY-MM-DD
session: <claude session id>
tags: [session-handoff]
---

# Session handoff: <topic>
**Date:** YYYY-MM-DD HH:MM · **Focus:** <one line>
**Task files:** [[tasks/PS-N]] (the ticket work from this session; omit if none)

## Work completed
- <verified accomplishment, with path / sha / ticket link>

## What failed
- <error>: <fix> (only what the next session could hit again)

## Decisions
- <decision>: <rationale> (<Alex's | Bob's> call)

## Learned
- <one line> → <where it was written>

## Recommended Improvements
- <vault, skill or config suggestion, one line each>

## Pick up
<one line: where the next session starts: [[tasks/PS-N]], a prompt path, or "nothing open">. Repo: <pushed | N unpushed on <branch>: <shas>>; CI: <green | red <link> | pending | none>

## Candidate tickets
- [ ] <ticket title> — <why, one line> (<project or area>)
```

Candidate tickets: each new ticket the session proposes that Alex hasn't approved yet (the manual run
writes them before asking; the answer strikes them). Skip the section when there are none. One ticket per
bullet. Open questions on an existing ticket go in its Linear comment.

No separate Artifacts section: paths and shas sit in Work completed where they happened.

**Cap ≤500 words** (`wc -w`). Over? Trim in order: drop Work completed detail a linked file already
holds; cut failures the next session won't meet again; reduce each lesson to its pointer line. Never cut
Decisions, Pick up or Candidate tickets.

## New-session prompt

Path: ticketed → `<repo>/vault/tasks/PS-N.prompt.md` (one per ticket; overwrite it, and create the
task file too, even for a ticket this session only scoped). No ticket →
`<repo>/vault/session-handoffs/prompts/<YYYYMMDD-HHMM>-<slug>.md`: the `prompts/` subfolder keeps it
out of the preflight's newest handoffs. Two parallel streams on one ticket add a suffix
(`PS-N-compare.prompt.md`).

```markdown
---
title: "<PS-N> kickoff prompt — <short task>"
created: YYYY-MM-DD
type: session-prompt
ticket: PS-N                              # omit if none
parallel_with: [<other prompt paths>]     # omit if none
status: open                              # the session that uses it sets this to used
---

# <PS-N> kickoff prompt

Start a fresh session with: `Let's work on PS-N — follow vault/tasks/PS-N.prompt.md`

---

Let's work on PS-N: <task>. Use `<skill>`.

**Context:** Read `vault/tasks/PS-N.md` first; its Decisions are settled. <Only what it doesn't cover:
workflow constraints, known environment issues from this session. "Bob can't …" only with what was tried and how
it failed.>

**Read first:** <ticket + files, one line each on why>

**Expect at start:** <what must be true: PR #50 open, branch pushed, ticket In Progress; omit if nothing>

**Before step 1:** `git -C <repo> fetch -q; git -C <repo> log --stat <sha>..origin/main -- <files>`, and the ticket's
Linear state. If a commit message or the ticket shows something landed that changes a step, tell me before
starting it.

**What I need from this session:**
1. <step>: <expected output>

**Out of scope:** <what belongs elsewhere, naming the parallel prompt>

Done when: <observable end state>
```

Rules:
- **Say what to do, not why.** The task file holds state and decisions; don't restate them.
  Caps: ticketed ≤300 words, untracked ≤450.
- **Name the skill** when the route from the ticket isn't obvious. A ticket about something other than
  code otherwise gets picked up as a coding task.
- **Write down what must not be guessed.** Facts only Alex has (an address, a booking number):
  "ask, don't make these up".
- **Parallel prompts say what they share.** If two edit the same vault file, say so in both and tell
  each to pull before committing. If two edit the same file in a code repo,
  tell each to work on its own branch in a git worktree and merge after the tests pass: parallel sessions
  share one checkout, so pulling doesn't stop one overwriting the other.
- **The Before step 1 line is required**, filled in so it runs as pasted: one command per repo the steps
  touch, `<sha>` = that repo's `git rev-parse --short origin/main` after a fetch when
  you write the prompt, `<files>` = what the steps edit or rely on. Leave `PS-N.md` and the prompt out: this
  handoff's own commit changes them. Keep full commit messages, not `--oneline`: a decision often sits in the
  body, where a session that reads only subject lines misses it. No repo in the steps, or a repo without a remote →
  drop that command. No Linear → drop that check.
- **Don't pre-commit Alex to a conclusion.** Frame steps as offered; the session confirms the goal
  before step 1.
- **No figures a vault file holds.** Point at the file.
- Name each prompt in the task file's `## Next step` or the handoff's Pick up line.

**Ticket as a brief.** A new ticket Alex asked for, for a substantial step, follows the same shape so a
session can start from the ticket alone: skill, files in reading order, numbered steps with expected
output and rough time, out of scope, and whether a step needs live data or a login.

## Journal entry

One file per session, written only by `python3 <repo>/scripts/journal.py write --day <session START date> --time <session start HH:MM> --session <full id> --file <entry file>` (`--file -` reads stdin). Day and time are the session's START, for manual and unattended handoffs alike (a session past midnight keeps its start day's file); it names the file `notes/journal/<day>/<HHMM>-<sid8>.md`. The command prints that vault-relative path: commit it with `vault-commit` and list it in the record's `journal` and `files`. Never edit the file by hand.

The entry text:

```
### HH:MM — <what the session was about>
**Session:** `<claude session id>`
<3–6 sentences, past tense: what was done and why it matters, key decisions, named files/tickets.>
Task file: [[tasks/PS-N]] · Handoff: [[session-handoffs/<file>]] (whichever exist)
```

The SessionEnd hook and the runner's short summaries write the same entry file; `journal.py write` rewrites a session's existing file in place under its first name, so replace it, keeping any useful detail. Always write the full ID.

## Learnings

Apply the bar first: would a future session act differently having read it? Then append it to the most
specific doc, by the table in `vault/guides/vault-playbook.md` if there is one: a project's lesson goes in
`vault/projects/<name>/overview.md`, one about how Bob works in `vault/guides/`. No clear home: one line in the
journal entry.

## Linear comment

```
Session: <claude session id>

<1–3 lines: what changed on this ticket. First time: "Task file: vault/tasks/PS-N.md". Prompt: its path.>
```

One per ticket per session: if the ticket's comments show one carrying this session's ID, edit it. No
sensitive content.
