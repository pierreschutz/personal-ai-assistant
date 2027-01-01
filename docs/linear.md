# Linear

Linear is a web app for tasks. Tasks are tickets there, and each has a number, such as PS-12. Bob creates
tickets, moves them and closes them. A skill, a page of instructions, tells Bob how. Hooks, small scripts that Claude Code
runs at fixed moments, check the result every time, because instructions get missed in a long session.

## The ideas

- **Each state means one thing.** Backlog is an idea, Todo is a promise, Waiting is blocked on someone else. A ticket with
  a due date is never in Backlog, where nobody looks. A Waiting ticket always has a date to check back.
- **Search before creating.** Bob looks for the same ticket first. After a create, a hook compares the title with every
  open ticket and warns if one looks the same.
- **Required labels.** Each ticket says what kind of work it is and where it can be done, so "what can I do from my
  phone?" has an answer. A hook refuses a new ticket without them.
- **A check before closing.** A hook refuses to close a ticket while its [task file](../example-vault/tasks/PS-12.md) still
  lists something open. It needs an API key, see below.
- **A cap on projects.** A big build is 2 points, a small one 1, and the active ones must stay under a total.
- **Projects follow their tickets.** Starting a ticket starts its project. A project closes only when no ticket in it is
  open.

## The files

| File | What it does |
|---|---|
| `plugins/personal-life-management/skills/linear-ops/` | The instructions: `SKILL.md`, and seven reference pages that Bob opens when needed |
| `plugins/personal-life-management/config/linear-config.json` | Your workspace: ids, and the names of your labels and states |
| `plugins/personal-life-management/config/linear-labels.json` | The groups of labels, and which tickets need one |
| `plugins/personal-life-management/hooks/linear-save-issue.py` | Checks every ticket change before it is sent, and reads the answer after |
| `plugins/personal-life-management/scripts/close_gate.py` | Lists what is still open in a ticket's task file |
| `scripts/linear_api.py` | A small client for Linear's API, for scripts |
| `scripts/project_root.py` | Finds the folder with the vault, also from a linked git worktree |
| `plugins/personal-life-management/hooks/task-file-pointer.py` | When you write "let's work on PS-12", tells Bob to read its task file, and names the session after the ticket |
| `plugins/personal-life-management/hooks/task-file-cap.py` | Refuses a task file longer than 400 words |

The scripts need git and Python, and nothing outside Python's standard library. They are written for
Python 3.10 or newer, and tested on 3.12 on macOS.

## What the hook on ticket changes does

| When | What |
|---|---|
| Before any change | Refuses a label or state whose name isn't in your config |
| Before a create | Refuses a ticket without its required labels or an assignee, with a due date in Backlog, or with a placeholder id from the config |
| Before closing or marking as a duplicate | Refuses while `## Pending` in `vault/tasks/PS-N.md` has an open item |
| After a create | Warns if an open ticket has nearly the same title, or if the description is almost empty |
| After an error that a retry can't fix | Refuses further changes in that session, so Bob tells you instead of trying again |

**The close check needs an API key.** Linear's current connector closes a ticket by a long id, not by PS-12. The hook asks
Linear which ticket that is, with the key in `LINEAR_API_KEY`. Without the key, the ticket closes, and Bob gets a note that
nothing was checked. The skill tells Bob to run `close_gate.py` before closing, which needs no key.

