import json
import os
import shlex
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bob_runner as br  # noqa: E402


@pytest.fixture
def runner(tmp_path, monkeypatch):
    state = tmp_path / "runner"
    monkeypatch.setenv("BOB_RUNNER_STATE", str(state))
    monkeypatch.setattr(br, "STATE", state)
    monkeypatch.setattr(br, "on_mac", lambda: True)
    return state


FIX = Path(__file__).resolve().parent / "fixtures" / "runner"


def stream(name):
    """A shell command that prints one of the recorded streams."""
    return f"cat {shlex.quote(str(FIX / name))}"


FAKE_JOB = """
from pathlib import Path
import bob_runner as br

def tier(payload, hint):
    return hint or payload.get("tier", "full")

def command(payload, tier):
    return br.Command(["bash", "-c", payload.get("script", "true")], Path(payload["cwd"]), payload.get("timeout", 30))

def after(result):
    return br.default_outcome(result)
"""


@pytest.fixture
def job_dir(tmp_path, monkeypatch):
    d = tmp_path / "jobs"
    d.mkdir()
    (d / "fake.py").write_text(FAKE_JOB)
    monkeypatch.setattr(br, "JOBS_DIR", d)
    return d


@pytest.fixture
def notes(monkeypatch):
    sent = []
    monkeypatch.setattr(br, "notify", lambda title, message: sent.append(message))
    return sent


def run_fake(cwd, **payload):
    br.enqueue("fake", "k", {"cwd": str(cwd), **payload})
    return br.run("fake-k")


def locate_dir(name):
    return br.locate(name)[0]


def write_running(name, attempts, script="true", cwd="/tmp"):
    job, _, key = name.partition("-")
    p = br.state_dir("running") / f"{name}.json"
    br.write_entry(p, {"job": job, "key": key, "payload": {"script": script, "cwd": cwd}, "tier": "full",
                       "attempts": attempts, "enqueued_at": br.now_iso()})
    return p


def touch(path, days_ago):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")
    t = time.time() - days_ago * 86400
    os.utime(path, (t, t))
    return path


# --- state -------------------------------------------------------------

def test_enqueue_writes_entry(runner):
    p = br.enqueue("handoff", "abc-123", {"x": 1}, tier="full")
    e = json.loads(p.read_text())
    assert p == runner / "queue" / "handoff-abc-123.json"
    assert (e["job"], e["key"], e["payload"], e["tier"], e["attempts"]) == ("handoff", "abc-123", {"x": 1}, "full", 0)


def test_enqueue_twice_keeps_one_entry(runner):
    br.enqueue("handoff", "k", {"v": 1})
    br.enqueue("handoff", "k", {"v": 2})
    assert [p.name for p in (runner / "queue").iterdir()] == ["handoff-k.json"]
    assert json.loads((runner / "queue" / "handoff-k.json").read_text())["payload"] == {"v": 2}


@pytest.mark.parametrize("key", ["../x", "a/b", "", "a b"])
def test_unsafe_key_refused(runner, key):
    with pytest.raises(br.Refused):
        br.enqueue("handoff", key)
    assert list(runner.rglob("*.json")) == []


def test_refuses_off_mac(runner, monkeypatch):
    monkeypatch.setattr(br, "on_mac", lambda: False)
    with pytest.raises(br.Refused):
        br.enqueue("handoff", "k")


def test_locate_and_move(runner):
    br.enqueue("handoff", "k")
    where, path = br.locate("handoff-k")
    assert where == "queue"
    path.with_suffix(".log").write_text("log")
    moved = br.move(path, "done")
    assert br.locate("handoff-k") == ("done", moved) and (runner / "done" / "handoff-k.log").exists()
    assert br.locate("handoff-nope") is None


def test_mode_defaults_off_and_round_trips(runner):
    assert br.read_mode("handoff") == "off"
    br.set_mode("handoff", "dry-run")
    assert br.read_mode("handoff") == "dry-run"
    with pytest.raises(br.Refused):
        br.set_mode("handoff", "on")


def test_hold_is_exclusive(runner):
    with br.hold("k"):
        with pytest.raises(br.Busy):
            with br.hold("k", timeout=0):
                pass
    with br.hold("k", timeout=0):
        pass


def test_wait_clear_and_held(runner):
    assert br.wait("k", timeout=0.1) is True
    with br.hold("k"):
        assert br.wait("k", timeout=0.3) is False


def test_wait_keeps_waiting_while_queued(runner):
    br.enqueue("handoff", "k")
    assert br.wait("k", timeout=0.3) is False


def test_wait_ignores_other_keys_with_same_suffix(runner):
    br.enqueue("a", "b-k")
    assert br.wait("k", timeout=0.1) is True


# --- execution -----------------------------------------------------------

SUCCESS = stream("success.jsonl")


