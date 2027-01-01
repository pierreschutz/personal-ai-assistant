# The vault

This folder is Bob's memory: plain Markdown files that a session reads when it starts and updates before it ends.
Tasks live in Linear and code lives in its own repos. What goes where: [the playbook](guides/vault-playbook.md).

**This is an example.** Alex Moreau is fictional, and so are the job, the app and the ticket. The notes cover the first
days of January 2027. Only the third session has its handoff and journal entry here, to keep the example short.

## A tour for visitors

Alex is building a small app that plans weekend trips, over several sessions. Read in this order:

1. [The handoff](session-handoffs/20270104-1810-trip-app.md): what one session left for the next.
2. [The task file](tasks/PS-12.md): where ticket PS-12 stands now, rewritten after each session.
3. [The project page](projects/trip-app/overview.md): what the app is and what has been learned.
4. [The journal entry](notes/journal/2027-01-04/0930-a1b2c3d4.md): the same day in a few sentences.
5. [The current state](planning/current-state.md): which notes are fresh. One is stale, on purpose.

## Read rules for Bob

- Start with `life/alex-brief.md` and `planning/current-state.md`. For "let's work on PS-12", read `tasks/PS-12.md`
  before the ticket.
- A file with `as_of` and `refresh` is live: it was true on its `as_of` date. If the table in
  `planning/current-state.md` says STALE, tell Alex the date before you use anything from it, and offer to refresh it.
- A handoff or a journal entry says what was true that day. For what is true now, read the task file or the project page.
- If two files disagree, the one that owns the fact wins (see the playbook). Fix the other one.
- Never quote a file marked `sensitive: true` in another note or outside the vault.
- If you looked and found nothing, say where you looked.

## Write rules for Bob

- Search before you create a file. Most facts already have a home.
- Put the date and the source next to a fact that came from Alex: `(Alex, 2027-01-03)`.
- Commit every file you changed before the session ends.
