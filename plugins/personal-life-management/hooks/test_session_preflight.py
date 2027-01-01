import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

HOOK = Path(__file__).with_name("session-preflight.py")
spec = importlib.util.spec_from_file_location("session_preflight", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

TODAY = date(2026, 9, 26)


def write(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def live(as_of, refresh="monthly"):
    return f"---\nas_of: {as_of}\nrefresh: {refresh}\n---\nbody\n"


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def make_project(tmp_path: Path) -> Path:
    project = tmp_path / "proj"
    vault = project / "vault"
    write(vault / "planning" / "current-focus.md", live("2026-07-26"))
    write(vault / "projects" / "trip-app" / "overview.md", live("2026-09-20"))
    write(vault / "session-handoffs" / "20260924-1000-old.md", "old")
    write(vault / "session-handoffs" / "20260925-1000-new.md", "new")
    os.utime(vault / "session-handoffs" / "20260924-1000-old.md", (1, 1))
    write(vault / "notes" / "journal" / "2026-09-26.md", "journal")
    return project


def test_reports_stale_files_only(tmp_path):
    text = hook.build(make_project(tmp_path), TODAY)
    assert "planning/current-focus" in text
    assert "projects/trip-app/overview" not in text


def test_caps_long_stale_list(tmp_path):
    project = make_project(tmp_path)
    for i in range(12):
        write(project / "vault" / "x" / f"f{i}.md", live("2026-01-01"))
    line = next(l for l in hook.build(project, TODAY).splitlines() if l.startswith("Stale"))
    assert "(13)" in line and "+5 more" in line


def test_points_at_handoffs_and_journal(tmp_path):
    text = hook.build(make_project(tmp_path), TODAY)
    assert "vault/session-handoffs/20260925-1000-new.md" in text
    assert text.index("new.md") < text.index("old.md")
    assert "vault/notes/journal/2026-09-26.md" in text


def test_preflight_pointer_sees_entry_dir(tmp_path):
    project = make_project(tmp_path)
    write(project / "vault" / "notes" / "journal" / "2026-09-27" / "0900-abcd1234.md", "entry")
    text = hook.build(project, date(2026, 9, 27))
    assert "Journal: vault/notes/journal/2026-09-27/" in text


def test_missing_journal_is_stated_plainly(tmp_path):
    text = hook.build(make_project(tmp_path), date(2026, 9, 27))
    assert "no journal yet" in text


def test_vault_git_counts(tmp_path):
    project = make_project(tmp_path)
    vault = project / "vault"
    git(vault, "init", "-q")
    git(vault, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    git(vault, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    write(vault / "planning" / "current-focus.md", live("2026-09-26"))
    write(vault / "new.md", "x")
    assert "Vault: 2 uncommitted" in hook.build(project, TODAY)


def test_clean_vault_says_nothing_about_git(tmp_path):
    project = make_project(tmp_path)
    vault = project / "vault"
    git(vault, "init", "-q")
    git(vault, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    git(vault, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    assert "Vault:" not in hook.build(project, TODAY)


def test_output_is_short(tmp_path):
    project = make_project(tmp_path)
    for i in range(40):
        write(project / "vault" / "x" / f"f{i}.md", live("2026-01-01"))
    assert len(hook.build(project, TODAY)) < 1200


def test_main_emits_session_start_json(tmp_path):
    project = make_project(tmp_path)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    r = subprocess.run(
        [sys.executable, str(HOOK)], input='{"source": "startup"}', capture_output=True, text=True, env=env
    )
    assert r.returncode == 0
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "SessionStart"
    assert "Preflight" in out["additionalContext"]


def test_main_never_fails(tmp_path):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path / "nowhere")}
    r = subprocess.run([sys.executable, str(HOOK)], input="not json", capture_output=True, text=True, env=env)
    assert r.returncode == 0


# --- runner lines ---------------------------------------------------------

from datetime import datetime, timedelta  # noqa: E402

NOW = datetime.fromisoformat("2027-01-04T15:00:00-07:00")


def runner_entry(tmp_path, where, name, **fields):
    write(tmp_path / ".local" / "runner" / where / f"{name}.json", json.dumps(fields))


def test_no_runner_state_adds_nothing(tmp_path):
    assert hook.runner_lines(tmp_path, NOW) == []


def test_missing_mode_file_adds_nothing(tmp_path):
    runner_entry(tmp_path, "done", "handoff-a", outcome="ok", tier="line", finished_at=NOW.isoformat())
    assert hook.runner_lines(tmp_path, NOW) == []


def test_off_mode_line(tmp_path):
    write(tmp_path / ".local" / "runner" / "handoff-mode", "off\n")
    assert hook.runner_lines(tmp_path, NOW) == ["Auto-handoff off — run /handoff before closing."]


def test_dry_run_mode_says_nothing(tmp_path):
    write(tmp_path / ".local" / "runner" / "handoff-mode", "dry-run\n")
    assert hook.runner_lines(tmp_path, NOW) == []


def test_attention_line_names_retry(tmp_path):
    t = (NOW - timedelta(hours=2)).isoformat()
    runner_entry(tmp_path, "failed", "handoff-a", outcome="failed", detail="timed out", finished_at=t)
    runner_entry(tmp_path, "done", "handoff-b", outcome="partial", detail="commit failed", finished_at=t)
    runner_entry(tmp_path, "done", "handoff-c", outcome="ok", finished_at=t)
    runner_entry(tmp_path, "failed", "handoff-old", outcome="failed", detail="x",
                 finished_at=(NOW - timedelta(days=8)).isoformat())
    (line,) = hook.runner_lines(tmp_path, NOW)
    assert line.startswith("Runner: 2 run(s) need attention — ")
    assert "handoff-a (failed: timed out)" in line and "handoff-b (partial: commit failed)" in line
    assert "handoff-old" not in line and "python3 scripts/bob_runner.py retry <name>" in line
    assert line.endswith('A partial run may only need a commit: docs/handoffs.md, "Commit by hand".')


def test_attention_line_without_a_partial_run_does_not_suggest_a_commit(tmp_path):
    runner_entry(tmp_path, "failed", "handoff-a", outcome="failed", detail="timed out",
                 finished_at=(NOW - timedelta(hours=2)).isoformat())
    (line,) = hook.runner_lines(tmp_path, NOW)
    assert line.endswith("retry <name>.")


def test_recent_prompt_one_liner(tmp_path):
    runner_entry(tmp_path, "done", "handoff-a", outcome="ok", tier="full",
                 finished_at=(NOW - timedelta(hours=3)).isoformat(),
                 record={"files": ["tasks/PS-12.md", "tasks/PS-12.prompt.md"]})
    assert hook.runner_lines(tmp_path, NOW) == [
        "Auto-handoff prompts: Let's work on PS-12 — follow vault/tasks/PS-12.prompt.md"]


def test_untracked_prompt_one_liner(tmp_path):
    runner_entry(tmp_path, "done", "handoff-a", outcome="ok", tier="full", finished_at=NOW.isoformat(),
                 record={"files": ["session-handoffs/prompts/20270104-1500-inbox.md"]})
    assert hook.runner_lines(tmp_path, NOW) == [
        "Auto-handoff prompts: follow vault/session-handoffs/prompts/20270104-1500-inbox.md"]


def test_used_prompt_not_shown(tmp_path):
    write(tmp_path / "vault" / "tasks" / "PS-3.prompt.md", "---\nticket: PS-3\nstatus: used\n---\n\nbody\n")
    write(tmp_path / "vault" / "tasks" / "PS-4.prompt.md", "---\nticket: PS-4\nstatus: open\n---\n\nbody\n")
    runner_entry(tmp_path, "done", "handoff-a", outcome="ok", tier="full", finished_at=NOW.isoformat(),
                 record={"files": ["tasks/PS-3.prompt.md", "tasks/PS-4.prompt.md"]})
    assert hook.runner_lines(tmp_path, NOW) == [
        "Auto-handoff prompts: Let's work on PS-4 — follow vault/tasks/PS-4.prompt.md"]


def test_done_or_closed_prompt_not_shown(tmp_path):
    for n, status in ((1, "done"), (2, "closed"), (3, "complete"), (4, "superseded")):
        write(tmp_path / "vault" / "tasks" / f"PS-{n}.prompt.md", f"---\nstatus: {status}\n---\n\nbody\n")
    runner_entry(tmp_path, "done", "handoff-a", outcome="ok", tier="full", finished_at=NOW.isoformat(),
                 record={"files": [f"tasks/PS-{n}.prompt.md" for n in range(1, 5)]})
    assert hook.runner_lines(tmp_path, NOW) == []


def test_old_prompt_not_shown(tmp_path):
    runner_entry(tmp_path, "done", "handoff-a", outcome="ok", tier="full",
                 finished_at=(NOW - timedelta(hours=30)).isoformat(),
                 record={"files": ["tasks/PS-12.prompt.md"]})
    assert hook.runner_lines(tmp_path, NOW) == []


def test_build_includes_runner_lines(tmp_path):
    project = make_project(tmp_path)
    write(project / ".local" / "runner" / "handoff-mode", "off\n")
    assert "Auto-handoff off — run /handoff before closing." in hook.build(project, TODAY)


def test_parked_handoff_says_how_to_resume(tmp_path):
    t = (NOW - timedelta(hours=10)).isoformat()
    runner_entry(tmp_path, "done", "handoff-abc-123", key="abc-123", outcome="parked",
                 detail="the Mac shut down before it ran", finished_at=t)
    (line,) = hook.runner_lines(tmp_path, NOW)
    assert line.startswith("Shutdown cut off 1 session(s) before its handoff ran")
    assert "claude --resume abc-123" in line and "bob_runner.py retry handoff-abc-123" in line
    assert "need attention" not in line


# --- freshness table refresh ------------------------------------------------

INDEX_TEXT = """---
title: Current State Index
as_of: 2026-05-23
refresh: monthly
---

# Current State

<!-- BEGIN GENERATED: freshness -->
old table
<!-- END GENERATED: freshness -->

Footer.
"""

REFRESHED = "Freshness table refreshed: planning/current-state.md — commit it."


def test_stale_table_is_rewritten_and_flagged(tmp_path):
    project = make_project(tmp_path)
    index = project / "vault" / "planning" / "current-state.md"
    write(index, INDEX_TEXT)
    text = hook.build(project, TODAY)
    assert REFRESHED in text
    new = index.read_text()
    assert "old table" not in new and "[[planning/current-focus]]" in new
    assert "as_of: 2026-09-26" in new and "Footer." in new


def test_current_table_is_left_alone(tmp_path):
    project = make_project(tmp_path)
    index = project / "vault" / "planning" / "current-state.md"
    write(index, INDEX_TEXT)
    hook.build(project, TODAY)
    before, mtime = index.read_text(), index.stat().st_mtime_ns
    os.utime(index, ns=(1, 1))
    text = hook.build(project, TODAY)
    assert REFRESHED not in text
    assert index.read_text() == before and index.stat().st_mtime_ns == 1


def test_missing_markers_write_nothing(tmp_path):
    project = make_project(tmp_path)
    index = project / "vault" / "planning" / "current-state.md"
    write(index, "---\nas_of: 2026-05-23\n---\nno markers\n")
    text = hook.build(project, TODAY)
    assert REFRESHED not in text and "Preflight" in text
    assert index.read_text() == "---\nas_of: 2026-05-23\n---\nno markers\n"


def test_missing_index_is_silent(tmp_path):
    project = make_project(tmp_path)
    text = hook.build(project, TODAY)
    assert REFRESHED not in text
    assert not (project / "vault" / "planning" / "current-state.md").exists()


def test_write_error_never_blocks(tmp_path, monkeypatch):
    project = make_project(tmp_path)
    write(project / "vault" / "planning" / "current-state.md", INDEX_TEXT)

    def boom(*a, **k):
        raise OSError("read-only")

    monkeypatch.setattr(Path, "write_text", boom)
    text = hook.build(project, TODAY)
    assert REFRESHED not in text and "Latest handoffs" in text


def cut_off(project, where, key, at):
    write(project / ".local" / "runner" / where / f"handoff-{key}.json",
          json.dumps({"job": "handoff", "key": key, "payload": {}, "attempts": 0, "enqueued_at": at.isoformat()}))


def test_handoffs_a_shutdown_cut_off_are_named_at_the_next_start(tmp_path, monkeypatch):
    sys.path.insert(0, str(HOOK.parents[3] / "scripts"))
    import bob_runner
    now = datetime.now().astimezone()
    monkeypatch.setattr(bob_runner, "STATE", tmp_path)  # the hook sets it: put it back afterwards
    monkeypatch.setattr(bob_runner, "boot_time", lambda: now.timestamp() - 60)
    monkeypatch.setattr(bob_runner, "spawn", lambda name: pytest.fail("started a run"))
    project = make_project(tmp_path)
    for where, key in (("queue", "s-queued"), ("running", "s-running"), ("running", "s-alive")):
        cut_off(project, where, key, now - timedelta(minutes=5))
    cut_off(project, "queue", "s-new", now)
    bob_runner.STATE = project / ".local" / "runner"
    with bob_runner.hold("s-alive"):
        (line,) = [l for l in hook.runner_lines(project) if l.startswith("Shutdown")]
    assert "2 session(s)" in line and "--resume s-queued" in line and "--resume s-running" in line
    left = {p.stem for d in ("queue", "running") for p in (project / ".local" / "runner" / d).glob("*.json")}
    assert left == {"handoff-s-alive", "handoff-s-new"}


def test_a_linked_worktree_gets_the_notes_of_its_main_checkout(tmp_path):
    project = make_project(tmp_path)
    write(project / ".gitignore", "/vault/\n/.local/\n")
    git(project, "init", "-q")
    git(project, "add", ".gitignore")
    git(project, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "x")
    git(project, "worktree", "add", "-q", str(tmp_path / "tree"))
    text = run_main(tmp_path / "tree")[1]
    assert "Latest handoffs: vault/session-handoffs/20260925-1000-new.md" in text
    assert f"vault/, bin/ and scripts/ here are the ones in {project.resolve()}." in text
    assert "no vault/ of its own" not in run_main(project)[1]
    shutil.rmtree(project / "vault")
    assert "no vault/ folder in" in run_main(tmp_path / "tree")[1]


def test_latest_handoffs_go_by_filename_not_edits(tmp_path):
    vault = tmp_path / "vault"
    for name in ("20261120-1000-old", "20261123-1000-mid", "20261124-1000-new"):
        write(vault / "session-handoffs" / f"{name}.md", "x\n")
    (vault / "session-handoffs" / "20261120-1000-old.md").touch()  # an item struck today
    line = hook.pointers_line(tmp_path, vault, NOW.date())
    assert "20261124-1000-new.md, vault/session-handoffs/20261123-1000-mid.md" in line and "old" not in line


def test_candidate_tickets_are_surfaced_with_how_to_settle_them(tmp_path):
    # The unattended handoff can't create tickets; the next session start asks once
    project = make_project(tmp_path)
    write(project / "vault" / "session-handoffs" / "20260925-1000-new.md",
          "## Work Completed\n- did it\n## Next Steps\n- [ ] old-style item\n"
          "## Candidate tickets\n- [ ] Print a saved trip on one page (trip-app)\n- [x] ~~done one~~ created PS-1\n")
    line = next(l for l in hook.build(project, TODAY).splitlines() if l.startswith("Candidate tickets"))
    assert "(1)" in line and "Print a saved trip" in line and "[20260925-1000-new:6]" in line
    assert "old-style item" not in line and "done one" not in line
    assert "ask Alex once" in line and "open_items.py close" in line
    assert "answered or not" in line and "no answer" in line  # asks once: an ignored ask is struck too


def test_candidates_become_tickets_with_linear_and_a_list_without(tmp_path, monkeypatch):
    vault = make_project(tmp_path) / "vault"
    write(vault / "session-handoffs" / "20260925-1000-new.md", "## Candidate tickets\n- [ ] Print a saved trip\n")
    monkeypatch.setenv("LINEAR_API_KEY", "x")
    line = hook.candidates_line(vault, TODAY)
    assert "ask Alex once which to create, then strike" in line and "Tasks without a ticket" not in line
    assert line.endswith("and commit the changed notes with bin/vault-commit.")
    monkeypatch.delenv("LINEAR_API_KEY")
    line = hook.candidates_line(vault, TODAY)
    assert "ask Alex once" in line and "no Linear tools" in line  # the connector works without the key
    assert '"Tasks without a ticket" in vault/planning/current-focus.md' in line
    assert "listed in current-focus" in line and "then strike" in line
    assert line.endswith("and commit the changed notes with bin/vault-commit.")


def test_no_candidates_no_line(tmp_path):
    assert "Candidate tickets" not in hook.build(make_project(tmp_path), TODAY)


def test_candidate_line_is_capped(tmp_path):
    project = make_project(tmp_path)
    write(project / "vault" / "session-handoffs" / "20260925-1000-new.md", "## Candidate tickets\n" + "".join(
        f"- [ ] {word} " + word * 40 + "\n" for word in ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot",
                                                  "golf", "hotel", "india")))
    line = next(l for l in hook.build(project, TODAY).splitlines() if l.startswith("Candidate tickets"))
    assert "(9)" in line and "+4 more" in line and len(line) < 1150


# --- missed auto-handoffs ---------------------------------------------------

def missed_setup(tmp_path, mode):
    write(tmp_path / ".local" / "runner" / "handoff-mode", f"{mode}\n")
    log = tmp_path / ".local" / "time-log" / "2027-01-04.jsonl"
    write(log, json.dumps({"end": "2027-01-04T20:00:00Z", "session_id": "aaaaaaaa"}) + "\n")


def test_missed_handoff_line_in_live_mode(tmp_path):
    missed_setup(tmp_path, "live")
    assert hook.runner_lines(tmp_path, NOW) == [
        "auto-handoff missed: aaaaaaaa (2027-01-04) — no runner entry or journal Session line. "
        "Tell Alex once; it isn't queued again."]


def test_missed_handoff_not_checked_unless_live(tmp_path):
    missed_setup(tmp_path, "dry-run")
    assert hook.runner_lines(tmp_path, NOW) == []


# --- what isn't set up ---------------------------------------------------------------

def run_main(project, **env):
    """The hook as Claude Code runs it, without the variables of the session that runs the tests."""
    base = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "BOB_", "LINEAR_"))}
    r = subprocess.run([sys.executable, str(HOOK)], input='{"source": "startup"}', capture_output=True, text=True,
                       env={**base, "CLAUDE_PROJECT_DIR": str(project), **env})
    return r.returncode, json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]


