import importlib.util
import os
import re
import sys
import time

# uv's standalone CPython builds for macOS lack time.tzset; macOS libc re-reads TZ on each
# localtime call anyway, so setting the env var is enough there.
tzset = getattr(time, "tzset", lambda: None)
from pathlib import Path
from unittest.mock import patch

HOOK = Path(__file__).with_name("log-session-time.py")
spec = importlib.util.spec_from_file_location("log_session_time", HOOK)
hook = importlib.util.module_from_spec(spec)
# The hook finds its project when it loads. Name this one, or a test run inside a session would use that session's
with patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(HOOK.parents[3])}):
    spec.loader.exec_module(hook)
DETACHED = hook.detached  # run_hook replaces it with an inline call


def mountain(monkeypatch):
    monkeypatch.setenv("TZ", "America/Denver")
    tzset()


def test_evening_session_dates_to_local_day(monkeypatch):
    mountain(monkeypatch)
    try:
        start = hook.local_start("2027-01-05T05:12:54.123Z")  # 22:12 on Jan 4 in Denver
        assert start.strftime("%Y-%m-%d %H:%M") == "2027-01-04 22:12"
    finally:
        monkeypatch.undo()
        tzset()


def test_unparseable_timestamp_falls_back_to_local_now(monkeypatch):
    mountain(monkeypatch)
    try:
        start = hook.local_start("not a timestamp")
        assert start.utcoffset() is not None
        assert start.strftime("%Y-%m-%d") == time.strftime("%Y-%m-%d")
    finally:
        monkeypatch.undo()
        tzset()


def _transcript(tmp_path, entries):
    import json
    p = tmp_path / "t.jsonl"
    p.write_text("\n".join(json.dumps(e) for e in entries))
    return p


def _user(ts, text, cwd="/x/bob/vault"):
    return {"type": "user", "timestamp": ts, "cwd": cwd, "message": {"role": "user", "content": text}}


def test_project_comes_from_the_folder_name(tmp_path):
    t = _transcript(tmp_path, [_user("2027-01-04T10:00:00Z", "Let's work on PS-12 and PS-3", cwd="/x/code/trip-app"),
                               _user("2027-01-04T10:05:00Z", "and now the tests", cwd="/x/code/trip-app")])
    r = hook.parse_transcript(t)
    assert r["project"] == "trip-app" and r["tickets"] == ["PS-3", "PS-12"]
    t2 = _transcript(tmp_path, [_user("2027-01-04T10:00:00Z", "hello there"),
                                _user("2027-01-04T10:05:00Z", "<local-command-stdout>PS-1</local-command-stdout>")])
    r2 = hook.parse_transcript(t2)
    assert r2["project"] == "general" and r2["tickets"] == []


# --- handoff mode ---------------------------------------------------------

import io  # noqa: E402
import json  # noqa: E402

import pytest  # noqa: E402

SID = "a1b2c3d4-full-session-id"
# What mode `off` writes, byte for byte
GOLDEN_LOG = ('{"start":"2027-01-04T21:00:00Z","end":"2027-01-04T21:06:00Z","duration_min":6.0,"project":"general",'
              '"summary":"let\'s work on PS-12 please","messages":4,"tools":["Bash"],"tickets":["PS-12"],'
              '"session_id":"a1b2c3d4"}\n')
GOLDEN_CALLS = [["write", "2027-01-04", "a1b2c3d4", "\n### 14:00 — Planned the trip page\n**Session:** `a1b2c3d4`\nPlanned the trip page. Wrote the plan.\n", "14:00"],
                ["commit", "docs: journal session entry 2027-01-04", ["notes/journal/2027-01-04/1400-a1b2c3d4.md"]]]


