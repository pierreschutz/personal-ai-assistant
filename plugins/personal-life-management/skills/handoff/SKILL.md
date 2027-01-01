---
name: handoff
categories: [project-management, vault-memory]
description: >-
  Capture session context before a conversation ends. Use for "session handoff", "end of session",
  "capture session", "wrap up session", "session summary", "what did we do", "save session
  context", "handoff with a prompt", "make a prompt to start PS-N in a new session". Also runs
  unattended at session end with `[bob-runner]` in its arguments.
---

# Session Handoff

Review the session, verify it, print a summary, then persist state for the next session. Run every
step without asking for input.

`<repo>` is the folder that holds `vault/`, in a linked git worktree its main checkout. Setup, and the files this
needs: `<repo>/docs/handoffs.md`.

Two ways in: Alex asks for it, with `/handoff` or in words ("wrap up", "make a prompt for the next session"), or the
runner resumes the finished session with `/handoff [bob-runner] unattended run at session end`. Don't start it on your
own otherwise.

**Unattended mode** — when the invoking arguments carry `[bob-runner]`, Alex isn't there:
- Never ask, and never create a ticket. Each new ticket the session calls for goes under `## Candidate tickets`
  in the dated handoff (write one for that alone if needed); the next session start asks Alex once. A question
  about an existing ticket goes in that ticket's Linear comment (Step 7).
- Rule 1's "when unsure, ask Alex" becomes "treat it as sensitive".
- Step 8 retries a `conflict` itself: `git -C <repo>/vault pull --rebase`, `sleep $((RANDOM % 31 + 10))`,
  commit again, up to 3 tries. Still failing: `git -C <repo>/vault rebase --abort` if a rebase is in progress, leave
  the files as they are and write `"commit": null` in the block, so the runner marks the run partial and notifies Alex.

**Without Linear** — no Linear tools in this session: skip Step 7 and every Linear read, write `"linear": {}` in the
block, and say "Linear: not connected" in Step 9. A candidate Alex approves can't become a ticket: add it under "Tasks
without a ticket" in `vault/planning/current-focus.md` before you strike it, with `--why "listed in current-focus"`. Create
the note or the heading if it isn't there. Then commit both notes with `vault-commit`. Everything else stays the same.

## Where things go

State is **task-keyed**: a ticket that spans N sessions has one living file, rewritten at every stop.

| File | Holds | Write it when |
|---|---|---|
| `vault/tasks/PS-N.md` | Goal, Done, Pending, Decisions, Blockers, Next step. **≤400 words** | A `PS-N` ticket was the subject of real work (not just mentioned). Template: `references/task-file.md` |
| `vault/session-handoffs/<YYYYMMDD-HHMM>-<name>.md` | What the untracked part of the session did, one Pick up line, and Candidate tickets. **≤500 words** | Cross-cutting or non-ticket work: a conversation, several threads no single ticket owns, project-level work (milestones, scope calls). Always when the session started from an untracked prompt in `session-handoffs/prompts/`, or when there are candidate tickets. Skip only when all work belongs to task files and the session started from a ticket |
| `vault/tasks/PS-N.prompt.md`, or `vault/session-handoffs/prompts/<YYYYMMDD-HHMM>-<slug>.md` without a ticket | Paste-ready new-session prompt | A next step is concrete and startable cold, or Alex asks |
| `vault/notes/journal/<start day>/<HHMM>-<sid8>.md` | 3–6 sentence session entry, via `journal.py write` | Always |
| The vault doc that owns the topic | Learnings | Only if a future session would act differently having read it |
| Linear | Status changes, one comment per ticket per session | A ticket's state changed or real work happened on it |

A session can write both: ticket work plus untracked work gets the task file **and** a handoff that
covers only the untracked part and links the task file.

**Handoffs don't hold tasks.** A task buried in a dated file is a task nobody finds. Sort everything left open:
- **A real task** → Linear, or the list in **Without Linear**. Its ticket exists: a line in this session's comment
  on it (Step 7). No ticket yet: a candidate ticket, batched and shown to Alex once at the end (Rule 2), and written under the handoff's
  `## Candidate tickets` so an unanswered ask reaches the next session start.
- **Context** a later session needs → the owning vault doc, or `vault/tasks/PS-N.md` (Pending, Blockers, Next step).
- **Everything else is dropped**: "check CI" and similar notes don't outlive the session.

**The bar for everything optional** (learnings, errors, context notes, improvement ideas): *would a
future session act differently having read this?* If not, leave it out and say nothing. Templates for
every section: `references/templates.md`.