def test_parse_stream_fixtures():
    ok = br.parse_stream(FIX / "success.jsonl")
    assert ok.is_error is False and ok.denials == 0 and ok.usage["cache_read_input_tokens"] == 215000
    assert br.parse_stream(FIX / "denied.jsonl").denials == 1
    assert br.parse_stream(FIX / "is_error.jsonl").is_error is True


def test_truncated_stream_is_failed(runner, job_dir, notes, tmp_path):
    assert br.parse_stream(FIX / "truncated.jsonl") == br.Stream(None, 0, {})
    assert br.parse_stream(tmp_path / "missing.log") == br.Stream(None, 0, {})
    e = run_fake(tmp_path, script=stream("truncated.jsonl"))
    assert e["outcome"] == "failed" and e["attempts"] == 2 and locate_dir("fake-k") == "failed"
    assert len(notes) == 1


def test_success_is_silent_and_records_usage(runner, job_dir, notes, tmp_path):
    e = run_fake(tmp_path, script=SUCCESS)
    assert e["outcome"] == "ok" and e["attempts"] == 1 and e["usage"]["cache_read_input_tokens"] == 215000
    assert locate_dir("fake-k") == "done" and (runner / "done" / "fake-k.log").exists() and notes == []


def test_denied_tool_is_partial_and_notifies(runner, job_dir, notes, tmp_path):
    e = run_fake(tmp_path, script=stream("denied.jsonl"))
    assert e["outcome"] == "partial" and e["attempts"] == 1 and locate_dir("fake-k") == "done"
    assert "retry fake-k" in notes[0]


def test_is_error_retries_then_fails(runner, job_dir, notes, tmp_path):
    e = run_fake(tmp_path, script=stream("is_error.jsonl"))
    assert e["outcome"] == "failed" and e["attempts"] == 2


def test_timeout_fails(runner, job_dir, notes, tmp_path):
    started = time.monotonic()
    e = run_fake(tmp_path, script="sleep 5", timeout=1)
    assert e["outcome"] == "failed" and time.monotonic() - started < 4.5


def test_skip_tier_runs_nothing(runner, job_dir, tmp_path):
    e = run_fake(tmp_path, tier="skip", script="touch should-not-exist")
    assert e["outcome"] == "skipped" and not (tmp_path / "should-not-exist").exists()
    assert locate_dir("fake-k") == "done"