def _bash_reply(ts, text):
    return {"type": "assistant", "timestamp": ts, "message": {"role": "assistant", "content": [
        {"type": "text", "text": text}, {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}}


def _golden_transcript(tmp_path):
    return _transcript(tmp_path, [
        _user("2027-01-04T21:00:00Z", "let's work on PS-12 please", cwd="/x/bob"),
        _bash_reply("2027-01-04T21:01:00Z", "ok"),
        _user("2027-01-04T21:02:00Z", "next step please", cwd="/x/bob"),
        _bash_reply("2027-01-04T21:03:00Z", "done"),
        _user("2027-01-04T21:04:00Z", "and another one", cwd="/x/bob"),
        _user("2027-01-04T21:06:00Z", "last message here", cwd="/x/bob")])


class FakeVaultSync:
    def __init__(self):
        self.calls = []

    def write_journal_entry(self, vault, day, session_id, entry, hhmm):
        self.calls.append(["write", day, session_id, entry, hhmm])
        return Path(vault) / f"notes/journal/{day}/{hhmm.replace(':', '')}-{session_id[:8]}.md"

    existing = False

    def has_journal_entry(self, vault, day, session_id):
        return self.existing

    def commit(self, vault, msg, paths):
        self.calls.append(["commit", msg, paths])


@pytest.fixture
def run_hook(tmp_path, monkeypatch):
    mountain(monkeypatch)
    state = tmp_path / "runner"
    monkeypatch.setattr(hook.bob_runner, "STATE", state)
    monkeypatch.setattr(hook, "DATA_DIR", tmp_path / "log")
    monkeypatch.setattr(hook, "VAULT_DIR", tmp_path / "vault")
    (tmp_path / "vault").mkdir()
    monkeypatch.setattr(hook, "generate_summary", lambda text: "Planned the trip page. Wrote the plan.")
    monkeypatch.setattr(hook, "detached", lambda fn, *args: fn(*args))
    monkeypatch.setattr(hook.handoff, "pick_tier", lambda transcript: ("full", "durable-change"))
    spawned = []
    monkeypatch.setattr(hook.bob_runner, "spawn", lambda name: spawned.append(name))
    monkeypatch.setattr(hook.bob_runner, "on_mac", lambda: True)
    monkeypatch.delenv("BOB_RUNNER", raising=False)
    vs = FakeVaultSync()
    monkeypatch.setattr(hook, "vault_sync", vs)
    t = _golden_transcript(tmp_path)

    def run(mode=None, reason=None, existing=False, sid=SID):
        vs.existing = existing
        if mode:
            state.mkdir(parents=True, exist_ok=True)
            (state / "handoff-mode").write_text(mode + "\n")
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(
            {"session_id": sid, "transcript_path": str(t), "cwd": "/x/bob",
             **({"reason": reason} if reason else {})})))
        hook.main()
        log = tmp_path / "log" / "2027-01-04.jsonl"
        return {"log": log.read_text() if log.exists() else None, "calls": vs.calls, "spawned": spawned,
                "state": state}
    yield run
    tzset()


@pytest.mark.parametrize("mode", [None, "off", "garbage"])
def test_off_output_is_unchanged(run_hook, mode):
    out = run_hook(mode)
    assert out["log"] == GOLDEN_LOG and out["calls"] == GOLDEN_CALLS and out["spawned"] == []
    assert not (out["state"] / "dry-run.jsonl").exists()


@pytest.mark.parametrize("mode", [None, "dry-run"])
def test_existing_entry_is_never_replaced_by_the_short_one(run_hook, mode):
    out = run_hook(mode, existing=True)
    assert out["log"] == GOLDEN_LOG and out["calls"] == []  # no write, no commit


def test_dry_run_logs_tier_and_keeps_journal(run_hook):
    out = run_hook("dry-run")
    assert out["log"] == GOLDEN_LOG and out["calls"] == GOLDEN_CALLS and out["spawned"] == []
    lines = (out["state"] / "dry-run.jsonl").read_text().splitlines()
    assert len(lines) == 1
    line = json.loads(lines[0])
    assert (line["session"], line["tier"], line["reason"]) == (SID, "full", "durable-change") and line["ts"]