## Rules that override the steps

1. **Sensitive content.** Before printing or writing, check whether the session read
   or wrote a file with `sensitive: true` in its frontmatter (`grep -rl '^sensitive: true' <repo>/vault`;
   the flag is the only source of truth). Never quote or paraphrase its substance in the summary,
   task file, handoff, journal, learnings, prompts or Linear. Refer to it abstractly ("Alex worked on a
   private note"). Listing the path as updated is fine; excerpting it is not. Learnings
   from such a session are process-level only. When unsure whether something is sensitive, ask Alex.
2. **Capture ≠ create.** Create a Linear issue only if Alex asked for that ticket in this session.
   Batch the other candidates: print them under What's Next and ask once (manual run), and write them under
   the handoff's `## Candidate tickets` either way. When Alex answers, create the approved ones (or list them, see
   **Without Linear**), get the refs with `open_items.py list` and strike every candidate with
   `open_items.py close <ref> --why "created PS-N | listed in current-focus | comment on PS-N | dropped |
   asked YYYY-MM-DD, no answer"`, then commit the handoff. Unanswered, the next session start asks once and strikes them.
3. **Pushing:** the vault is pushed only through `vault-commit` (Step 8), which commits and pushes. Never push any
   other repo unless Alex asks, and nothing but the vault in unattended mode.
4. **One handoff per session per destination.** If this session already wrote a handoff, task file,
   journal entry or Linear comment, edit it in place. No "Addendum" sections and no second files.

`open_items.py` is `<repo>/plugins/personal-life-management/scripts/open_items.py`; run it with `python3`.

## Tools — load first

The Linear tools are deferred. Load them in one call before Phase 1:

`ToolSearch` with `+Linear RetrieveEntities PostComment EditComment UpdateIssue`

If your Linear server names them differently, use the tools that read a ticket, comment on it and update it.

---

## Phase 1: Review, verify, print

### Step 0: Find the last capture

If an earlier "Handoff Complete" message in this session ends with a `handoff-record` block, it
marks what is already captured. Review only the work after it, and edit that capture's records in
place: the journal entry at its `journal` path, and each Linear comment by the ID in its `linear`
map (a comment that no longer exists gets a new one). Task files and prompts are rewritten as
usual.

### Step 1: Review the session

Scan the whole conversation and sort what matters into: completed, unfinished or blocked,
errors and their fixes, decisions (with who made them and why), learnings, new work nobody has
tracked, and ticket status changes. Route what is left open by **Handoffs don't hold tasks** above.

Then classify:
- **Tickets worked on**: every `PS-N` that got real work. Each gets its task file in Step 5.
- **Untracked work**: anything no ticket owns, including project-level work (milestones, a project status
  update, scope decisions). If there is any, if no ticket was worked on, or if the session started from an
  untracked prompt (`session-handoffs/prompts/`), or if there are candidate tickets, Step 5
  also writes a dated handoff.
- **Session name**: 2–3 words, kebab-case, for the handoff and prompt filenames.
- **Starting prompt**: if the session began from a `.prompt.md` file, note its path; Step 5 marks it used.

### Step 2: Verify before writing

**Inside an isolated worktree?** `vault/` lives in the main checkout; a worktree has none. If the session is still
in one (`EnterWorktree`), run `ExitWorktree` with keep first, then run the steps; the worktree's branch and commits stay.

A stale task file is worse than none: the next session trusts it. Check every Done and Pending claim
against the source, in one parallel batch:

- **Commits**: each sha you will cite appears in `git -C <code repo> log --oneline -20`. "Pushed" only if
  `git -C <code repo> rev-parse --abbrev-ref @{u}` succeeds and `git -C <code repo> status -sb` shows no `ahead`.
- **PRs**: `gh pr view <n> --repo <owner/repo> --json state,url` for each PR you will call open or merged.
- **CI**: for each repo the session pushed to (the vault excepted), `gh run list --repo <owner/repo>
  --branch <branch> --limit 5 --json name,conclusion,status,url`, or `gh pr checks <n>` when there is a PR. A failed run
  goes in the summary with its link, and in the Pick up line or the ticket's comment; one still running is
  "CI pending", never "green".
  The Commits and CI bullets feed one mandatory clause, computed once:
  `Repo: <pushed | N unpushed on <branch>: <shas>>; CI: <green | red <link> | pending | none>`. A branch without an
  upstream is unpushed. If the session committed nothing outside the vault, write `Repo: n/a (vault only)`. The clause
  goes on the printed summary's Pick up, the dated handoff's Pick up and Step 9's **Repo:** line, and nowhere else.