Set the key in the terminal you start `claude` from, for example with `export LINEAR_API_KEY=…` in your shell's startup
file: a hook sees the variables Claude Code was started with. (Checked with a test variable in Claude Code 2.1.358, started
in a terminal. The desktop app wasn't checked.)

If the hook can't tell, it lets the change through. For an id it can't match, it leaves a note that says which check was
skipped. It is silent if there is no task file, if it can't look for duplicates, or if the ticket comes from a Linear
template, whose labels it can't see. It only sees changes made in Claude Code, not those made in the Linear app.

It doesn't check that Bob searched first, or that you asked for the ticket. Those are rules in the skill.

## Try it without Linear

From the root of this repo. This is a new ticket with only one label and no assignee:

```bash
echo '{"hook_event_name": "PreToolUse", "tool_name": "mcp__Linear__CreateIssue", "tool_input":
  {"title": "Show saved trips", "state": {"name": "Todo"}, "labels": [{"name": "build"}]}}' |
  python3 plugins/personal-life-management/hooks/linear-save-issue.py
```

The answer is `"permissionDecision": "deny"`, with what is missing. And this is what stops PS-12 from being closed:

```bash
python3 plugins/personal-life-management/scripts/close_gate.py PS-12 --vault example-vault
```

It lists two open items and exits with 1.

## Borrow it

Copy these files at the paths in the table above, because they find each other by path:

- **The hook on ticket changes:** `linear-save-issue.py`, `close_gate.py`, `linear_api.py`, `linear-config.json` and
  `linear-labels.json`.
- **The skill:** the whole `linear-ops` folder, `linear-config.json`, `linear-labels.json` and `close_gate.py`. Only the
  `linear-ops` folder moves: put it in `.claude/skills/`, where Claude Code looks for skills. It also names this page,
  `docs/linear.md`, and the `private-docs` skill from [memory.md](memory.md): take them too, or remove the lines.
- **The task-file hooks:** `task-file-pointer.py` with `project_root.py`, and `task-file-cap.py`, which works alone.

The close check and the task-file hooks expect your notes in a folder called `vault`, with one file per ticket,
`vault/tasks/PS-12.md`. Without one, they find nothing to check. A file `PS-12.prompt.md` next to it is optional: a prompt
that one session wrote to start the next. The pointer hook names it too, unless its `status` says it was used.

Then connect Linear to Claude, in one of two ways:

- On claude.ai, in Settings → Connectors, add Linear. Claude Code gets it too if you log in with the same account.
- Or in a terminal: `claude mcp add --transport http linear-server https://mcp.linear.app/mcp`. Then type `/mcp` in Claude
  Code to log in.

And add the hooks to `.claude/settings.json` in your project. Skip this if you installed the whole plugin, as in
[handoffs.md](handoffs.md#use-it-in-this-repo): its `hooks.json` has them, and each would run twice.

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "mcp__.*[Ll]inear.*__(CreateIssue|UpdateIssue|BulkUpdateIssue|save_issue)$",
        "hooks": [{"type": "command", "command": "python3 \"$CLAUDE_PROJECT_DIR/plugins/personal-life-management/hooks/linear-save-issue.py\""}]
      },
      {
        "matcher": "Write|Edit|MultiEdit",
        "hooks": [{"type": "command", "command": "python3 \"$CLAUDE_PROJECT_DIR/plugins/personal-life-management/hooks/task-file-cap.py\""}]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "mcp__.*[Ll]inear.*__(CreateIssue|UpdateIssue|BulkUpdateIssue|save_issue)$",
        "hooks": [{"type": "command", "command": "python3 \"$CLAUDE_PROJECT_DIR/plugins/personal-life-management/hooks/linear-save-issue.py\""}]
      }
    ],
    "UserPromptSubmit": [
      {
        "hooks": [{"type": "command", "command": "python3 \"$CLAUDE_PROJECT_DIR/plugins/personal-life-management/hooks/task-file-pointer.py\""}]
      }
    ]
  }
}
```

**Check your tool names before you rely on the hook on ticket changes.** It knows four tools: `CreateIssue`, `UpdateIssue`,
`BulkUpdateIssue` and `save_issue`, on any server with `linear` in its name. If your server names them differently, such
as `create_issue`, the hook does nothing and doesn't say so. Type `/mcp` in Claude Code to see your tool names.

The skill uses names of this kind too, in `SKILL.md` and in all its reference pages. If yours differ, go through the whole
`linear-ops` folder. The arguments may differ too, not only the names.

## Fill in your workspace

1. **Team key.** Tickets are called `PS-12`, and `PS` is written in the code. The easiest way is to give your Linear team the
   key `PS`. Otherwise, do [these edits](#another-team-key) first: with another key, the checks silently find nothing.
2. **States.** In Linear, give your team the states in `valid_states`. `Waiting` is the one you probably have to add, in
   the same group as Todo. You can change the list, but `Backlog`, `In Progress`, `Done` and `Canceled` must keep these names.
   The due date check, the session title and the close check look for them. To rename one, also change `CLOSING_STATES`,
   `STARTED_STATE`, `IDEA_STATE` and `STATE_TYPES` in `linear-save-issue.py`. `STATE_TYPES` also has `Todo` and `Duplicate`.
3. **Labels.** Choose yours in `linear-labels.json`. `trip-app` is Alex's. Keep a group called `Track`, with `build` and
   `life`: the hook builds on it. Write the same labels in `valid_labels` and in the skill's `labels.md`, which
   tells Bob when to use each. Then create them in Linear.
4. **Ids.** An id of zeros in `linear-config.json` is a placeholder. The hook refuses a new ticket that carries one. Checks by
   name work without any id. Claude can also send a label or a state by its id, and the hook can only check those it
   finds in the file. For the others it leaves a note.

This prints your user, team, state and label ids. It needs a personal API key from Linear's settings in `LINEAR_API_KEY`:

```bash
curl -s https://api.linear.app/graphql -H "Authorization: $LINEAR_API_KEY" -H "Content-Type: application/json" \
  -d '{"query": "{ viewer { id name } teams { nodes { id key } } workflowStates(first: 100) { nodes { id name team { key } } } issueLabels(first: 250) { nodes { id name } } }"}' |
  python3 -m json.tool