def test_runs_without_linear_or_runner(tmp_path):
    code, text = run_main(make_project(tmp_path))
    assert code == 0
    line = next(l for l in text.splitlines() if l.startswith("Not set up: "))
    assert "LINEAR_API_KEY" in line and "scripts/bob_runner.py" in line and "run /handoff before closing" in line
    assert "vault/session-handoffs/20260925-1000-new.md" in text  # and the rest still runs


def with_runner(project):
    write(project / "scripts" / "bob_runner.py", "")
    write(project / "scripts" / "runner_jobs" / "handoff.py", "")
    return project


def test_runner_never_switched_on_is_named(tmp_path, monkeypatch):
    project = with_runner(tmp_path)
    monkeypatch.setattr(hook, "on_mac", lambda: True)
    assert "never switched on" in hook.handoff_gap(project)
    write(project / ".local" / "runner" / "handoff-mode", "live\n")
    assert hook.handoff_gap(project) is None


def test_runner_off_the_mac_is_named(tmp_path, monkeypatch):
    project = with_runner(tmp_path)
    write(project / ".local" / "runner" / "handoff-mode", "live\n")
    monkeypatch.setattr(hook, "on_mac", lambda: False)
    assert "Mac only" in hook.handoff_gap(project)


OLD_PYTHON = """
import runpy, sys
sys.version_info = (3, 9, 6, "final", 0)
sys.argv = [sys.argv[1]]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def test_an_older_python_gets_one_line_and_no_traceback(tmp_path):
    r = subprocess.run([sys.executable, "-c", OLD_PYTHON, str(HOOK)], input="{}", capture_output=True, text=True,
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(make_project(tmp_path))})
    assert r.returncode == 0 and r.stderr == ""
    (line,) = r.stdout.splitlines()
    text = json.loads(line)["hookSpecificOutput"]["additionalContext"]
    assert "3.10 or newer" in text and "3.9.6" in text and "Latest handoffs" not in text


def test_no_vault_is_named(tmp_path):
    code, text = run_main(tmp_path)
    assert code == 0 and "no vault/ folder" in text


@pytest.fixture
def clone(tmp_path):
    """clone(name): a checkout of one shared remote."""
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)

    def make(name):
        d = tmp_path / name
        subprocess.run(["git", "clone", "-q", str(bare), str(d)], check=True, capture_output=True)
        git(d, "config", "user.name", "Test Writer")
        git(d, "config", "user.email", "writer@example.com")
        return d

    seed = make("seed")
    push_note(seed, "first.md")
    return make


def push_note(repo, name):
    write(repo / name, "x")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", name)
    git(repo, "push", "-q", "origin", "HEAD:main")


def head(repo):
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout


def test_plain_vault_folder_never_pulls_the_repo_around_it(tmp_path, clone):
    project = clone("proj")
    before = head(project)
    push_note(clone("other"), "new.md")
    write(project / "vault" / "a.md", "x")
    assert hook.pull_vault(project) == []
    assert "not a git repo of its own" in hook.build(project, TODAY)
    assert head(project) == before


def test_vault_without_a_remote_is_named(tmp_path):
    project = make_project(tmp_path)
    git(project / "vault", "init", "-q")
    assert hook.pull_vault(project) == []
    assert "no remote branch" in hook.build(project, TODAY)


def test_vault_is_pulled(tmp_path, clone):
    project = tmp_path / "proj"
    project.mkdir()
    clone("proj/vault")
    push_note(clone("other"), "new.md")
    assert hook.pull_vault(project, timeout=120) == [] and (project / "vault" / "new.md").exists()


def test_vault_folder_in_other_case_is_its_own_repo(tmp_path):
    (tmp_path / "notes").mkdir()
    git(tmp_path / "notes", "init", "-q")
    if not (tmp_path / "NOTES").exists():
        pytest.skip("this disk tells upper and lower case apart")
    assert hook.own_repo(tmp_path / "NOTES")


# A git whose `pull` starts the rebase, then hangs in it. Everything else is the real git
SLOW_GIT = """#!/bin/bash
case " $* " in
  *" pull "*) "{git}" -C "{vault}" fetch -q
              exec "{git}" -C "{vault}" rebase --autostash --exec 'echo $$ > "{pid}"; sleep 60' origin/main;;
