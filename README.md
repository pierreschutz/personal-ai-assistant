# Bob

Bob is my personal assistant. It's [Claude Code](docs/tools.md#claude-code), an AI agent that works in a terminal, plus
the notes, instructions and scripts I've built around it. Each session, Bob reads what the last one left, does the work, and
writes down what the next one needs.

![Bob is Claude Code with instructions, skills and hooks. It reads and writes notes in the vault, tasks in Linear and code in git repos. If nobody asked for a handoff, the runner can have Bob write one into the vault after the session.](docs/architecture.svg)

- **The vault** is a folder of Markdown notes. It's Bob's memory.
- **Linear** is a web app for tasks. Tasks are tickets there.
- **Skills** are pages of instructions, one for each kind of work. Bob opens one when it needs it.
- **Hooks** are small scripts that Claude Code runs at fixed moments. They catch some of what instructions alone can miss.
- **A handoff** is a note that one session writes for the next.
- **The runner** is a script that can have Bob write the handoff if I close a session without asking for one.

More in [how the parts connect](docs/architecture.md).

**See it filled in:** [the task board, with example data](https://pierreschutz.github.io/personal-ai-assistant/). It's the page I
look at to see what needs me. No account needed, and it works on a phone.

## What I use it for

I use it to get more done. That covers:

- **Side projects:** planning them, building them, picking them up again later.
- **Finances:** spending, taxes, investments.
- **Health:** training, sleep, food.
- **Everything else:** travel, home, career, email.

## One piece of work, from start to finish

I don't publish my own notes, so this is Alex Moreau's, set in January 2027. Alex is fictional, and so are the app and the
ticket. The links go to Alex's notes, and to the code that works with them.

Alex wants a small app that answers one question: where could I go this weekend?

1. **The ticket.** The work is PS-12 in Linear. The [Linear skill](plugins/personal-life-management/skills/linear-ops/SKILL.md)
   tells Bob how to create a ticket, move it and close it. A [hook](plugins/personal-life-management/hooks/linear-save-issue.py)
   refuses a new ticket if its labels are missing.
2. **The task file.** The ticket takes several sessions, so it gets [one page](example-vault/tasks/PS-12.md): the goal, what's
   done, what's left, and who decided what. When Alex types "Let's work on PS-12", a
   [hook](plugins/personal-life-management/hooks/task-file-pointer.py) tells Bob to read that page first.
3. **The session.** In the third session, Bob adds a button to save a trip. Alex tries it, starts the app again from another
   folder, and the trip is gone. Alex has to leave before it's fixed.
4. **The handoff.** Bob writes [what happened](example-vault/session-handoffs/20270104-1810-trip-app.md): what was done, what
   failed and why, and where to start. Bob also updates the task file. The
   [handoff skill](plugins/personal-life-management/skills/handoff/SKILL.md) says how. Alex can ask for it. On a
   Mac, the [runner](scripts/bob_runner.py) can also start it after the terminal is closed.
5. **The next session.** Before Alex types anything, a [hook](plugins/personal-life-management/hooks/session-preflight.py) gives
   Bob a few lines. This is part of what it prints for Alex's notes on January 5:

   ```text
   Stale live files (1): planning/current-focus (due 12-20). […]
   Candidate tickets (2) from handoffs: […]
   Latest handoffs: vault/session-handoffs/20270104-1810-trip-app.md.
   ```

   So Bob knows that one note is out of date, that there are two ideas to ask Alex about, and which handoff to read. Alex
   types "Let's work on PS-12". The task file says to start with a test for the lost trips.

The ticket isn't done while its task file still lists open work. You can check that without an account, from a clone:

```bash
python3 plugins/personal-life-management/scripts/close_gate.py PS-12 --vault example-vault
```

It lists the two things left to do.

## The tools, and why each

I use other people's software on purpose, and I left it in. Showing how it all works together is the point.

| Tool | What it does here | Why |
|---|---|---|
| Claude Code | Runs Bob | It works with files and commands, and I can extend it with skills and hooks |
| Linear | Holds tasks and projects | Each ticket has a state, a due date and a history, and I can open it without Bob |
| BigQuery, on Google Cloud | Holds my health and finance data | Data from many places is in one database, and Bob can query it with SQL |
| Boards on claude.ai | Show a topic on one page | They read live data, and I don't have to host them |
| A private MCP gateway | Gives Claude extra tools | MCP is the standard Claude uses to connect to other services. The gateway puts several behind one login |

[docs/tools.md](docs/tools.md) says what you'd need to replace each one.

## What's published

| Piece | Where | Status |
|---|---|---|
| Bob's instructions | [CLAUDE.md](CLAUDE.md) | Here |
| Memory | [docs/memory.md](docs/memory.md), [example-vault/](example-vault/CLAUDE.md) | Here |
| Tasks in Linear | [docs/linear.md](docs/linear.md) | Here |
| Handoffs | [docs/handoffs.md](docs/handoffs.md) | Here |
| Task board | [docs/task-board.md](docs/task-board.md), [demo](https://pierreschutz.github.io/personal-ai-assistant/) | Here |
| MCP gateway | | Not published yet |
| Health, and the data warehouse | | Not published yet |
| Finance | | Not published yet |
| Travel, home, career and other areas | | Not published yet |

Skills that collect data from websites are left out. So are my own notes, and the settings that say what Bob may run without
asking.

## Borrow a part

Memory, Linear, handoffs and the task board each have a guide. It lists the files to copy, how to set them up and what to change. Start with the
part you need: [memory](docs/memory.md#borrow-it), [Linear](docs/linear.md#borrow-it),
[handoffs](docs/handoffs.md#borrow-it-for-your-own-project) or the [task board](docs/task-board.md#borrow-it). To try it all in a clone, [install the skills and
hooks as one plugin](docs/handoffs.md#use-it-in-this-repo). You set up the vault and Linear by hand.

## How it's made

This repo is generated from my private one. Only files on an approved list get in. They're checked for personal data, and each
one is read by me or by Claude before a release. Changes start in the private repo, so I don't take issues or pull requests
here.

I'm Pierre Schutz. My other projects are on [pierreschutz.com](https://pierreschutz.com).

Shared as is, under the [MIT license](LICENSE). Last release: January 1, 2027.