def test_child_env(runner, job_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/somewhere")  # the login the session itself used
    out = tmp_path / "env.txt"
    run_fake(tmp_path, script=f'echo "$BOB_RUNNER $BOB_RUNNER_JOB $CLAUDE_CONFIG_DIR ${{PATH%%:*}}" > "{out}"; {SUCCESS}')
    assert out.read_text().splitlines() == [f"1 fake /somewhere {br.ROOT / 'bin'}"]


def test_missing_program_fails_visibly(runner, job_dir, notes, tmp_path):
    (job_dir / "fake.py").write_text(FAKE_JOB.replace('"bash", "-c"', '"no-such-program-here", "-c"'))
    e = run_fake(tmp_path)
    assert e["outcome"] == "failed" and "no-such-program-here" in e["detail"] and len(notes) == 1


def test_pull_vault_before_command(runner, job_dir, tmp_path, monkeypatch):
    pulled = []
    monkeypatch.setattr(br, "pull_vault", lambda: pulled.append(1))
    (job_dir / "fake.py").write_text(FAKE_JOB.replace('payload.get("timeout", 30))',
                                                      'payload.get("timeout", 30), pull_vault=True)'))
    assert run_fake(tmp_path, script=SUCCESS)["outcome"] == "ok" and pulled == [1]


def test_recover_requeues_orphans_detached(runner, job_dir, notes, tmp_path, monkeypatch):
    spawned = []
    monkeypatch.setattr(br, "spawn", spawned.append)
    write_running("fake-a", attempts=1, script=SUCCESS, cwd=str(tmp_path))
    write_running("fake-b", attempts=2)
    assert sorted(br.recover()) == ["fake-a", "fake-b"] and sorted(spawned) == ["fake-a", "fake-b"]
    assert locate_dir("fake-a") == "queue" and locate_dir("fake-b") == "queue"
    assert br.run("fake-a")["outcome"] == "ok" and br.read_entry(br.locate("fake-a")[1])["attempts"] == 2
    e = br.run("fake-b")
    assert e["outcome"] == "failed" and e["detail"] == "runner died twice" and locate_dir("fake-b") == "failed"


def test_recover_skips_entry_whose_lock_is_held(runner, job_dir, monkeypatch):
    monkeypatch.setattr(br, "spawn", lambda name: None)
    write_running("fake-a", attempts=1)
    with br.hold("a"):
        assert br.recover() == []
    assert locate_dir("fake-a") == "running"


def test_recover_starts_stale_queue_entry_only(runner, job_dir, monkeypatch):
    spawned = []
    monkeypatch.setattr(br, "spawn", spawned.append)
    stale = br.enqueue("fake", "old")
    t = time.time() - 120
    os.utime(stale, (t, t))
    br.enqueue("fake", "new")
    assert br.recover() == ["fake-old"] and spawned == ["fake-old"]


def test_own_entry_runs_before_orphans_finish(runner, job_dir, tmp_path, monkeypatch):
    spawned = []
    monkeypatch.setattr(br, "spawn", spawned.append)
    write_running("fake-slow", attempts=0, script="sleep 30", cwd=str(tmp_path))
    started = time.monotonic()
    assert run_fake(tmp_path, script=SUCCESS)["outcome"] == "ok"
    assert time.monotonic() - started < 5 and spawned == ["fake-slow"]


BOOM_JOB = """
import bob_runner as br
def tier(payload, hint):
    if payload.get("raise") == "tier":
        raise ValueError("bad transcript")
    return "full"
def command(payload, tier):
    return None
def after(result):
    raise ValueError("bad transcript")
"""


@pytest.mark.parametrize("where", ["tier", "after"])
def test_job_exception_fails_entry_and_notifies(runner, job_dir, notes, where):
    (job_dir / "boom.py").write_text(BOOM_JOB)
    br.enqueue("boom", "k", {"raise": where})
    e = br.run("boom-k")
    assert e["outcome"] == "failed" and "ValueError: bad transcript" in e["detail"]
    assert locate_dir("boom-k") == "failed" and len(notes) == 1


def test_missing_job_fails_entry(runner, job_dir, notes):
    br.enqueue("gone", "k")
    e = br.run("gone-k")
    assert e["outcome"] == "failed" and "no such job" in e["detail"] and len(notes) == 1


def test_raising_orphan_does_not_block_own_entry(runner, job_dir, notes, tmp_path, monkeypatch):
    monkeypatch.setattr(br, "spawn", lambda name: br.run(name))  # orphan runs right away, inline
    p = br.state_dir("running") / "gone-x.json"
    br.write_entry(p, {"job": "gone", "key": "x", "payload": {}, "tier": None, "attempts": 0})
    assert run_fake(tmp_path, script=SUCCESS)["outcome"] == "ok"
    assert locate_dir("gone-x") == "failed"


def test_timeout_kills_process_tree(runner, job_dir, notes, tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    run_fake(tmp_path, script=f"sleep 30 & echo $! > {pid_file}; wait", timeout=1)
    pid = int(pid_file.read_text())
    time.sleep(0.5)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_max_turns_is_failed(runner, job_dir, notes, tmp_path):
    assert br.parse_stream(FIX / "max_turns.jsonl").is_error is True
    assert run_fake(tmp_path, script=stream("max_turns.jsonl"))["outcome"] == "failed"


def test_success_clears_stale_failed_twin(runner, job_dir, notes, tmp_path):
    put("failed", "fake-k", outcome="failed", attempts=2)
    (runner / "failed" / "fake-k.log").write_text("old")
    assert run_fake(tmp_path, script=SUCCESS)["outcome"] == "ok"
    assert not (runner / "failed" / "fake-k.json").exists() and not (runner / "failed" / "fake-k.log").exists()
    assert br.status()["failed"] == []


def test_spawn_logs_stderr_to_state(runner, monkeypatch):
    seen = {}

    class FakePopen:
        def __init__(self, argv, **kw):
            seen.update(kw)
            self.pid = 42
    monkeypatch.setattr(br.subprocess, "Popen", FakePopen)
    assert br.spawn("fake-k") == 42
    assert Path(seen["stderr"].name) == runner / "runner-errors.log" and seen["start_new_session"]


def test_run_of_entry_already_taken_returns_it(runner, job_dir, tmp_path):
    run_fake(tmp_path, script=SUCCESS)
    assert br.run("fake-k")["outcome"] == "ok"


def test_prune_keeps_recent(runner):
    old = touch(runner / "done" / "x.log", days_ago=15)
    new = touch(runner / "failed" / "y.json", days_ago=1)
    assert br.prune() == [old] and new.exists() and not old.exists()


# --- status, retry, CLI ------------------------------------------------------

def U(input_tokens, cache_read):
    return {"input_tokens": input_tokens, "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": cache_read, "output_tokens": 10}


def put(where, name, outcome="ok", tier="full", usage=None, finished_days_ago=0, attempts=1):
    job, _, key = name.partition("-")
    finished = datetime.now().astimezone() - timedelta(days=finished_days_ago)
    p = br.state_dir(where) / f"{name}.json"
    br.write_entry(p, {"job": job, "key": key, "payload": {}, "tier": tier, "attempts": attempts,
                       "outcome": outcome, "detail": "", "usage": usage or {},
                       "finished_at": finished.isoformat(timespec="seconds")})
    return p


def test_status_counts_week_and_medians(runner):
    put("done", "h-1", outcome="ok", usage=U(100, 900), finished_days_ago=1)
    put("done", "h-2", outcome="partial", usage=U(300, 700), finished_days_ago=2)
    put("failed", "h-3", outcome="failed", finished_days_ago=1)
    put("done", "h-4", outcome="ok", usage=U(1, 1), finished_days_ago=9)
    put("done", "h-5", outcome="skipped", tier="line", finished_days_ago=0)
    br.enqueue("h", "6")
    s = br.status()
    assert s["week"] == {"ok": 1, "partial": 1, "failed": 1, "skipped": 1, "parked": 0}
    assert s["full_runs"] == {"count": 2, "median_input_tokens": 1000, "median_cache_read": 800}
    assert [a["name"] for a in s["attention"]] == ["h-3", "h-2"]
    assert s["failed"] == ["h-3"] and s["queued"] == ["h-6"] and s["running"] == []


def test_status_counts_skip_reasons(runner):
    # after-record-no-tools means a handoff was already recorded, not that none was typed
    for name, reason, days in (("handoff-a", "tier rule: after-record-no-tools", 1),
                               ("handoff-b", "tier rule: after-record-no-tools", 2),
                               ("handoff-c", "tier rule: no-message", 1),
                               ("handoff-d", "covered by PS-12.md", 0),
                               ("handoff-e", "tier rule: after-record-no-tools", 9)):
        br.write_entry(br.state_dir("done") / f"{name}.json",
                       {"job": "handoff", "key": name[8:], "tier": "skip", "outcome": "skipped", "detail": reason,
                        "finished_at": (datetime.now().astimezone() - timedelta(days=days)).isoformat()})
    put("done", "h-1", outcome="ok", finished_days_ago=1)
    s = br.status()
    assert s["skip_reasons"] == {"after-record-no-tools": 2, "no-message": 1, "covered by PS-12.md": 1}
    assert br.status.__doc__ and "after-record-no-tools" in br.status.__doc__


def test_status_empty(runner):
    s = br.status()
    assert s["full_runs"] == {"count": 0, "median_input_tokens": None, "median_cache_read": None}


def test_retry_requeues_failed_and_partial_only(runner, monkeypatch):
    spawned = []
    monkeypatch.setattr(br, "spawn", spawned.append)
    put("failed", "h-3", outcome="failed", attempts=2)
    put("done", "h-2", outcome="partial")
    put("done", "h-1", outcome="ok")
    assert br.retry("h-3") == runner / "queue" / "h-3.json" and spawned == ["h-3"]
    e = br.read_entry(runner / "queue" / "h-3.json")
    assert e["attempts"] == 0 and "outcome" not in e
    assert br.retry("h-2") == runner / "queue" / "h-2.json"
    with pytest.raises(br.Refused):
        br.retry("h-1")
    with pytest.raises(br.Refused):
        br.retry("h-404")


def test_cli_mode_and_refusal(runner, capsys):
    assert br.main(["mode", "handoff", "live"]) == 0 and br.read_mode("handoff") == "live"
    assert json.loads(capsys.readouterr().out)["mode"] == "live"
    assert br.main(["mode", "handoff"]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "live"
    assert br.main(["enqueue", "handoff", "../x"]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "refused"


def test_cli_enqueue_with_tier_payload_and_start(runner, monkeypatch, capsys):
    spawned = []
    monkeypatch.setattr(br, "spawn", spawned.append)
    assert br.main(["enqueue", "handoff", "s1", "--tier", "full", "--payload", '{"a": 1}', "--start"]) == 0
    e = br.read_entry(runner / "queue" / "handoff-s1.json")
    assert (e["tier"], e["payload"]) == ("full", {"a": 1}) and spawned == ["handoff-s1"]
    assert json.loads(capsys.readouterr().out)["entry"] == "handoff-s1"


def test_cli_wait_exit_codes(runner):
    assert br.main(["wait", "k", "--timeout", "0.1"]) == 0
    br.enqueue("handoff", "k")
    assert br.main(["wait", "k", "--timeout", "0.1"]) == 1


def test_skip_records_a_finished_skipped_entry(runner):
    # The next session start reads this as skipped, not as a miss
    (runner / "failed").mkdir(parents=True)
    (runner / "failed" / "handoff-k.json").write_text(json.dumps({"job": "handoff", "key": "k", "outcome": "failed"}))
    p = br.skip("handoff", "k", "rollback rehearsal")
    e = json.loads(p.read_text())
    assert p == runner / "done" / "handoff-k.json"
    assert (e["outcome"], e["detail"], e["tier"]) == ("skipped", "rollback rehearsal", "skip") and e["finished_at"]
    assert not (runner / "failed" / "handoff-k.json").exists()


def test_skip_refuses_a_queued_or_running_entry(runner):
    br.enqueue("handoff", "k")
    with pytest.raises(br.Refused):
        br.skip("handoff", "k", "x")


def test_skip_cli_needs_a_reason(runner, capsys):
    with pytest.raises(SystemExit):
        br.main(["skip", "handoff", "k"])
    assert br.main(["skip", "handoff", "k", "--reason", "covered by PS-12.md"]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["status"] == "skipped"


# --- the notification ---

HARD_TEXT = 'handoff-k: failed — "bob" \\ done'


def osa_args(script):
    return [a for line in script for a in ("-e", line)]


@pytest.mark.skipif(sys.platform != "darwin", reason="osacompile is part of macOS")
def test_notification_script_compiles_and_takes_any_text(tmp_path):
    r = subprocess.run(["osacompile", "-o", str(tmp_path / "n.scpt"), *osa_args(br.NOTIFY_SCRIPT)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    # The same script, returning its texts instead of showing them
    quiet = [line.replace("display notification ", "return ").replace(" with title ", " & linefeed & ")
             for line in br.NOTIFY_SCRIPT]
    r = subprocess.run(["osascript", *osa_args(quiet), "Bob runner", HARD_TEXT], capture_output=True, text=True)
    assert r.stdout == f"{HARD_TEXT}\nBob runner\n", r.stderr


def test_notification_text_is_never_part_of_the_script(runner, monkeypatch):
    calls = []
    monkeypatch.setattr(br.subprocess, "run", lambda argv, **kw: calls.append(argv) or
                        subprocess.CompletedProcess(argv, 0, "", ""))
    br.notify("Bob runner", HARD_TEXT)
    assert calls == [["osascript", *osa_args(br.NOTIFY_SCRIPT), "Bob runner", HARD_TEXT]]
    assert not (runner / "runner-errors.log").exists()


def test_failed_notification_is_logged(runner, monkeypatch):
    monkeypatch.setattr(br.subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "error -2741"))
    br.notify("Bob runner", "handoff-k: failed")
    log = (runner / "runner-errors.log").read_text()
    assert "error -2741" in log and "handoff-k: failed" in log


# --- a session resumed before its run ---

SEEN_JOB = FAKE_JOB + """
def seen(payload):
    f = Path(payload["cwd"]) / "last-message"
    return f.read_text() if f.exists() else None
"""


@pytest.fixture
def resumable(runner, job_dir, notes, tmp_path, monkeypatch):
    (job_dir / "fake.py").write_text(SEEN_JOB)
    monkeypatch.setattr(br, "spawn", lambda name: None)

    def enqueue(seen="m1"):
        br.enqueue("fake", "k", {"cwd": str(tmp_path), "script": f"echo x >> '{tmp_path}/ran'; {SUCCESS}"}, seen=seen)
    enqueue.now = (tmp_path / "last-message").write_text
    enqueue.ran = (tmp_path / "ran").exists
    return enqueue


def test_unchanged_session_runs(resumable):
    resumable.now("m1")
    resumable("m1")
    assert br.run("fake-k")["outcome"] == "ok" and resumable.ran()


def test_session_resumed_before_its_run_is_skipped(resumable, notes):
    resumable("m1")
    resumable.now("m2")
    e = br.run("fake-k")
    assert (e["outcome"], e["detail"]) == ("skipped", br.RESUMED) and not resumable.ran() and notes == []
    assert br.status()["skip_reasons"] == {br.RESUMED: 1}


def test_resumed_session_queues_again_and_runs(resumable):
    resumable("m1")
    resumable.now("m2")
    assert br.run("fake-k")["outcome"] == "skipped"
    resumable("m2")  # its next end
    assert br.run("fake-k")["outcome"] == "ok" and resumable.ran()
    assert br.status()["week"]["skipped"] == 0


def test_retry_runs_whatever_was_typed_since(resumable, tmp_path, job_dir):
    resumable.now("m1")
    br.enqueue("fake", "k", {"cwd": str(tmp_path), "script": "exit 1"}, seen="m1")
    assert br.run("fake-k")["outcome"] == "failed"
    resumable.now("m2")
    path = br.retry("fake-k")
    e = br.read_entry(path)
    assert "seen" not in e
    e["payload"]["script"] = SUCCESS
    br.write_entry(path, e)
    assert br.run("fake-k")["outcome"] == "ok"


@pytest.mark.parametrize("stored,now", [(None, "m2"), ("m1", None)])
def test_nothing_to_compare_runs(resumable, stored, now):  # an older queue entry; an unreadable transcript
    if now:
        resumable.now(now)
    resumable(stored)
    assert br.run("fake-k")["outcome"] == "ok"


def test_job_without_the_check_runs(runner, job_dir, notes, tmp_path):
    br.enqueue("fake", "k", {"cwd": str(tmp_path), "script": SUCCESS}, seen="m1")
    assert br.run("fake-k")["outcome"] == "ok"


def test_the_pull_before_a_run_uses_the_main_checkouts_vault(monkeypatch, tmp_path):
    import vault_sync
    pulled = []
    monkeypatch.delenv("BOB_RUNNER_VAULT", raising=False)
    monkeypatch.setattr(vault_sync, "pull", pulled.append)
    monkeypatch.setattr(br, "ROOT", tmp_path)  # what project_root finds from a linked worktree
    br.pull_vault()
    assert pulled == [tmp_path / "vault"]


# --- shutdown parking ------------------------------------------------

PARK_JOB = FAKE_JOB + "\nPARK_ON_REBOOT = True\n"


def test_enqueue_delay_sets_start_after(runner):
    before = time.time()
    e = br.read_entry(br.enqueue("fake", "k", delay=60))
    assert before + 60 <= e["start_after"] <= time.time() + 60
    assert "start_after" not in br.read_entry(br.enqueue("fake", "j"))


def test_run_waits_until_start_after(runner, job_dir, tmp_path, monkeypatch):
    slept = []
    monkeypatch.setattr(br.time, "sleep", slept.append)
    br.enqueue("fake", "k", {"cwd": str(tmp_path), "script": SUCCESS}, delay=60)
    assert br.run("fake-k")["outcome"] == "ok"
    assert 55 < slept[0] <= 60  # later sleeps are the lock's polling


def test_recover_leaves_delayed_queue_entry_alone(runner, job_dir, monkeypatch):
    spawned = []
    monkeypatch.setattr(br, "spawn", spawned.append)
    p = br.enqueue("fake", "k", delay=300)
    t = time.time() - 120  # older than STALE_QUEUE_SECONDS, but not yet due
    os.utime(p, (t, t))
    assert br.recover() == [] and spawned == []


@pytest.mark.parametrize("where", ["queue", "running"])
def test_recover_parks_entry_queued_before_boot(runner, job_dir, monkeypatch, where):
    (job_dir / "park.py").write_text(PARK_JOB)
    spawned = []
    monkeypatch.setattr(br, "spawn", spawned.append)
    p = br.enqueue("park", "s1")
    if where == "running":
        p = br.move(p, "running")
    t = time.time() - 120
    os.utime(p, (t, t))
    assert br.recover(boot=time.time()) == [] and spawned == []
    assert locate_dir("park-s1") == "done"
    e = br.read_entry(br.locate("park-s1")[1])
    assert e["outcome"] == "parked" and "shut down" in e["detail"]


def test_recover_can_park_without_starting_anything(runner, job_dir, monkeypatch):
    (job_dir / "park.py").write_text(PARK_JOB)
    monkeypatch.setattr(br, "spawn", lambda name: pytest.fail("started a run"))
    queued, running = br.enqueue("park", "s1", delay=60), br.move(br.enqueue("park", "s2"), "running")
    boot = time.time() + 1  # queued a moment before the shutdown, so not yet stale
    with br.hold("s2"):  # a live run
        assert br.recover(boot=boot, start=False) == []
    assert (locate_dir("park-s1"), locate_dir("park-s2")) == ("done", "running")
    br.recover(boot=boot, start=False)
    assert locate_dir("park-s2") == "done"
    for p in (br.enqueue("park", "s3"), br.enqueue("fake", "k")):  # after the boot; a job that doesn't park
        os.utime(p, (1, 1))
    br.recover(boot=time.time() - 3600, start=False)
    assert locate_dir("park-s3") == locate_dir("fake-k") == "queue"


def test_recover_reruns_pre_boot_entry_of_job_that_does_not_park(runner, job_dir, monkeypatch):
    spawned = []
    monkeypatch.setattr(br, "spawn", spawned.append)
    p = br.enqueue("fake", "k")
    t = time.time() - 120
    os.utime(p, (t, t))
    assert br.recover(boot=time.time()) == ["fake-k"]


def test_recover_reruns_entry_queued_after_boot(runner, job_dir, monkeypatch):
    (job_dir / "park.py").write_text(PARK_JOB)
    spawned = []
    monkeypatch.setattr(br, "spawn", spawned.append)
    p = br.move(br.enqueue("park", "s1"), "running")
    assert br.recover(boot=time.time() - 3600) == ["park-s1"]


def test_boot_time_parses_sysctl(monkeypatch):
    out = "{ sec = 1799096400, usec = 734022 } Mon Jan  4 14:00:00 2027\n"
    monkeypatch.setattr(br.subprocess, "run", lambda *a, **k: br.subprocess.CompletedProcess(a, 0, out, ""))
    assert br.boot_time() == 1799096400


def test_boot_time_none_when_sysctl_fails(monkeypatch):
    def boom(*a, **k):
        raise OSError("no sysctl")
    monkeypatch.setattr(br.subprocess, "run", boom)
    assert br.boot_time() is None


def test_parked_needs_attention_and_can_be_retried(runner, monkeypatch):
    monkeypatch.setattr(br, "spawn", lambda name: None)
    put("done", "h-p", outcome="parked")
    assert [a["name"] for a in br.status()["attention"]] == ["h-p"]
    assert br.status()["week"]["parked"] == 1
    assert br.retry("h-p") == runner / "queue" / "h-p.json"


def test_retry_after_a_reboot_runs_instead_of_parking_again(runner, job_dir, notes, tmp_path, monkeypatch):
    (job_dir / "park.py").write_text(PARK_JOB)
    monkeypatch.setattr(br, "spawn", lambda name: None)
    monkeypatch.setattr(br, "boot_time", lambda: time.time() - 600)
    before = datetime.fromtimestamp(time.time() - 3600).astimezone().isoformat(timespec="seconds")
    calls = tmp_path / "calls"
    for where, key, outcome in (("done", "s1", "parked"), ("failed", "s2", "failed")):
        p = put(where, f"park-{key}", outcome=outcome)
        script = f"echo {key} >> '{calls}'; {SUCCESS}"
        br.write_entry(p, {**br.read_entry(p), "enqueued_at": before, "payload": {"cwd": str(tmp_path), "script": script}})
        br.retry(f"park-{key}")
    assert [br.run(name)["outcome"] for name in ("park-s1", "park-s2")] == ["ok", "ok"]
    assert calls.read_text().split() == ["s1", "s2"]


def use(id, name, path, key="file_path"):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": id, "name": name, "input": {key: path}}]}}


def done(id, is_error=False):
    return {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": id, "is_error": is_error, "content": "x"}]}}


def denial(id, name, path, key="file_path"):
    return {"tool_name": name, "tool_use_id": id, "tool_input": {key: path}}


def denials(tmp_path, events, *denied):
    log = tmp_path / "s.log"
    result = {"type": "result", "subtype": "success", "is_error": False, "usage": {}, "permission_denials": list(denied)}
    log.write_text("".join(json.dumps(e) + "\n" for e in [*events, result]))
    return br.parse_stream(log).denials


A, B = "/w/a.md", "/w/b.md"
REFUSED = [use("1", "Write", A), done("1", True)]  # the denied call and its refusal
DENIED = denial("1", "Write", A)


@pytest.mark.parametrize("first,then", [("Write", "Write"), ("Write", "Edit"), ("Edit", "Write"), ("Edit", "Edit")])
def test_recovered_denial_not_counted(tmp_path, first, then):
    events = [use("1", first, A), done("1", True), use("2", then, A), done("2")]
    assert denials(tmp_path, events, denial("1", first, A)) == 0


def test_recovered_denial_makes_the_run_ok(runner, job_dir, notes, tmp_path):
    denials(tmp_path, [*REFUSED, use("2", "Write", A), done("2")], DENIED)
    e = run_fake(tmp_path, script=f"cat {tmp_path / 's.log'}")
    assert e["outcome"] == "ok" and notes == []


def test_recovered_denial_result_without_is_error_is_a_success(tmp_path):
    ok = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "2", "content": "x"}]}}
    assert denials(tmp_path, [*REFUSED, use("2", "Write", A), ok], DENIED) == 0


@pytest.mark.parametrize("events", [
    REFUSED,  # never retried
    [*REFUSED, use("2", "Write", B), done("2")],  # another path
    [*REFUSED, use("2", "Write", A), done("2", True)],  # the retry failed
    [*REFUSED, use("2", "Write", A)],  # no result for the retry
    [*REFUSED, use("2", "Write", A, key="path"), done("2")],  # no file_path
    [*REFUSED, use("2", "Read", A), done("2")],  # not a write
    [*REFUSED, use("2", "NotebookEdit", A), done("2")],
    [use("0", "Write", A), done("0"), *REFUSED],  # succeeded before, not after
    [use("1", "Write", A), use("2", "Write", A), done("2"), done("1", True)],  # parallel, not a retry
    [use("2", "Write", A), done("2")],  # the denied call is not in the stream
    [use("1", "Write", A), use("2", "Write", A), done("2")],  # its refusal is not in the stream
    [use("1", "Write", A), done("1"), use("2", "Write", A), done("2")],  # "denied" yet succeeded: contradictory
    [use("1", "Write", B), done("1", True), use("2", "Write", A), done("2")],  # the stream names another path
    [*REFUSED, use("2", "Write", A), done("2"), use("2", "Write", B), done("2", True)],  # a reused id
    [*REFUSED, use("2", "Write", A), {"type": "user", "message": {"content": "text"}}, {"type": "user"},
     {"type": "assistant", "message": None}, {"type": "assistant", "message": {"content": [None, "x", {}]}}],
])
def test_recovered_denial_unsure_is_counted(tmp_path, events):
    assert denials(tmp_path, events, DENIED) == 1


@pytest.mark.parametrize("d", [
    denial("1", "Bash", A, key="command"), denial("1", "NotebookEdit", A), denial("1", "Write", A, key="path"),
    denial(None, "Write", A), denial("1", "Write", None), {"tool_name": "Write"}, "Write", None,
])
def test_recovered_denial_other_denials_always_count(tmp_path, d):
    events = [*REFUSED, use("2", "Write", A), done("2")]
    assert denials(tmp_path, events, d) == 1
    assert denials(tmp_path, events, d, DENIED) == 1  # only the recovered one is dropped


def test_recovered_denial_relative_path_is_counted(tmp_path):
    events = [use("1", "Write", "a.md"), done("1", True), use("2", "Write", "a.md"), done("2")]
    assert denials(tmp_path, events, denial("1", "Write", "a.md")) == 1  # the cwd may have moved in between


def test_recovered_denial_own_retry_denied_is_counted(tmp_path):
    events = [*REFUSED, use("2", "Write", A), done("2", True), use("3", "Write", A), done("3")]
    assert denials(tmp_path, events, DENIED, denial("2", "Write", A)) == 0
    assert denials(tmp_path, events[:4], DENIED, denial("2", "Write", A)) == 2


# --- sessions that ended without a handoff entry ----------------------------

MISS_NOW = datetime.fromisoformat("2027-01-05T13:00:00-07:00")


def time_log(d, day, *sessions):
    d.mkdir(parents=True, exist_ok=True)
    with open(d / f"{day}.jsonl", "a") as f:
        for sid, end in sessions:
            f.write(json.dumps({"start": end, "end": end, "session_id": sid}) + "\n")


def missed(runner, tmp_path):
    return br.missed_handoffs(tmp_path / "time-log", tmp_path / "journal", now=MISS_NOW, state=runner)


def test_missed_handoff_flags_session_with_no_entry_or_journal_line(runner, tmp_path):
    time_log(tmp_path / "time-log", "2027-01-04", ("aaaaaaaa", "2027-01-04T20:00:00Z"))
    time_log(tmp_path / "time-log", "2027-01-05", ("bbbbbbbb", "2027-01-05T19:00:00Z"))
    assert missed(runner, tmp_path) == [("aaaaaaaa", "2027-01-04"), ("bbbbbbbb", "2027-01-05")]


@pytest.mark.parametrize("where", br.ENTRY_DIRS)
def test_runner_entry_in_any_state_is_not_a_miss(runner, tmp_path, where):
    time_log(tmp_path / "time-log", "2027-01-05", ("aaaaaaaa", "2027-01-05T19:00:00Z"))
    (runner / where).mkdir(parents=True)
    (runner / where / "handoff-aaaaaaaa-full-id.json").write_text("{}")
    assert missed(runner, tmp_path) == []


def test_skip_entry_is_not_a_miss(runner, tmp_path):
    time_log(tmp_path / "time-log", "2027-01-05", ("aaaaaaaa", "2027-01-05T19:00:00Z"))
    br.skip("handoff", "aaaaaaaa-full-id", "tier rule: not-cli")
    assert missed(runner, tmp_path) == []


def test_journal_session_line_is_not_a_miss(runner, tmp_path):
    time_log(tmp_path / "time-log", "2027-01-04", ("aaaaaaaa", "2027-01-04T20:00:00Z"))
    (tmp_path / "journal").mkdir()
    (tmp_path / "journal" / "2027-01-05.md").write_text(
        "## 09:00 Something\n**Session:** `aaaaaaaa-full-id`\n")
    assert missed(runner, tmp_path) == []


def test_journal_entry_file_is_not_a_miss(runner, tmp_path):
    time_log(tmp_path / "time-log", "2027-01-04", ("aaaaaaaa", "2027-01-04T20:00:00Z"))
    day = tmp_path / "journal" / "2027-01-04"
    day.mkdir(parents=True)
    (day / "0900-aaaaaaaa.md").write_text("### 09:00 Something\n")
    assert missed(runner, tmp_path) == []


def test_session_ended_under_ten_minutes_ago_is_not_yet_a_miss(runner, tmp_path):
    time_log(tmp_path / "time-log", "2027-01-05", ("aaaaaaaa", "2027-01-05T19:55:00Z"))
    assert missed(runner, tmp_path) == []


def test_older_logs_and_bad_lines_are_ignored(runner, tmp_path):
    time_log(tmp_path / "time-log", "2027-01-03", ("aaaaaaaa", "2027-01-03T20:00:00Z"))
    (tmp_path / "time-log" / "2027-01-05.jsonl").write_text('not json\n{"session_id": "cccccccc"}\n')
    assert missed(runner, tmp_path) == []


def test_resumed_session_is_reported_once(runner, tmp_path):
    time_log(tmp_path / "time-log", "2027-01-05", ("aaaaaaaa", "2027-01-05T17:00:00Z"),
             ("aaaaaaaa", "2027-01-05T19:00:00Z"))
    assert missed(runner, tmp_path) == [("aaaaaaaa", "2027-01-05")]
