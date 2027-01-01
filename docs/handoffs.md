# Handoffs

A session ends, and everything it worked out is gone. A handoff is what the next session needs: what was done, what was
decided and why, what failed, and where to start. The [example](../example-vault/session-handoffs/20270104-1810-trip-app.md)
is from the third session of a small app. If you read this in a copy in another project: links to other pages and to the
example work in the full repo only.

There are two ways to get one. Type `/handoff` before you close the session, or ask Bob to wrap up. Or switch on automatic
handoffs, and Bob writes it after you close the terminal.

## How it works

1. **When a session starts**, a hook (a small script that Claude Code runs at a fixed moment) gives Bob a few lines: the
   newest handoffs, stale notes, ideas for tickets nobody has answered yet, and anything that went wrong since.
2. **When a session ends**, another hook looks at what the session did and puts it in a queue, if it deserves a handoff.
3. **A minute later**, a small program, the runner, resumes that session without a terminal and has Bob run `/handoff`.
   The wait is there so that shutting down the computer doesn't cut a handoff in half.
4. Bob checks its claims against git and Linear, writes the notes, and commits them. The last thing it prints is a block
   in a fixed format, the record. Without a new record, the run counts as failed, whatever Bob says about it.

How much a session gets:

| The session | It gets |
|---|---|
| Changed something that lasts: a file in the project, a commit, a ticket, an email | The full handoff. Files that only a shell command wrote aren't seen |
| Opened a note marked `sensitive: true` | The full handoff, because its instructions say how to write about private things |
| Questions and answers only | One sentence in the journal |
| One question that changed nothing, or nothing new since the last `/handoff` | Nothing |
| Not started as `claude` in a terminal: `claude -p`, or the desktop app | Nothing |

Two rules shaped the code. **One handoff per session:** the queue has one entry per session, a lock lets only
one runner work on it, and a second runner finds the entry finished. **A failed handoff is never silent:** every session
start names it until you retry it or a week has passed. The Mac also shows a notification, which is easy to miss.

If you resume the session in that first minute and type something, its handoff is skipped, and it gets one when you close it
again. If you only open it and type nothing, Bob can't tell, and the handoff runs while the session is open. Don't resume it
while the handoff is being written either: two processes would work on one session. Wait until `status` shows nothing under
`running`. And if a session you resumed in that first minute dies without closing, for example in a crash, it gets no handoff, and
nothing names it.

**In a linked git worktree**, a session uses the notes and the queue of the main checkout. It needs the hooks and scripts too, so
commit them, with `.claude/settings.json`. Keep the worktree until the handoff is written: the run resumes the session there.

## The files

| File | What it does |
|---|---|
| `plugins/personal-life-management/skills/handoff/` | The instructions Bob follows: `SKILL.md` and two pages of templates |
| `plugins/personal-life-management/hooks/session-preflight.py` | The hook at the start of a session |
| `plugins/personal-life-management/hooks/log-session-time.py` | The hook at the end of a session |
| `scripts/bob_runner.py` | The runner: queue, lock, retry, report |
| `scripts/runner_jobs/handoff.py` | What the runner does for a handoff, and which sessions get one |
| `scripts/handoff_record.py` | Reads the record at the end of a handoff |
| `scripts/session_summary.py` | Asks a small model for a short summary |
| `scripts/project_root.py` | Finds the folder with the vault, also from a linked git worktree |
| `plugins/personal-life-management/scripts/vault_freshness.py` | Finds stale notes, see [memory.md](memory.md) |
| `plugins/personal-life-management/scripts/open_items.py` | Lists and strikes ideas for tickets |
| `scripts/vault_sync.py`, `scripts/sensitive_patterns.py`, `bin/vault-commit` | Commit and push the notes |
| `scripts/journal.py` | Writes journal entries |
| `plugins/personal-life-management/hooks/hooks.json` | Registers all hooks of the plugin, if you install it as one |

