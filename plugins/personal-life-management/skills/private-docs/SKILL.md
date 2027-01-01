---
name: private-docs
categories: [vault-memory]
description: Manage personal documentation in the vault at vault/. Use when Alex references past context, makes decisions, discusses personal projects, goals or plans, or any topic that benefits from persistent documentation. Also use when Alex asks what Bob knows about a topic, wants to update their docs, or when conversations produce information worth preserving long-term.
---

# Private Docs — Vault Management

Read from, write to, and maintain Alex's personal documentation vault at `<repo>/vault/`.

## Where things go

**The map is `vault/guides/vault-playbook.md`**: every folder, the three kinds of file (live, durable, dated), and the
rule that each fact has one home. Read it before creating a file whose home isn't in the table below; never restate the
map elsewhere.

The rows asked most often:

| Topic | File |
|---|---|
| Who Alex is, how to work together | `life/alex-brief.md` |
| Current state | `planning/current-state.md` (live; its table lists every other live file) |
| The plan for the quarter | `planning/current-focus.md` |
| Where a ticket stands | `tasks/PS-N.md` |
| What one session did and left open | `session-handoffs/<date>-<time>-<name>.md` |
| A few sentences on a session | `notes/journal/<day>/`, written by `scripts/journal.py` |
| A project: what, why, lessons | `projects/<name>/overview.md` |
| How things work | `guides/` |
| Files nobody needs any more | `archive/` |

A new domain (`health/`, `travel/`) gets its folder with its first note, and a row in the playbook.

## Core Principles

1. **The vault is the source of truth** for personal life documentation
2. **GitHub** stores code; **Linear** tracks tasks; **vault** provides context and reference
3. **Check the vault first** when Alex references past context or personal information
4. **Recommend updates proactively** when conversations produce documentation-worthy information
5. **Auto-commit** after any write operation
6. **Design docs live in vault only** — code repos just have code

## When to Read

### Read without asking
- Alex references a specific topic by name
- Alex asks about past goals, decisions, or life events
- Alex asks "what do you know about [topic]"
- Starting a conversation that benefits from context

### Search strategy
0. **Facts that live outside the vault** (tickets, calendar): read them at their source, not from a vault copy
1. **Route by topic** using the table above, else the playbook's table
2. **Grep within folder:** `Grep pattern="keyword" path="<repo>/vault/<folder>/"`
3. **Broad search:** `Grep pattern="keyword" path="<repo>/vault/" glob="*.md"`
4. **Hub files for navigation:** `planning/current-state.md`, then the project page or the task file it links to

## When to Update

### High priority (strongly recommend)
- **Major decisions made** → the task file or the project page, with the reason and whose call it was
- **Goals completed or abandoned** → `planning/current-focus.md`
- **Significant life changes** → `life/alex-brief.md` if it will stay true, `planning/current-state.md` if it's about now
- **Project milestones** → `projects/<name>/overview.md`

### Medium priority (suggest if relevant)
- A lesson that outlives the session → the project page, or a guide in `guides/`
- Research or exploration → `projects/<name>/`, or a journal note when it belongs to no project

### How to recommend updates
Be specific: "This decision should go in the trip app's project page — I can capture the options, the reasoning, and the expected outcome."

## Writing Notes

### Before creating a file
Grep the vault for the topic first — a duplicate is worse than a long file.
- **Update** the existing file when the new material extends its topic, corrects it, or is under ~50 lines
- **Create** a new file when the topic is distinct, serves a different purpose, or would push the existing file past ~300 lines
- **Merge** when two files overlap heavily or one is a subset of the other — then move the loser to `archive/`
- **Unsure where it goes?** Put it in a journal note (`python3 <repo>/scripts/journal.py note --day <today> --time <HH:MM> --slug <topic> --file <f>`; `--sensitive` for private content). Promote it later.

Link every new file from a file that is already linked. An unlinked file is lost.

### Writing quality
Before writing or updating vault content, apply the principles from `references/writing-principles.md`:
- Front-load the point in every section
- Be specific — use numbers and names, not vague quantifiers
- Tables over prose for structured data
- Run the self-edit checklist on content longer than 200 words

### Pre-write verification
Before writing any vault file, verify technical claims in the draft:

1. **List** every specific name referenced — file paths, account names, tool names, figures, dates, URLs
2. **Check** each one: was it verified in this session? Verification means:
   - Grep/Glob confirmed the file or resource exists
   - A tool call confirmed the data (Linear, a calendar, etc.)
   - Alex stated it explicitly in this session
   - It was read from an existing vault file
3. **Act** on unverified claims:
   - Verify now (preferred) — run the check
   - Mark `[unverified]` — if verification isn't feasible
   - Remove — if the claim isn't essential
4. **Never** invent plausible-sounding specifics. If unsure of an exact name, say so or omit it.

### Frontmatter convention
```yaml
---
title: Note Title
created: YYYY-MM-DD
updated: YYYY-MM-DD
tags: [domain-tag, type-tag, optional-topic-tags]
---
```

Tags are optional: the folder says the domain. `title`, `created`, `updated` are not, except in the files the playbook lists as exceptions.

**Live files** (current-state facts that go stale) also carry `as_of: YYYY-MM-DD` and `refresh: weekly|monthly|quarterly|event` (`event` + `review_by: YYYY-MM-DD` when the event has a date). `as_of` moves only on a full refresh (every section checked against its sources); a targeted update leaves `as_of` alone and dates the bullet it touched: `(2027-01-04)` when Bob checked it, `(Alex, 2027-01-04)` when Alex said it. `planning/current-state.md` indexes them. Before citing a live file, look at its row there: if it says STALE, give its date first and offer a refresh.

**Identifiers and documents** (SSN, account or passport numbers, tax returns, statements, ID scans,
medical records) never go in the vault: the vault keeps the facts and last 4 at most. `vault-commit`
refuses a file holding an SSN or card number. Name files, never folders: it doesn't check what is in a folder.

**Sensitive files** carry `sensitive: true` (list them: `grep -rl '^sensitive: true' <repo>/vault`). Never quote them into derivative content — journals, handoffs, task files — or anything external. Refer to them abstractly.

**Generated blocks** — never hand-edit text between `<!-- BEGIN GENERATED: … -->` and `<!-- END GENERATED: … -->`. The freshness table in `planning/current-state.md` is built from live-file frontmatter: change the source file's `as_of`/`refresh`, run `python3 <repo>/plugins/personal-life-management/scripts/vault_freshness.py` (`--check` to verify without writing), and commit `planning/current-state.md` with the session's other vault writes.

### File naming
- Lowercase kebab-case: `my-new-note.md`
- Date-prefixed for time-bound docs: `YYYY-MM-DD-topic.md`

### Linking
- Wikilinks with the path from the vault's root: `[[projects/trip-app/overview]]` or `[[projects/trip-app/overview|Display Text]]`
- Generic names (`overview`, `index`, `report`, `README`, `state`, `notes`) say nothing without their path

### Moving or renaming a file
1. Find every reference before moving: `grep -rn '<old name>'` over the vault and `<repo>` (skills, scripts), both the bare name and the path.
   Moving files into a new subfolder? Also grep scripts for globs over the old folder (`glob("notes/*draft*.md")`): a glob names no file, so the name grep misses it and the script silently stops finding the moved files.
2. A reference inside a `<!-- BEGIN GENERATED: … -->` block is never edited: after the move, re-run the generator that owns the block (`planning/current-state.md` → `vault_freshness.py`) and commit what it rewrote.
3. Fix the other references in the same commit. A finished plan or a log may keep the old path: it records what was true then.
4. A file moved one folder deeper breaks its relative `](…)` links: check them.

## Auto-Commit After Writes

Run `<repo>/bin/vault-commit -m "docs: <description>" <paths>`, `paths` = the files you wrote, relative to the vault.

The commit also pushes; there is no separate push step. On `conflict` or `stash-conflict`, stop and tell Alex: `<repo>/docs/memory.md` → When a commit conflicts.

## Common Workflows

### Starting a conversation
1. Read `planning/current-state.md`, then the topic's own file (check `as_of` first)
2. Check other files on the topic

### After a decision
1. Discuss options and reasoning with Alex
2. Update the task file or the project page

### Creating a new note
1. Search for an existing file; use the topic → file mapping to find the right location
2. Create with proper frontmatter
3. Link it from a file that is already linked, and add wikilinks to related notes
4. Auto-commit

### After completing important work
1. If learning → update the project page or `guides/`
2. If project milestone → `projects/<name>/overview.md`
3. If decision → the task file or the project page
