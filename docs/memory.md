# Memory

Bob forgets everything between sessions. What it needs to remember is in the vault: a folder of plain Markdown files, in
a git repo of its own. This page says which scripts look after that folder, how to try them, and how to borrow them.

[`example-vault/`](../example-vault/CLAUDE.md) is a small vault of a fictional person, Alex Moreau. Its
[playbook](../example-vault/guides/vault-playbook.md) says what goes where. If you read this in a copy in another project:
links to other pages and to the example work in the full repo only.

## The files

| File | What it does |
|---|---|
| `bin/vault-commit` | The command Bob runs after writing notes: commits the files you name and pushes them |
| `scripts/vault_sync.py` | The code behind it: lock, commit, rebase, push, retry. Also writes journal entries |
| `scripts/sensitive_patterns.py` | Finds social security and card numbers, so that a commit can refuse them |
| `scripts/journal.py` | Writes and shows journal entries, one file per session |
| `plugins/personal-life-management/scripts/vault_freshness.py` | Lists the notes that have a "true as of" date, and which are stale |
| `plugins/personal-life-management/scripts/open_items.py` | Lists ideas for tickets that past sessions left, and strikes them once asked |
| `plugins/personal-life-management/scripts/session_start_bundle.py` | Prints what Bob reads when a session starts |
| `plugins/personal-life-management/skills/private-docs/` | The instructions Bob follows to read and write notes |

The scripts need git and Python 3.10 or newer (`python3 --version`), and nothing outside Python's standard library. Their
tests ran on macOS with Python 3.12. Most of them need `fcntl`, which Windows doesn't have.

## Try it

From the root of this repo. The vault gets its own repo, and a second folder plays the part of GitHub. Git needs your name and
email first (`git config --global user.name`, `user.email`):

```bash
cp -R example-vault vault
git init -q --bare -b main ../vault-remote.git
git -C vault init -q -b main
git -C vault add -A
git -C vault commit -q -m "first notes"
git -C vault remote add origin "$(cd ../vault-remote.git && pwd)"
git -C vault push -q -u origin main
```

Print what Bob reads at the start of a session. The example takes place in January 2027, so give the date:

```bash
python3 plugins/personal-life-management/scripts/session_start_bundle.py --date 2027-01-05
```

Change a note, then commit it:

```bash
echo "- Likes short answers. (Alex, 2027-01-05)" >> vault/life/alex-brief.md
bin/vault-commit -m "docs: a first change" life/alex-brief.md
```

It prints `{"status": "pushed", "sha": "…"}`.

`vault/` stays out of this repo, because `/vault/` is in its `.gitignore`. In a project of your own, add that line. For your
own notes, use a private remote.

## Why a commit needs a script

Several sessions can write to the same vault at once, and git's own messages are easy to misread. So `vault-commit`:

- commits only the files you name. Another session's half-written note stays out. A `*` is taken as a file name, never
  as a pattern.
- lets one commit run at a time in a folder. The next one waits up to a minute.
- puts your commit on top of what others have pushed, and tries again if someone pushed in between.
- refuses a file that holds a social security number or a card number, and shows only the last four digits. It
  reads Markdown and other common text files, and PDFs if `pdftotext` is installed; other types are skipped. Name files,
  not folders: a folder is committed without this check.
- prints one line of JSON, so Bob can tell what happened:

| `status` | Exit code | Meaning |
|---|---|---|
| `pushed` | 0 | Committed and pushed |
| `nothing` | 0 | Nothing had changed |
| `offline` | 0 | Committed here. The next commit pushes it |
| `rejected` | 1 | Committed here, but every try to push failed. Run it again |
| `conflict` | 1 | Committed here, but someone else changed the same lines |
| `stash-conflict` | 1 | Your files are committed here, but an uncommitted change in another file clashes with what was pulled |
| `error` | 1 | Git failed in a way the script doesn't know |
| `refused` | 2 | Nothing was committed. `detail` says why |

## When a commit conflicts

Bob stops and tells you. Nothing is lost in either case.

**`conflict`**: the commit is still in your folder, and `files` names the notes. `stuck` names the commits that wait.