esac
exec "{git}" "$@"
"""


@pytest.fixture
def slow_vault(tmp_path, clone, monkeypatch):
    project = tmp_path / "proj"
    project.mkdir()
    vault = clone("proj/vault")
    push_note(clone("other"), "new.md")
    write(vault / "mine.md", "x")
    git(vault, "add", "-A")
    git(vault, "commit", "-qm", "mine")
    write(vault / "first.md", "edited, not committed")
    fake = tmp_path / "slowbin" / "git"
    write(fake, SLOW_GIT.format(git=shutil.which("git"), vault=vault, pid=tmp_path / "pid"))
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    return project


def rebase_open(vault):
    return (vault / ".git" / "rebase-merge").exists()


def test_a_pull_that_hangs_is_stopped_and_its_rebase_undone(slow_vault, tmp_path, monkeypatch):
    vault = slow_vault / "vault"
    before = head(vault)

    class TimeIsUpInTheRebase(subprocess.Popen):  # instead of a real limit, which a busy computer can miss
        def communicate(self, input=None, timeout=None):
            if "--pull-only" in self.args and not (tmp_path / "pid").exists():
                end = time.monotonic() + 100
                while not (tmp_path / "pid").exists() and time.monotonic() < end:
                    time.sleep(0.05)
                raise subprocess.TimeoutExpired(self.args, timeout)
            return super().communicate(input, timeout)

    monkeypatch.setattr(subprocess, "Popen", TimeIsUpInTheRebase)
    assert hook.pull_vault(slow_vault, timeout=5) == ["Vault pull gave up after 5 s: the vault may be behind origin."]
    pid = int((tmp_path / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert not rebase_open(vault) and head(vault) == before
    assert (vault / "first.md").read_text() == "edited, not committed"


def test_a_rebase_someone_else_left_open_is_never_undone(slow_vault, tmp_path):
    vault = slow_vault / "vault"
    subprocess.run(["git", "-C", str(vault), "rebase", "--autostash", "--exec", "false", "origin/main"], capture_output=True)
    git(vault, "fetch", "-q")
    subprocess.run(["git", "-C", str(vault), "rebase", "--autostash", "--exec", "false", "origin/main"], capture_output=True)
    assert rebase_open(vault)
    assert hook.pull_vault(slow_vault, timeout=120) == [] and rebase_open(vault)
    assert "a rebase is open in vault/" in hook.missing_line(slow_vault)
    assert hook.undo_pull(vault, "a-token-of-another-pull") == ["A rebase is still open in vault/. Finish or abort it."]
    assert rebase_open(vault)


def test_pull_problems_still_come_through(tmp_path, clone):
    project = tmp_path / "proj"
    project.mkdir()
    vault = clone("proj/vault")
    git(vault, "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    assert hook.pull_vault(project, timeout=120) == ["Vault pull skipped (offline): the vault may be behind origin."]
