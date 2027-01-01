---
title: Vault Playbook
created: 2027-01-02
updated: 2027-01-02
tags: [guide]
---

# Vault Playbook

What goes where, and how to keep it true. An assistant forgets everything between sessions, so whatever isn't written
here, in Linear or in a repo is lost. A wrong note is worse than a missing one, because the next session believes it.

## Three places, one job each

| Place | Holds |
|---|---|
| The vault | Context: who, why, what was decided, what was learned |
| Linear | Tasks: every piece of work is a ticket, such as PS-12 |
| Code repos | Code, and nothing else |

## Three kinds of file

| Kind | What it says | How it changes | Example |
|---|---|---|---|
| Live | What is true now | Rewritten, and has a date to check it by | [[planning/current-state]] |
| Durable | What rarely changes | Edited when the fact changes | [[life/alex-brief]] |
| Dated | What was true that day | Not rewritten later | [[session-handoffs/20270104-1810-trip-app]] |

Don't mix them. A status in a durable file goes wrong without anyone noticing.

A task file is a special case. It always says where its ticket stands, but it has no `refresh` line, because the ticket
decides when it is out of date, not the calendar.

## Where things go

| Topic | File |
|---|---|
| Who Alex is, how to work together | `life/alex-brief.md` |
| What is going on now | `planning/current-state.md` |
| The plan for the quarter | `planning/current-focus.md` |
| Where a ticket stands | `tasks/PS-N.md`, at most 400 words |
| What one session did and left open | `session-handoffs/<date>-<time>-<name>.md`, at most 500 words |
| A few sentences on each session | `notes/journal/<day>/<time>-<session>.md` |
| A project: what, why, lessons | `projects/<name>/overview.md` |
| How the vault works | `guides/` |
| Files nobody needs any more | `archive/` |

This example has only the folders Alex uses so far. Add one, such as `health/` or `travel/`, with its first note.

## One home per fact

Each fact is written in one file. Other files link to it. Two copies drift apart, and then nobody knows which is right.

- The seven-day limit of the forecast is in the project page. The handoff tells how it was found and links there.
- When a fact changes, search the vault for the old value and fix every live or durable file that has it.
- Dated files keep the old value. They say what was known that day.

## Source tags

Put the source and the date after a fact that someone could doubt later: `(Alex, 2027-01-03)`.

- `Alex` means Alex said it. Bob never writes that for something Bob worked out.
- A date alone means Bob checked it that day.
- `[unverified]` means nobody has checked it yet.
- A decision also gets its reason and whose call it was. Without the reason, the next session opens the question again.

## Live files

A live file has two extra lines at the top:

```yaml
as_of: 2027-01-04
refresh: weekly
```

| `refresh` | Stale after |
|---|---|
| `weekly` | 14 days |
| `monthly` | 6 weeks |
| `quarterly` | 4 months |
| `event` | the date in `review_by`, if there is one |

- Move `as_of` only after checking the whole file. If you fixed one line, put the date on that line instead.
- `vault_freshness.py` writes the table in [[planning/current-state]]. Never edit that table by hand.
- Stale doesn't mean wrong. It means: say how old it is, and check before you rely on it.

## From one session to the next

1. At the start, Bob reads the brief, the current state, and the task file or the newest handoff.
2. During the work, decisions and lessons go to the file that owns them.
3. At the end, Bob rewrites the task file, writes a handoff if something is left that the task file can't hold, and adds
   a journal entry.
4. New ideas go under "Candidate tickets" in the handoff. They become tickets only if Alex says yes.
   Either way, Bob strikes them out once Alex has been asked.

## Writing a note

- Search first. Add to an existing file unless the topic is new.
- Start the file with `title`, `created` and `updated`. Name it in lower case with hyphens.
- Three exceptions. A task file is named after its ticket and has `as_of` instead of `updated`. A journal entry is named
  after its time and session and has one `date`. `CLAUDE.md` has no header.
- Link notes with their path: `tasks/PS-12` inside double square brackets. A note nobody links to is a lost note.
- Put private notes behind `sensitive: true` at the top. Bob never quotes those anywhere else.
- Passwords, scans of documents and identifiers (social security, passport, account and card numbers) never go in the
  vault. Keep at most the last four digits. `vault-commit` refuses a file with a social security or card number.