```

| Field in `linear-config.json` | What it is | Used by |
|---|---|---|
| `team_id` | Your team | the skill |
| `team_key` | The letters in front of its ticket numbers, as a note. Changing it here changes nothing | nothing |
| `assignee_id` | Your user id. Every ticket gets an assignee | the skill, the hook |
| `hygiene_warn_only` | `true`: an incomplete new ticket gets a warning instead of a refusal | the hook |
| `valid_labels`, `valid_states` | The names the hook accepts | the hook |
| `label_ids`, `state_ids` | The same names with their ids | the skill, the hook |
| `project_status_ids`, `project_label_ids` | Ids for projects. Bob can look them up when a project first needs them | the skill |
| `template_ids` | Optional templates you made in Linear | the skill |

Keep the API key out of git. With it, the hook can also look for duplicates, find the task file of a ticket that Claude
names by id, and put the ticket's title on the session. It keeps a copy of your open tickets' titles in
`.local/linear-open.json` for ten minutes. This repo's `.gitignore` has `/.local/`. In a project of your own, add it.

Change these for yourself:

- The skill and some messages say "Alex".
- The project cap is a number in the skill's `project-lifecycle.md`. The 5 there is an example.

### Another team key

Only if your team's key isn't `PS`. Change it in each of these places:

| File | Where |
|---|---|
| `plugins/personal-life-management/hooks/linear-save-issue.py` | `TICKET` |
| `plugins/personal-life-management/hooks/task-file-cap.py` | `TASK_RE` |
| `plugins/personal-life-management/hooks/task-file-pointer.py` | `TICKET` and `WORK_ON`, in small letters, and the functions `tickets_in` and `work_ticket` |
| `scripts/linear_api.py` | `TEAM` |
| `plugins/personal-life-management/scripts/open_items.py`, from [memory.md](memory.md) | `TICKET`, `PROMPT_TICKET`, and the functions `tickets`, `linear_states` and `open_prompts`. Each `t[3:]` cuts off `PS-`: change the 3 if your key isn't two letters long |
| `plugins/personal-life-management/skills/linear-ops/` | Every `PS` |
| `CLAUDE.md`, if you use it | Every `PS` |

In the tests of these files, replace every `PS` and `ps` too: `test_linear_save_issue.py`, `test_task_file_cap.py`,
`test_task_file_pointer.py`, `test_linear_api.py`, `test_open_items.py`. The file names in your `vault/tasks/` start with
your key.

## Run the tests

They need `pytest`, and use no network and no API key. They use Alex's labels, so some fail once you change those:

```bash
python3 -m pytest tests/test_linear_api.py plugins/personal-life-management/scripts/test_close_gate.py \
  plugins/personal-life-management/hooks/test_linear_save_issue.py \
  plugins/personal-life-management/hooks/test_task_file_cap.py \
  plugins/personal-life-management/hooks/test_task_file_pointer.py
```

## See it on a page

The [task board](task-board.md) shows tickets and projects on one page, with a demo.