- **Linear**: read the tickets for their real state and title, their comments, and the UUIDs the writes in Step 7
  need. Don't recall them.
- **Test counts**: read them from the last test run in this session, not from memory.
- **Existing files**: Read `vault/tasks/PS-N.md` and `PS-N.prompt.md` if they exist; you rewrite them
  in place.
- **Candidate tickets this session settled**: run `open_items.py list`. For each candidate this session asked Alex
  about, answered or not (asks once), or created, or commented on an existing ticket for, run
  `open_items.py close <ref> [<repeat refs>] --why "created PS-N | comment on PS-N |
  dropped | asked <date>, no answer"` in Phase 2, and add the files it prints to the Step 8 commit. Leave the rest;
  don't copy a still-listed candidate into this handoff.
- **Stale starter prompts**: run `open_items.py prompts`. It lists open prompts whose ticket is
  closed or that are over two weeks old. Close one with `open_items.py close-prompt <path> --why "<what settled
  it>"` in Phase 2 only when this session worked on its ticket and has evidence: the ticket is closed, or the next
  step no longer holds. Add the files it prints to the Step 8 commit. Leave every other one; its age is not evidence.
- **Earlier decisions**: before a Pick up line or candidate ticket tells Alex to do something on a system a
  ticket owns, read that ticket's task-file Decisions. A correction to a fact goes in the owning doc (or that
  Decisions list), not only in the handoff.
- **Every copy of a corrected fact**: for each fact, date or decision this session corrected or replaced, search
  the vault for the old value and its subject (`grep -rn --include='*.md'`), and fix each live copy: state files,
  project pages, open prompts. Dated history (journals, old handoffs, archive) stays. List the files fixed under
  Artifacts.
- **Claims about another session**: read its own messages from Alex before writing that it did something unasked,
  and write "Alex's call" only for something Alex said.
- **Related work landed meanwhile**: before writing the Pick up line or prompts, check related tickets and
  `git log --since=<session start>` for commits from other sessions that could invalidate the plan.

Anything unverifiable goes in marked "unverified" or stays out. Never copy a status claim from an
older file unchecked: one wrong "done" spreads to every file written after it.

### Step 3: Print

Print to the conversation, skipping empty sections: **Session Summary**, **Artifacts**,
**Recommended Improvements**, **What's Next**. Templates in `references/templates.md`. What's Next
holds the Pick up line, each planned new-session prompt as `<slug> — <workstream> [parallel with: … | after: …]`,
and the candidate tickets, asked once.

---

## Phase 2: Write

### Step 4: Setup, one Bash call

```bash
date "+%Y-%m-%d %H:%M"; printenv CLAUDE_CODE_SESSION_ID || printenv CLAUDE_SESSION_ID; git -C <repo>/vault status --short
```

Use the returned time for every timestamp and filename; never estimate it. The session ID lets
Alex jump back with `claude --resume <id>`; if both variables are empty, omit it rather than
writing a placeholder. A session that spans midnight writes its journal entry to the date the
session started and names the dates the work happened. The status output tells Step 8 whether another
session has vault work in flight.

### Step 5: Write the files, in one parallel batch

The writes below are independent. **Issue them in a single message with parallel tool calls.** If
some fail, re-issue only the failed ones; never replay the whole batch.

- **Task files** (`references/task-file.md`): rewrite in place, or create from the template seeded
  from the Linear ticket. Stamp `as_of` and `session`. Set `status` to match Linear. Improvement
  ideas from ticket work go in its `## Recommended Improvements`, carried forward across rewrites.
- **Dated handoff** (template in `references/templates.md`): only the untracked work, then one Pick up line
  saying where the next session starts. Link task files instead of repeating them. No list of next steps: each
  candidate ticket is one `- [ ]` bullet under `## Candidate tickets`, one ticket per bullet, because
  `open_items.py close` strikes the whole line.