def test_live_enqueues_and_spawns(run_hook):
    out = run_hook("live")
    assert out["log"] == GOLDEN_LOG and out["calls"] == []
    assert out["spawned"] == [f"handoff-{SID}"]
    entry = json.loads((out["state"] / "queue" / f"handoff-{SID}.json").read_text())
    assert entry["tier"] == "full"
    assert entry["payload"] == {"transcript": entry["payload"]["transcript"], "session_id": SID, "cwd": "/x/bob",
                                "start": "2027-01-04T14:00:00-07:00", "date": "2027-01-04", "end_reason": None}
    assert entry["start_after"] > time.time() + hook.HANDOFF_DELAY - 10  # a shutdown kills it before it writes


def test_live_stores_the_last_typed_message(run_hook, monkeypatch):
    monkeypatch.setattr(hook.handoff, "seen", lambda payload: f"last of {Path(payload['transcript']).name}")
    out = run_hook("live")
    assert json.loads((out["state"] / "queue" / f"handoff-{SID}.json").read_text())["seen"] == "last of t.jsonl"


def test_live_records_end_reason(run_hook):
    out = run_hook("live", reason="clear")
    entry = json.loads((out["state"] / "queue" / f"handoff-{SID}.json").read_text())
    assert entry["payload"]["end_reason"] == "clear"


def test_dry_run_logs_end_reason(run_hook):
    out = run_hook("dry-run", reason="prompt_input_exit")
    assert json.loads((out["state"] / "dry-run.jsonl").read_text())["end_reason"] == "prompt_input_exit"


def test_live_skip_queues_nothing(run_hook, monkeypatch):
    monkeypatch.setattr(hook.handoff, "pick_tier", lambda transcript: ("skip", "no-message"))
    out = run_hook("live")
    assert out["calls"] == [] and out["spawned"] == [] and not (out["state"] / "queue").exists()
    entry = json.loads((out["state"] / "done" / f"handoff-{SID}.json").read_text())
    assert (entry["outcome"], entry["detail"]) == ("skipped", "tier rule: no-message")


