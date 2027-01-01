"""Tests for close_gate.py: the Pending section decides whether a ticket may close."""
import os
import subprocess
import sys

import close_gate

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "close_gate.py")

TASK = """---
ticket: PS-1
---

# PS-1

## Pending
- [ ] first open
  detail line
- [ ] second open
- [x] ticked
~~- [ ] x~~ — dropped: y

## Next step
Do the thing.
"""


def test_pending_parses_open_and_done():
    open_items, done = close_gate.pending(TASK)
    assert open_items == ["first open", "second open"]
    assert len(done) == 2


def test_pending_ignores_other_sections():
    text = "## Done\n- [ ] not pending\n\n## Pending\n- [x] a\n\n## Blockers\n- [ ] nope\n"
    assert close_gate.pending(text) == ([], ["a"])


def test_no_pending_section():
    assert close_gate.pending("# PS-1\n\nnothing\n") == ([], [])


def _run(tmp_path, ticket="PS-1"):
    return subprocess.run([sys.executable, SCRIPT, ticket, "--vault", str(tmp_path)],
                          capture_output=True, text=True)


def test_cli_exit_codes(tmp_path):
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks" / "PS-1.md").write_text(TASK)
    (tmp_path / "tasks" / "PS-2.md").write_text("## Pending\n- [x] done\n")
    r = _run(tmp_path)
    assert r.returncode == 1
    assert "first open" in r.stdout and "Do the thing." in r.stdout and "2 done" in r.stdout
    assert _run(tmp_path, "PS-2").returncode == 0
    assert _run(tmp_path, "PS-9").returncode == 0  # no task file


# --- widened "open" (plain bullets) ---

def _open(body):
    return close_gate.pending("## Pending\n" + body)[0]


def test_plain_bullets_are_open():
    body = "\n- Review the diff and commit.\n* star bullet\n  - nested one\n  continuation of a line\n"
    assert _open(body) == ["Review the diff and commit.", "star bullet", "nested one"]


def test_plain_bullet_none_markers_and_struck_are_not_open():
    body = "- none\n- None.\n- —\n- n/a\n- N/A\n- ~~dropped~~ because\n- [ ] ~~old~~ — dropped: y\n- [x] done\n"
    assert _open(body) == []
    assert len(close_gate.pending("## Pending\n" + body)[1]) >= 3


def test_fenced_lines_are_ignored():
    body = "- real\n```\n- [ ] in fence\n- plain in fence\n```\n- after\n"
    assert _open(body) == ["real", "after"]


def test_ticked_items_with_continuation_lines():
    body = ("- [x] See the forecast load.\n  2027-01-04, in the app: shows \"[no forecast yet]\" on both.\n"
            "- [x] Delete the old pages once `{a.py,b.py}` are gone. Deleted in 90ac15e.\n")
    assert _open(body) == []


def test_plain_bullets_with_continuation_lines():
    body = ("\n- Alex: review the PR(s) and squash-merge.\n"
            "- The app reads `places.csv` from `main`,\n  first used on the Sunday.\n")
    assert len(_open(body)) == 2


# --- vault resolution (worktree) ---

def _git(cwd, *a):
    subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True)


def test_default_vault_from_worktree_finds_main_checkout(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q")
    _git(main, "-c", "user.email=a@b", "-c", "user.name=x", "commit", "--allow-empty", "-qm", "i")
    (main / "vault" / "tasks").mkdir(parents=True)
    (main / "vault" / "tasks" / "PS-1.md").write_text(TASK)
    wt = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", str(wt), "-b", "b")
    assert not (wt / "vault").exists()
    assert close_gate.default_vault(str(wt)) == str((main / "vault").resolve())
    r = subprocess.run([sys.executable, SCRIPT, "PS-1", "--vault", close_gate.default_vault(str(wt))],
                       capture_output=True, text=True)
    assert r.returncode == 1 and "first open" in r.stdout


def test_default_vault_falls_back_without_git(tmp_path):
    assert close_gate.default_vault(str(tmp_path)) == os.path.join(str(tmp_path), "vault")


def test_missing_vault_exits_2(tmp_path):
    r = subprocess.run([sys.executable, SCRIPT, "PS-1", "--vault", str(tmp_path / "nope")],
                       capture_output=True, text=True)
    assert r.returncode == 2
    assert "no vault at" in r.stdout and "pass --vault" in r.stdout


def test_missing_task_file_in_existing_vault_still_exits_0(tmp_path):
    assert _run(tmp_path, "PS-9").returncode == 0


def test_none_prefix_bullets_are_done_but_checkbox_none_stays_open():
    body = ("- none. Next pass due 2027-01-12\n- None in this ticket\n- N/A here\n- — nothing\n"
            "- nonexistent thing\n- [ ] none\n")
    assert _open(body) == ["nonexistent thing", "none"]
