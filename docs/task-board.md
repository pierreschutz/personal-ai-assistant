# The task board

One page on claude.ai that shows what needs attention: late tickets, projects that stopped moving, sessions that ended without
a handoff, and what to do next. It reads Linear, the vault and a list of Claude Code sessions, live, each time it's open.

**There's a demo,** linked [near the top of the README](../README.md). It's the same page with the data of Alex Moreau, who is
fictional. No account needed. It is always January 27, 2027 there, three weeks after
[Alex's story](../README.md#one-piece-of-work-from-start-to-finish).

## What's on it

| Tab | What it shows |
|---|---|
| Dashboard | What needs attention, open sessions, one next ticket for each project, goal dates, tickets closed this week, and how many were for building and how many for life |
| Projects | How many building projects run at once, each project's milestones, and a flag if nothing moved in 7 days, its target date passed or its last update is over 30 days old. Click one for its tickets, handoffs and pull requests |
| Sessions | Claude Code sessions of the last week: open, with a handoff, without one |
| Tickets | Tickets to do or in progress, by project, state, due date or label. The search covers every ticket, the backlog too |
| Goals | The goals of this quarter, this year and past years, from the vault |

The board only reads. To change a ticket, tell Bob, or use Linear.

## How it gets its data

| Data | Where it comes from | How |
|---|---|---|
| Projects, tickets, comments | Linear | The Linear connector: a link between claude.ai and your Linear account |
| Notes, goals, journal | The vault's repo on GitHub | The GitHub connector |
| Sessions | `sessions.json`, in a private GitHub repo of its own | The GitHub connector. A script on the Mac writes the file |

A page on claude.ai can't open other websites, but it can use the connectors of the person who looks at it. So the page holds no
password and no data: someone else who opens it sees their own connectors, or nothing.

**Sessions need a script,** because nothing on the web knows which terminals are open. Every minute, `sync.py` looks at the
files Claude Code keeps on the Mac and pushes a new list if something changed, and at least every 20 minutes while the Mac is awake.

- It never copies what was typed or answered. For each session it sends an id, times, a state, ticket numbers, the path of its
  journal entry, and the title Claude Code made up, only if there's no ticket.
- It also sends the computer's name, the names of task files and project notes, and why a handoff failed or was skipped.
- A session that used a private skill shows as "Private session". Its title and journal entry are left out, but its ticket
  number is still in the list, and the session still shows under that ticket.
- Notes marked `sensitive: true` are left out of the list, and the page refuses to open them.

## How the demo works

The board reaches the outside through one object, `claude.use("mcp")`, with two functions: call a tool, or watch one. On
claude.ai, the site provides it. In the demo, [`stand-in.mjs`](../artifacts/personal-board/demo/stand-in.mjs) does, and answers from
invented data. The board's code is the same, so the demo can't drift from it.

[`alex.mjs`](../artifacts/personal-board/demo/alex.mjs) makes the data. It works out every date and id from one moment, and
the stand-in starts the page's clock at that moment.

To build it and look at it on your computer:

```bash
node artifacts/personal-board/demo/build.mjs site
python3 -m http.server --directory site
```

Then open <http://localhost:8000>. It needs Node 22 or newer, and no packages.

## The files

| File | What it does |
|---|---|
| `artifacts/personal-board/board.html` | The page: loads the data and draws it |
| `artifacts/personal-board/logic.mjs` | The rules, such as what counts as stuck and which ticket is next |
| `artifacts/personal-board/project-boards.mjs` | Lets one project have a page of its own inside the board. There's no example here, and its tests aren't published: they use a private project |
| `artifacts/personal-board/publish.json` | The files to publish, and the connector tools the page may use |
| `artifacts/personal-board/session-sync/` | The script that lists the sessions, and the macOS job that runs it every minute |
| `artifacts/personal-board/demo/` | The demo: Alex's data, the stand-in, and the script that builds the page |
| `artifacts/_shared/` | What all my boards share: connector calls, reading vault files, formats, tabs, colors |
| `.github/workflows/task-board.yml` | Tests the board, then publishes the demo |

`connectors.mjs`, `vault.mjs`, `format.mjs`, `frame.mjs`, `html.mjs` and `theme.css` in the board's folder are links to
the files in `artifacts/_shared/`.

## Borrow it

You need a claude.ai account where a page can use connectors, with Linear and GitHub connected.

1. **Copy** `artifacts/` and `scripts/handoff_record.py`, which `sync.py` uses, into your project.
2. **Change the names** near the top of the script in `board.html`: `GH_OWNER`, `VAULT_REPO`, `STATE_REPO`, `CODE_REPOS`, `TEAM`,
   `LINEAR_ORG` and `TZ`. `logic.mjs` and `format.mjs` have a `TZ` too, and `sync.py` names the time zone once. `GITHUB_SERVER` and `LINEAR` are the names of your connectors on
   claude.ai. If yours differ, change them in `publish.json` too. In `project-boards.mjs`, change the workspace in the one Linear link.
3. **Check what it expects.** Tickets are named `PS-12`, so a team with another key needs that changed in `logic.mjs`, `board.html`
   and `sync.py`. Project types and sizes are project labels: Build, Obligation, Trip, Upkeep, Big and Small.
   A project's description needs a line that starts with `**Goal:**` or `**Deliverable:**`. The labels `build` and `life`, and the
   groups they sit in, are in [Linear](linear.md). The most points of building projects at once is `cap` in `logic.mjs`.
4. **Publish it.** Ask Claude Code to publish `board.html` as an artifact, with the `files` and `capabilities` in `publish.json`.
   The page asks for each connector the first time you open it.
   For the Goals tab, add the files described [below](#the-goals-files).
5. **For the Sessions tab,** create a private GitHub repo with the name in `STATE_REPO`. It looks for sessions in `.local/claude` in the
   project if that folder exists, else in `~/.claude`, where Claude Code keeps them. In `sync.py`, set `REPO` to the new repo, `GH` to
   your `gh` command (`which gh` prints it), and `SENSITIVE_SKILL_RE` to the skills whose sessions must stay private. Try
   `python3 artifacts/personal-board/session-sync/sync.py --print`, which only shows the list. Then `install.sh` starts the job. It
   needs a Mac, and it keeps running until you remove it:
   `launchctl bootout gui/$(id -u)/com.bob.personal-board-sync`, then delete its file in `~/Library/LaunchAgents`.

Without step 5, every tab shows a red line that says the session snapshot is unavailable. Linear's data still shows, but the
buttons that open a note are missing. A project can also look stuck, because sessions count as movement.

**Some buttons do nothing for you.** "Open", "Start session", "Start", "Live view" and "Review emails" open a terminal through a small
program on my Mac. It isn't published, because it lets a link start a session. Where there is a "Copy", it gives the command instead. Most start
with `sc`, my shortcut for `claude`. "Systems" at the top comes from a script that checks the Mac's background jobs, and that isn't published either.
Without it, the line doesn't show.

## The goals files

The board reads `planning/goals/2027.md` for the year and `planning/goals/2027-Q1.md` for the quarter. It finds tables by their
headings and columns, so keep these names. For the year, any table with `Area`, `Goal` and `Status` works. The status is one of
🟢 achieved, 🟡 on track, 🟠 partial, 🔴 missed, ❌ dropped, ↪ moved, ⬜ not reviewed. For the quarter:

```markdown
## Above the line

### Health

| Goal | Done by | Forcing function |
|---|---|---|
| Run 6 miles without stopping | 5 miles by Feb 6; 6 miles by Mar 12 | A run with the Saturday group |

## Below the line

| # | Area | Floor |
|---|---|---|
| 4 | Home | Fix what drips or smells. Nothing else |
```

A date after a word such as "by" shows on the dashboard when it's near. The page says that `plan-period` or `yearly-review` writes
these files. Those are skills of mine that are not published yet. Alex's files are at the end of
[`alex.mjs`](../artifacts/personal-board/demo/alex.mjs).

## Run the tests

```bash
node --test artifacts/_shared/*.test.mjs artifacts/personal-board/*.test.mjs
python3 -m pytest tests/test_board_session_sync.py
```