def test_live_queue_failure_falls_back_to_journal(run_hook, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(hook.bob_runner, "enqueue", boom)
    out = run_hook("live")
    assert out["calls"] == GOLDEN_CALLS


def test_runner_child_does_nothing(run_hook, monkeypatch):
    monkeypatch.setenv("BOB_RUNNER", "1")
    out = run_hook("live")
    assert out["log"] is None and out["calls"] == [] and out["spawned"] == []


def _wait_for(condition, deadline=30):
    end = time.monotonic() + deadline
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return condition()


def test_journal_line_outlives_the_hook(tmp_path):
    # SessionEnd hooks get 1.5 s; the summary runs in a detached child so the hook returns at once.
    # The child blocks on a gate file instead of sleeping, so no wall-clock margin decides the result:
    # detached() returning while the child is still blocked proves the hook does not wait for it.
    gate = tmp_path / "gate"
    done = tmp_path / "done"

    def slow():
        if _wait_for(gate.exists):
            done.write_text("ok")

    hook.detached(slow)
    assert not done.exists()
    gate.write_text("go")
    assert _wait_for(done.exists)
    assert done.read_text() == "ok"


def test_hook_returns_before_it_reads_the_transcript(run_hook, tmp_path, monkeypatch):
    gate, parse = tmp_path / "gate", hook.parse_transcript
    monkeypatch.setattr(hook, "detached", DETACHED)
    monkeypatch.setattr(hook, "parse_transcript", lambda path: _wait_for(gate.exists) and parse(path))
    out = run_hook("live")
    queued = out["state"] / "queue" / f"handoff-{SID}.json"
    assert out["log"] is None and not queued.exists()
    gate.write_text("go")
    assert _wait_for(queued.exists)


def test_hook_does_the_work_itself_when_it_cannot_fork(run_hook, monkeypatch):
    def no_fork(fn, *args):
        raise OSError("no more processes")
    monkeypatch.setattr(hook, "detached", no_fork)
    assert run_hook("live")["spawned"] == [f"handoff-{SID}"]


def test_broken_job_module_still_logs_time(run_hook, monkeypatch):
    monkeypatch.setattr(hook, "handoff", None)
    monkeypatch.setattr(hook, "bob_runner", None)
    out = run_hook()
    assert out["log"] == GOLDEN_LOG and out["calls"] == GOLDEN_CALLS


def test_summary_helpers_do_not_depend_on_the_runner():
    # `off` must keep the short journal entry even when bob_runner.py or the job module can't import
    assert hook.generate_summary.__module__ == "session_summary"
    assert hook.extract_transcript_text.__module__ == "session_summary"


def _short_run(run_hook, tmp_path, mode):
    # 20 seconds: parse_transcript drops it, the runner must still see it
    t = _transcript(tmp_path, [_user("2027-01-04T21:00:00Z", "make a ticket for X please", cwd="/x/bob"),
                               _bash_reply("2027-01-04T21:00:20Z", "done")])
    assert hook.parse_transcript(str(t)) is None
    return run_hook(mode)


def test_short_session_dry_run_logs_tier(run_hook, tmp_path):
    out = _short_run(run_hook, tmp_path, "dry-run")
    assert out["log"] is None and out["calls"] == []
    line = json.loads((out["state"] / "dry-run.jsonl").read_text())
    assert (line["session"], line["tier"]) == (SID, "full")


def test_short_session_live_queues(run_hook, tmp_path):
    out = _short_run(run_hook, tmp_path, "live")
    assert out["log"] is None and out["calls"] == [] and out["spawned"] == [f"handoff-{SID}"]
    entry = json.loads((out["state"] / "queue" / f"handoff-{SID}.json").read_text())
    assert (entry["payload"]["start"], entry["payload"]["date"]) == ("2027-01-04T14:00:00-07:00", "2027-01-04")


@pytest.mark.parametrize("mode", [None, "off"])
def test_short_session_off_does_nothing(run_hook, tmp_path, mode):
    out = _short_run(run_hook, tmp_path, mode)
    assert out["log"] is None and out["calls"] == [] and out["spawned"] == []
    assert not (out["state"] / "dry-run.jsonl").exists()


@pytest.mark.parametrize("sid", ["", None])
def test_empty_session_id_skips_without_raising(run_hook, tmp_path, sid):
    out = run_hook("live")  # sets up state and patches; then call queue_handoff directly
    state = out["state"]
    with pytest.raises(hook.bob_runner.Refused):  # main() catches it and falls back to the journal line
        hook.queue_handoff({"session_id": sid, "transcript_path": "/x/t.jsonl"}, hook.datetime.now().astimezone(),
                           "2027-01-04")
    assert not [p for p in (state / "queue").glob("*.json") if p.name != f"handoff-{SID}.json"]
    lines = [json.loads(line) for line in (state / "dry-run.jsonl").read_text().splitlines()]
    assert len(lines) == 1 and lines[0]["reason"] == "no session id" and lines[0]["ts"]


def test_live_empty_session_id_falls_back_to_journal(run_hook):
    out = run_hook("live", sid="")
    assert out["spawned"] == [] and [c[0] for c in out["calls"]] == ["write", "commit"]
    assert re.fullmatch(r"[0-9A-Za-z]{8}", out["calls"][0][2])  # a name the journal readers match
    assert json.loads((out["state"] / "dry-run.jsonl").read_text())["reason"] == "no session id"


@pytest.mark.parametrize("sid, path, want", [
    ("a1b2c3d4-full-id", "/t/x.jsonl", "a1b2c3d4"),
    ("", "/t/e5f6a7b8-full-id.jsonl", "e5f6a7b8"),
    ("unknown", "/t/x.jsonl", "nosessid"),
    ("", "", "nosessid"),
])
def test_journal_sid_always_matches_the_reader_pattern(sid, path, want):
    assert hook.journal_sid(sid, path) == want


def test_no_vault_does_nothing(run_hook, tmp_path):
    (tmp_path / "vault").rmdir()
    out = run_hook("live")
    assert out["log"] is None and out["calls"] == [] and out["spawned"] == []


def test_live_off_the_mac_falls_back_to_journal(run_hook, monkeypatch):
    # The runner refuses to queue there; the session must still leave a trace
    monkeypatch.setattr(hook.bob_runner, "on_mac", lambda: False)
    out = run_hook("live")
    assert out["log"] == GOLDEN_LOG and out["calls"] == GOLDEN_CALLS and out["spawned"] == []


# --- a linked git worktree ------------------------------------------------

FAKE_CLAUDE = """#!/bin/bash
echo '{"result": "Planned the trip page. Wrote the plan."}'
"""


@pytest.fixture
def worktree(tmp_path):
    """A project that borrowed the hook, with its vault and runner kept out of git, and a linked worktree of it."""
    import shutil
    import subprocess
    repo, tree = tmp_path / "repo", tmp_path / "tree"
    for part in ("scripts", "plugins/personal-life-management/hooks"):
        shutil.copytree(HOOK.parents[3] / part, repo / part, ignore=shutil.ignore_patterns("__pycache__"))
    (repo / ".gitignore").write_text("/vault/\n/.local/\n__pycache__/\n")
    (repo / "vault" / "notes" / "journal").mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "claude").write_text(FAKE_CLAUDE)
    (tmp_path / "bin" / "claude").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "BOB_", "GIT_"))}
    env |= {f"GIT_{who}_{what}": "t@example.com" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
    env |= {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "HOME": str(tmp_path), "TZ": "America/Denver"}

    def run(*argv, **kw):
        return subprocess.run(argv, env=env, check=True, capture_output=True, text=True, **kw).stdout
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"], ["worktree", "add", "-q", str(tree)]):
        run("git", "-C", str(repo), *args)
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
        run("git", "-C", str(repo / "vault"), *args)
    if sys.platform == "darwin":
        run(sys.executable, str(repo / "scripts" / "bob_runner.py"), "mode", "handoff", "dry-run")
    env["CLAUDE_PROJECT_DIR"] = str(tree)

    def end_session():
        entries = [_user("2027-01-04T21:00:00Z", "fix the page please", cwd=str(tree))]
        for minute in (2, 4, 6):
            entries += [_bash_reply(f"2027-01-04T21:0{minute}:00Z", "ok"),
                        _user(f"2027-01-04T21:0{minute}:30Z", "and the next one", cwd=str(tree))]
        entries.append({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "name": "Edit", "input": {"file_path": str(tree / "a.py")}}]}})
        t = _transcript(tmp_path, entries)
        run(sys.executable, str(tree / "plugins/personal-life-management/hooks/log-session-time.py"),
            input=json.dumps({"session_id": SID, "transcript_path": str(t), "cwd": str(tree), "reason": "other"}))
    return repo, tree, end_session


def test_session_in_a_linked_worktree_is_logged_in_the_main_checkout(worktree):
    repo, tree, end_session = worktree
    end_session()
    entry = repo / "vault/notes/journal/2027-01-04/1400-a1b2c3d4.md"
    deadline = time.time() + 60  # a process of its own writes it
    while not entry.exists() and time.time() < deadline:
        time.sleep(0.1)
    assert "Planned the trip page" in entry.read_text()
    assert (repo / ".local/time-log/2027-01-04.jsonl").is_file()
    if sys.platform == "darwin":
        (line,) = (repo / ".local/runner/dry-run.jsonl").read_text().splitlines()
        assert json.loads(line)["tier"] == "full"  # an edit in the worktree lasts
    assert not (tree / ".local").exists() and not (tree / "vault").exists()


def test_worktree_of_a_repo_without_a_vault_gets_nothing(worktree):
    import shutil
    repo, tree, end_session = worktree
    shutil.rmtree(repo / "vault")
    shutil.rmtree(repo / ".local", ignore_errors=True)
    end_session()
    assert not (repo / ".local").exists() and not (tree / ".local").exists() and not (repo / "vault").exists()