- **New-session prompts** (rules in `references/templates.md`). Write one when a next step is scoped,
  unblocked, and needs no decision from Alex first; always write one when Alex asks. **One prompt per
  workstream**: split when separate sessions could run at the same time (different tickets or domains,
  no step needing another's output); keep dependent steps in one prompt, in order. Each prompt stands
  alone. A ticketed prompt overwrites `PS-N.prompt.md`. Mark the prompt this session
  started from, and any `PS-N.prompt.md` whose ticket closed or whose next step no longer holds, with
  `open_items.py close-prompt <path> --why "<what settled it>"` (it writes `status: used`): a
  stale open prompt sends the next session to redo finished work, because every prompt that isn't marked as used
  still looks open.
- **Journal entry**: write it only with `journal.py write` (command, session START time and entry format in
  `references/templates.md` → Journal entry), never by hand. It prints the vault-relative file to commit and
  to put in the record's `journal` and `files`; a session's existing entry is rewritten in place.
- **Learnings**: append each one to the doc that owns its topic (`references/templates.md` → Learnings). The handoff
  or task file doesn't repeat it; at most one line pointing to where it went.

### Step 6: Check the caps

One call: `wc -w <task files> <handoff> <prompts>`. Caps: task file ≤400, dated handoff ≤500,
ticketed prompt ≤300, untracked prompt ≤450. Over? Apply the trim recipe
(`references/task-file.md` for task files, `references/templates.md` for the rest), rewrite, and
re-run `wc -w`. Decisions are the last thing to cut.
If the `task-file-cap` hook is on, it refuses an over-cap task file: trim first, then write once.

### Step 7: Linear

For each ticket worked on, in one parallel batch.
If `linear-ops` is installed, the calls are in its `references/workspace.md`; else use the Linear tools' own descriptions.
- **State**: update it when it changed.
- **Comment**: `Session: <session id>`, then 1–3 lines on what changed. First, check
  the ticket's comments (read in Phase 1) for one carrying this session's ID; if one exists, edit it instead of
  posting a second. The first time a task file is created, include its path.
  Add the prompt path when a prompt was written for the ticket.
- **New issues**: only those Alex asked for (Rule 2), with a label, a state and an assignee.
  If `linear-ops` is installed, follow its rules for new tickets.

### Step 8: Commit the vault

One commit, path-scoped to the files this handoff wrote — other sessions often have vault work in
flight:

`<repo>/bin/vault-commit -m "docs: handoff <PS-N or session-name>" <every file written in Step 5, relative to vault/: task files, the handoff, prompt files, the journal and any doc you appended to>`

It commits only those paths and pushes. On a `conflict` or `stash-conflict` result (exit 1), stop and tell Alex
(`<repo>/docs/memory.md` → When a commit conflicts); in unattended mode, retry as above instead. `offline` means
committed here and pushed by the next commit: fine.

"Nothing to commit" is fine.

### Step 9: Confirm

```
## Handoff Complete
**Task files:** vault/tasks/PS-N.md — created/updated (N words), or "none"
**Handoff:** vault/session-handoffs/<file>.md (N words), or "none (ticket work only)"
**Updated:** every existing doc the session changed (project page, used prompts), or "none"
**Journal:** vault/notes/journal/YYYY-MM-DD/<HHMM>-<sid8>.md
**Learnings:** <destinations> or "none"
**Linear:** <tickets updated / created>, "none" or "not connected"
**Commit:** <sha> · session <id>
**Repo:** <pushed | N unpushed on <branch>: <shas>>; CI: <green | red <link> | pending | none>
```

Then, if prompts were written, end with **Start the next session**: one fenced code block per
prompt, each holding a single line Alex copies verbatim, labelled by workstream, saying which run in
parallel:

```
Let's work on PS-N — follow vault/tasks/PS-N.prompt.md
```

Never tell Alex to open the file or to "paste everything below the line"; the one line is the whole
instruction.

**End the message with the `handoff-record` block**, every time, manual or unattended: the very last
thing in the message, nothing after it, not even a blank sentence. It's how the session-end hook
knows this session is captured, and where the next capture finds the journal entry and Linear
comments to edit. The block holds one JSON object, never YAML, even when nothing changed since the last
capture. Use exactly these keys, in a `handoff-record` fence (every file written goes in `files`):

```handoff-record
{"mode": "manual", "tier": "full", "tickets": ["PS-12"],
 "journal": "notes/journal/2027-01-04/0930-a1b2c3d4.md",
 "linear": {"PS-12": "<comment id>"},
 "files": ["tasks/PS-12.md", "tasks/PS-12.prompt.md", "notes/journal/2027-01-04/0930-a1b2c3d4.md"], "commit": "abc1234"}
```

Paths are vault-relative; `linear` maps each ticket to the ID of the comment this session wrote or edited;
`commit` is the vault commit sha, or `null` when it failed. `mode` is `auto` when the run carries
`[bob-runner]`, else `manual`. `tier` is always `full`.

## Writing quality

Facts only, no filler, nothing beyond what happened. Name files, shas, tickets. Link a vault file
rather than copying figures it already holds. Skip empty sections rather than printing "none".
