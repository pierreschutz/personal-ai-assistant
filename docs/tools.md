# The tools

Bob is built on other people's software. This page says what each tool does and holds, why this one, and what you'd need to
replace it. Prices change, so there are none here.

| Tool | Do you need it for what's here? |
|---|---|
| [Claude Code](#claude-code) | Yes |
| [Git and GitHub](#git-and-github) | Git, yes. Any git remote will do |
| [Linear](#linear) | Only for tickets |
| [macOS](#macos) | Only for automatic handoffs and the task board's list of sessions |
| [Boards on claude.ai](#boards-on-claudeai) | Only for the [task board](task-board.md). Its demo runs without an account |
| [BigQuery](#bigquery-on-google-cloud), [MCP gateway](#mcp-gateway) | No. Their code is not published yet |

## Claude Code

- **What it does:** it runs Bob. It's an AI agent from Anthropic that works in a terminal, reads and edits files, and runs
  commands.
- **What it holds:** nothing that has to last. That goes to the vault, Linear or a repo.
- **Why this one:** it reads its instructions from a `CLAUDE.md` file, opens skills when they're needed, and runs hooks at
  fixed moments. It can also resume a closed session, which automatic handoffs depend on.
- **To replace it:** the notes are plain Markdown, and `vault-commit` and `journal.py` are ordinary command-line programs.
  Those work without Claude Code. They need git and Python, and like most of the scripts they don't run on Windows.
  The hooks and the runner are written for Claude Code.

## Git and GitHub

- **What they hold:** the notes, in a private repo of their own, and the code of each project.
- **Why these:** several sessions can change the notes at once, and git keeps every version.
- **To replace GitHub:** any git remote works for the vault. [The memory guide](memory.md#try-it) uses a folder on the same
  computer. The handoff skill checks pull requests with GitHub's `gh` command, so that part would have to change.

## Linear

- **What it holds:** tasks and projects, and nothing else.
- **Why this one:** each ticket has a state, a due date, labels and comments. I see the same tickets in the app that Bob sees
  through the connector. It also has an API that scripts can ask.
- **To replace it:** you'd need a tracker that Claude can write to. Then rewrite the `linear-ops` skill, the hook
  `linear-save-issue.py`, the client `linear_api.py`, the Linear steps of the handoff skill, and the lookups of ticket titles
  and states in `task-file-pointer.py` and `open_items.py`. Without a tracker, memory and handoffs still work.

## macOS

- **What it does:** the runner asks it when the computer last started, and uses its notifications.
- **To replace it:** rewrite those parts of [`bob_runner.py`](../scripts/bob_runner.py) for your system. Without the runner,
  type `/handoff` before you close a session.

## BigQuery, on Google Cloud

Not published yet.

- **What it holds:** my health and finance data.
- **Why this one:** the data comes from many places. In one database, Bob can query all of it with SQL.
- **To replace it:** another SQL database that Bob can query.

## Boards on claude.ai

The [task board](task-board.md) is here. The others are not published yet.

- **What they do:** each board is a web page about one topic, such as tasks or health.
- **Why these:** they read live data through the connections Claude already has, and there's nothing to host.
- **To replace them:** a small website with its own login and its own connections to the data.

## MCP gateway

Not published yet.

- **What it does:** MCP is a standard way to give an AI model extra tools. The gateway is one private server on Google Cloud
  that offers several tools behind one login.
- **Why:** Claude connects to one server instead of one for each tool.
- **To replace it:** run a separate MCP server for each tool.