You need Claude Code with a login, git, and Python 3.10 or newer. Check yours with `python3 --version`: the one that comes
with Apple's developer tools can be older. The scripts use nothing outside Python's standard library. They were tested on
macOS with Python 3.12 and Claude Code 2.1.358.

**Automatic handoffs need a Mac.** The runner asks macOS when the computer last started, and shows its notifications. On
another system, `/handoff` is the way, and the session start says so.

**Linear is optional.** Without it, an idea for a ticket that you approve goes in a list, "Tasks without a ticket", in
`vault/planning/current-focus.md`. Bob creates that note if it isn't there.

## Use it in this repo

1. Make the vault, as in [memory.md](memory.md#try-it).
2. Install the plugin for this folder, from its root. It contains all skills and hooks published here:

```bash
claude plugin marketplace add ./plugins --scope project
claude plugin install personal-life-management@personal-plugins --scope project
```

This writes `.claude/settings.json`, with the path of your folder in it. Claude Code runs the hooks from this folder, so
the scripts next to them are found. Installed straight from GitHub, they wouldn't be: work from a clone.

3. Go on at [Switch it on](#switch-it-on).

## Borrow it for your own project

These commands copy every file the feature needs, and nothing else. If your project already has one of them, or a folder
`vault`, they list it and copy nothing. Run them from the root of this repo, with your project's folder in `TARGET`:

```bash
TARGET=../my-project
FILES=(
  plugins/personal-life-management/hooks/session-preflight.py
  plugins/personal-life-management/hooks/log-session-time.py
  plugins/personal-life-management/scripts/vault_freshness.py
  plugins/personal-life-management/scripts/open_items.py
  scripts/bob_runner.py
  scripts/runner_jobs/handoff.py
  scripts/handoff_record.py
  scripts/session_summary.py
  scripts/project_root.py
  scripts/vault_sync.py
  scripts/sensitive_patterns.py
  scripts/journal.py
  bin/vault-commit
  docs/handoffs.md
  docs/memory.md
)
FOUND=()
for f in "${FILES[@]}" .claude/skills/handoff vault; do
  if [ -e "$TARGET/$f" ] || [ -L "$TARGET/$f" ]; then FOUND+=("$f"); fi
done
if [ ${#FOUND[@]} -gt 0 ]; then
  echo "Nothing was copied. $TARGET already has:"
  printf '  %s\n' "${FOUND[@]}"
else
  FAILED=()
  for f in "${FILES[@]}"; do
    mkdir -p "$TARGET/$(dirname "$f")" && cp -p "$f" "$TARGET/$f" || FAILED+=("$f")
  done
  mkdir -p "$TARGET/.claude/skills" &&
    cp -R plugins/personal-life-management/skills/handoff "$TARGET/.claude/skills/" || FAILED+=(.claude/skills/handoff)
  if [ ${#FAILED[@]} -gt 0 ]; then
    echo "Not everything was copied. These are missing in $TARGET:"
    printf '  %s\n' "${FAILED[@]}"
  else
    echo "Copied to $TARGET"
  fi
fi
```

If files are missing, fix the cause, delete what was copied, and run it again. If it lists files you already have, rename
yours or try this in an empty project first.

If `vault` is your own notes folder, and a git repo with a remote, you can keep it: take the word `vault` out of the first
`for` line, skip the vault step below, and make sure it has the folder `vault/notes/journal`.

Keep the scripts at these paths: they find each other, and the folder `vault`, by path.

The Linear part isn't copied: neither [linear.md](linear.md) nor the `linear-ops` skill. The handoff skill works without
them. If Linear is connected, it still updates your tickets; if not, it skips that step (Step 7). To add them, see
[linear.md](linear.md#borrow-it) in this repo.

The rest happens in your project:

```bash
cd "$TARGET"
```

**The vault.** It is a git repo of its own, with a remote. Here a second folder plays the part of GitHub.
If one of the two folders is there already, this changes nothing:

```bash
if [ -e vault ] || [ -e ../my-vault-remote.git ]; then
  echo "vault or ../my-vault-remote.git is there already. Nothing was changed."
elif ! git -C / var GIT_COMMITTER_IDENT > /dev/null 2>&1; then
  echo "Nothing was changed. Git needs your name and email for commits. Set them, then run this again:"
  echo '  git config --global user.name "Your Name"'
  echo '  git config --global user.email "you@example.com"'
else
  mkdir -p vault/notes/journal vault/session-handoffs vault/tasks &&
  echo "# My notes" > vault/README.md &&
  git init -q --bare -b main ../my-vault-remote.git &&
  git -C vault init -q -b main &&
  git -C vault add -A &&
  git -C vault commit -q -m "first notes" &&
  git -C vault remote add origin "$(cd ../my-vault-remote.git && pwd)" &&
  git -C vault push -q -u origin main
fi
```

If your project is a git repo, keep the notes, the runner's files and Python's cache out of it:

```bash
printf '\n/vault/\n/.local/\n__pycache__/\n' >> .gitignore
```

**The hooks.** Put this in `.claude/settings.json` in your project. If you have that file, add the two entries to its
`hooks`:

```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "startup|clear|compact",
        "hooks": [{"type": "command", "command": "python3 \"$CLAUDE_PROJECT_DIR/plugins/personal-life-management/hooks/session-preflight.py\""}]
      }
    ],
    "SessionEnd": [
      {
        "hooks": [{"type": "command", "command": "python3 \"$CLAUDE_PROJECT_DIR/plugins/personal-life-management/hooks/log-session-time.py\""}]
      }
    ]
  }
}
```

Use these settings or the plugin, not both: each hook would run twice.

**Only `/handoff`, without the runner?** Leave out `scripts/bob_runner.py`, `scripts/runner_jobs/handoff.py` and
`scripts/handoff_record.py`. To write nothing at all at the end of a session, leave out the `SessionEnd` entry too.

## What a run does while nobody watches

- It writes new notes in `vault/`, and corrects old ones that the session proved wrong.
- It commits and pushes the vault. If your vault has a real remote, the notes leave your computer.
- If Linear is connected, it writes a comment on each ticket the session worked on, and changes the ticket's state. It
  creates no tickets.

**It can do whatever a session in auto mode can do.** That it pushes nothing but the vault is an instruction to the model,
not a technical limit. Auto mode can also refuse a step, even the commit: [Commit by hand](#when-something-goes-wrong) then.
Try `dry-run` first if you want to see which sessions would get one.

## Switch it on

Automatic handoffs are off until you do this, from the folder that holds `vault/`:

```bash
python3 scripts/bob_runner.py mode handoff live
```

| Mode | What happens when a session ends |
|---|---|
| `live` | The table above |
| `dry-run` | The same as `off`, and `.local/runner/dry-run.jsonl` says what `live` would have done |
| `off`, and before you choose a mode | No handoff. If the session had more than three messages and did some work, a small model writes a few sentences in the journal, and the hook commits and pushes them |

What a run costs: a full handoff resumes the whole session with Opus, which reads the conversation again. It uses the same
login and the same limits as your other sessions. Nobody is there to answer, so it runs with `--permission-mode auto`:
Claude Code judges each step itself, and a step it refuses makes the run `partial`.

## See it work

1. Check the session start by hand:

```bash
python3 plugins/personal-life-management/hooks/session-preflight.py --project . < /dev/null
```

It prints one line of JSON. Its text starts with `Preflight`, and `Not set up` names what is missing. A missing Linear key
is fine.

2. Start `claude` in the same folder, and say yes when it asks if you trust it. Ask for something small that leaves a file,
   such as "Write a file ideas.md with three ideas for a weekend trip". Then type `/exit`.
3. Look at the queue:

```bash
python3 scripts/bob_runner.py status
```

The session is under `queued` for a minute, then under `running` for a few. When both are empty, `week` counts one more
`ok`, and there is a new file in `vault/session-handoffs/`, one in `vault/notes/journal/`, or both.

4. Start `claude` again and ask "What did we do last time?". The hook has given Bob the names of the two newest
   handoffs. Bob opens them and answers from what they say, usually without naming the file.

If no session shows up at all, the hook didn't run, or the session was skipped. `skip_reasons` counts the second kind.

## When something goes wrong

`status` lists problems under `attention`. So does the next session start.

| Outcome | Meaning |
|---|---|
| `ok` | Written and committed |
| `partial` | Written, but a step was refused or the commit failed |
| `failed` | It didn't finish in two tries. The journal gets a short summary instead, if that still works |
| `parked` | The computer was shut down first. Continue with `claude --resume <session>`, or retry |
| `skipped` | This session gets nothing. `detail` says why |

- **Try again:** `python3 scripts/bob_runner.py retry <name>`, with the name from `attention`.
- **Commit by hand**, if a run is `partial` with `commit failed` or `1 tool use(s) denied`, and the next session start also
  says `Vault: 3 uncommitted.` The notes are written but not committed, and `retry` may not fix that: Bob remembers the
  refusal. See which notes they are, commit them by name, and then clear the warning:

  ```bash
  git -C vault status --short -uall
  bin/vault-commit -m "docs: handoff" session-handoffs/<file> notes/journal/<day>/<file>
  python3 scripts/bob_runner.py skip handoff <session> --reason "committed by hand"
  ```

  `<session>` is the name from `attention` without `handoff-`.
- **See what happened:** `.local/runner/done/` and `.local/runner/failed/` have a `.json` and a `.log` for each run.
  They are deleted after two weeks.
- **A session with no trace at all** is named at the next session start, if it ended today or yesterday and more
  than ten minutes ago. Nothing is queued again by itself.
- **Something you only try out:** start it with `BOB_TEST_SESSION=1 claude`, and it gets no handoff.
- **Stop:** `python3 scripts/bob_runner.py mode handoff off`. Sessions already in the queue still get theirs.

The list of sensitive notes is read once a day. A note you mark as `sensitive: true` today may count from tomorrow on when
the runner picks what a session gets. Bob checks again when it writes.

## Change these for yourself

- The skill and some messages say "Alex".
- Tickets are called `PS-12`, see [below](#another-ticket-prefix).
- `SENSITIVE_SKILLS` in `scripts/runner_jobs/handoff.py`: skills of yours that deal with private things.
- `CONNECTOR` in the same file: the connectors whose changes count as something that lasts.
- The models are `opus` in `command`, `FALLBACK_MODEL` in the same file, and `SUMMARY_MODEL` in `session_summary.py`.

### Another ticket prefix

If your tickets don't start with `PS-`, change it here. With another prefix, the scripts silently find no tickets. Each
`t[3:]` cuts off `PS-`: change the 3 if your prefix has another length.

| File | Where |
|---|---|
| `plugins/personal-life-management/hooks/session-preflight.py` | `PROMPT_TICKET` |
| `plugins/personal-life-management/hooks/log-session-time.py` | `TICKET`, and the two lines with `tickets` in `parse_transcript` |
| `plugins/personal-life-management/scripts/open_items.py` | `TICKET`, `PROMPT_TICKET`, and the functions `tickets`, `linear_states`, `open_prompts` and `gather_prompts` |
| The `handoff` skill | Every `PS` |

If you use this whole repo, the Linear part has more such places: see [linear.md](linear.md#another-team-key).

## Run the tests

From the root of this repo. They need `pytest`, start no real Claude session and use no network:

```bash
python3 -m pytest tests/test_bob_runner.py tests/test_bob_runner_integration.py tests/test_handoff_job.py \
  tests/test_handoff_record.py tests/test_handoffs_guide.py plugins/personal-life-management/hooks/test_session_preflight.py \
  plugins/personal-life-management/hooks/test_log_session_time.py
```

The integration test and one test of the notification are skipped where there is no Mac. Two tests are skipped without
PyYAML.