1. `git -C vault pull --rebase --autostash`, and git marks the lines that clash.
2. Fix the notes, then `git -C vault add <file>` and `git -C vault -c core.editor=true rebase --continue`.
3. The next `vault-commit` pushes everything.

**`stash-conflict`**: the notes in `files` hold conflict marks, and your uncommitted change is also in git's stash.

1. Fix the marked lines.
2. `git -C vault reset -q -- <file>`, then `git -C vault stash drop`.
3. Run `vault-commit` again. Until this is done, it refuses every commit.

## Journal

Write the entry in a file, then give it to the script:

```bash
cat > entry.md <<'EOF'
### 09:30 - Trip app: saved trips stay saved
**Session:** `b2c3d4e5`
Fourth session on the trip app. Saved trips are still there after a restart from another folder.
EOF
python3 scripts/journal.py write --day 2027-01-05 --time 09:30 --session b2c3d4e5 --file entry.md
python3 scripts/journal.py show --days 3
```

`--session` is the ID of the session, at least 8 characters long. With a shorter or an empty one, `show` doesn't find the
entry. Bob passes `"$CLAUDE_CODE_SESSION_ID"`, which Claude Code sets. It is empty in any other shell.

Each session has its own file, `notes/journal/<day>/<time>-<session>.md`, so two sessions never write to the same one.
Writing again in the same session replaces its entry. `note` adds a file that belongs to no session. Both print the path
to give to `vault-commit`.

The scripts also read an older layout, with one file per day. If you use it, add this line to the vault's
`.gitattributes`, so that git keeps the entries from both sides: `notes/journal/*.md merge=union`.

## Which notes are stale

A note that says what is true now has two lines at the top, `as_of` and `refresh`. This writes the table in
`vault/planning/current-state.md`, stale notes first:

```bash
python3 plugins/personal-life-management/scripts/vault_freshness.py --vault vault --date 2027-01-05
```

Name the vault, as here: inside Claude Code, this script otherwise takes the vault of the project that is open
(`$CLAUDE_PROJECT_DIR`), which may be another one. The other scripts on this page use the `vault` folder of their own
repo.

With `--check` it writes nothing, and exits with 1 if the table is out of date or a note is stale. In the example, one
note is stale on purpose.

## Borrow it

- **Only safe commits:** take `bin/vault-commit`, `scripts/vault_sync.py` and `scripts/sensitive_patterns.py`. Keep
  them in `bin/` and `scripts/`, next to a folder called `vault` that has a remote.
- **The journal too:** add `scripts/journal.py`.
- **Only the stale notes:** `vault_freshness.py` needs no other script. Give it `--vault`. Keep it in a folder such
  as `~/bin/`: directly in your home folder it stops with an error. The vault needs a
  `current-state.md` in its `planning` folder, with the two `GENERATED: freshness` comment lines.
- **The start of a session:** `session_start_bundle.py` needs `open_items.py`, `vault_sync.py` and
  `sensitive_patterns.py`, in the same folders as here.

Change these for yourself:

- The brief is called `alex-brief.md` in `session_start_bundle.py`, in the `private-docs` skill, in `CLAUDE.md` and in the
  vault's notes.
- Some messages and the skill say "Alex".
- Tickets are called `PS-12`. `open_items.py` looks for `PS-`.
- `sensitive_patterns.py` knows US social security numbers and payment cards. Add the identifiers of your country.

## Run the tests

They need `pytest`, and make their own small vaults in a temporary folder:

```bash
python3 -m pytest tests/test_vault_sync.py tests/test_vault_commit.py tests/test_journal_cli.py \
  tests/test_sensitive_patterns.py plugins/personal-life-management/scripts/test_vault_freshness.py \
  plugins/personal-life-management/scripts/test_open_items.py \
  plugins/personal-life-management/scripts/test_session_start_bundle.py
```

## Not published

- An agent that works on tickets unattended. `vault_sync.py` has the parts it uses: `--agent`, and `park`, which
  moves a commit that conflicts twice to a branch of its own.

The hook that pulls the vault and updates the table of stale notes at the start of a session is in
[handoffs.md](handoffs.md), with the skill that writes handoffs. The Linear part is in [linear.md](linear.md).
`open_items.py prompts` looks up tickets if `LINEAR_API_KEY` is set, and works without it.
