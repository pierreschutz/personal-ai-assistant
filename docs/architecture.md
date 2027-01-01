# How the parts connect

Three places hold everything, and each has one job:

| Place | Holds | Example |
|---|---|---|
| The vault, a folder of Markdown notes | Context: who, why, what was decided, what was learned | [The task file of PS-12](../example-vault/tasks/PS-12.md) |
| Linear, a web app for tasks | Tasks, which are tickets there | PS-12 |
| Git repos | Code, and nothing else | Alex's `trip-app` |

Claude Code works on all three. It forgets everything between sessions, so what isn't in one of them is lost.

![The vault, Linear and git repos around Claude Code, with the runner below it.](architecture.svg)

## What makes Claude Code into Bob

| Part | What it is | When it's used |
|---|---|---|
| [`CLAUDE.md`](../CLAUDE.md) | The main instructions: what to read first, which skill to use, what never to do | In every session |
| Skills, in `plugins/personal-life-management/skills/` | One folder of instructions for each kind of work | When the work needs it |
| Hooks, in `plugins/personal-life-management/hooks/` | Small scripts that Claude Code runs at fixed moments | Every time, whether Bob remembers or not |
| Scripts, in `scripts/`, `bin/` and the plugin's `scripts/` | Programs that do one thing the same way each time, such as committing a note | When Bob, a hook or you run them |

An instruction can get missed in a long session. That's why some checks are hooks.
[`hooks.json`](../plugins/personal-life-management/hooks/hooks.json) lists all five:

| Moment | Hook | What it does |
|---|---|---|
| A session starts | `session-preflight.py` | Tells Bob what the last sessions left, and which notes are out of date |
| You send a message | `task-file-pointer.py` | If it names a ticket, points Bob to its task file |
| Before and after a ticket change | `linear-save-issue.py` | Refuses a change that breaks a rule, and warns about a likely duplicate |
| Before a task file is changed | `task-file-cap.py` | Refuses one that gets longer than 400 words |
| A session ends | `log-session-time.py` | Automatic handoffs on: queues one. Off, the default: if the session did some work, a small model writes a short journal entry, and the hook commits and pushes it |

## One session, step by step

1. `session-preflight.py` pulls the vault and adds a few lines to the session: the newest handoffs, stale notes, and ideas
   for tickets that nobody has answered yet.
2. You write "Let's work on PS-12". `task-file-pointer.py` names the task file. Bob reads it, then the ticket.
3. Bob works in the project's own repo. Decisions and lessons go into the vault, each in the one file that owns it.
4. You type `/handoff`. Bob checks what was done against git and Linear, rewrites the task file, writes a journal entry and
   comments on the ticket. If something is left that no ticket covers, Bob also writes a handoff.
5. `vault-commit` commits the files Bob names, and pushes them.

If you close the session without `/handoff`, the runner can do steps 4 and 5. It waits a minute, resumes the session without a
terminal, and has Bob run the same skill. This is off until you switch it on, and it needs a Mac.

**Until then, closing a session still writes something.** If it had more than three messages, and it edited files, ran commands or
took more than five minutes, a small model writes a few sentences about it in the journal. The hook commits that entry and
pushes it to the vault's remote. A session that already has a journal entry, for example from `/handoff`, keeps the one it has.

## When a part is missing

| Missing | Effect |
|---|---|
| Linear | Notes and handoffs still work. The handoff skips its Linear steps |
| The Linear API key | Bob can still change tickets. The hook can't always tell which ticket is being closed, and then it says so |
| The runner | No automatic handoffs, only the short journal entry. `/handoff` still works |
| A remote for the vault | Notes are committed on your computer, but not pushed |

At the start of a session, one line that begins with "Not set up" names the last three.

## Read more

- [Memory](memory.md): the vault, safe commits, the journal, stale notes.
- [Linear](linear.md): states, labels, and the checks on ticket changes.
- [Handoffs](handoffs.md): the skill, the queue, the runner, and what can go wrong.
- [The task board](task-board.md): a page that shows tickets, sessions and goals, with a demo.
- [Tools](tools.md): each outside tool, and what you'd need to replace it.

Not published yet: the other boards, the MCP gateway and the data warehouse. The other boards are pages like the task board, about health
or money. The gateway gives Claude extra tools. The warehouse holds health and finance data.
