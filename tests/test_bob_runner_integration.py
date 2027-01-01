"""bob_runner end to end as real processes, against a stub `claude` script (no tokens). Mac only."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import handoff_record as hr  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the runner refuses to run off the Mac")

BR = ROOT / "scripts" / "bob_runner.py"
SUCCESS = ROOT / "tests" / "fixtures" / "runner" / "success.jsonl"

STUB_CLAUDE = f"""#!/bin/bash
# Stands in for `claude -p --resume`: stream-json on stdout, a handoff-record block in the transcript.
sleep 1
cat '{SUCCESS}'
if [ -n "$1" ]; then
  printf '%s\\n' '{{"type": "assistant", "message": {{"role": "assistant", "content": [{{"type": "text", "text": "Handoff Complete\\n```handoff-record\\n{{\\"mode\\": \\"auto\\"}}\\n```"}}]}}}}' >> "$1"
fi
"""

STUB_JOB = """
from pathlib import Path
import bob_runner as br

STUB = Path(__file__).with_name("claude-stub.sh")

def tier(payload, hint):
    return hint or "full"

def command(payload, tier):
    return br.Command(["bash", str(STUB), payload.get("transcript", "")], STUB.parent, 30)

def after(result):
    return br.default_outcome(result)
"""


def runner_env(tmp_path):
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "claude-stub.sh").write_text(STUB_CLAUDE)
    (jobs / "stub.py").write_text(STUB_JOB)
    return {**os.environ, "BOB_RUNNER_STATE": str(tmp_path / "runner"), "BOB_RUNNER_JOBS": str(jobs)}


def cli(env, *args):
    return subprocess.run([sys.executable, str(BR), *args], env=env, capture_output=True, text=True, timeout=60)


def test_enqueue_start_detached_then_wait(tmp_path):
    env = runner_env(tmp_path)
    payload = json.dumps({"transcript": str(tmp_path / "t.jsonl")})
    assert cli(env, "enqueue", "stub", "sess-1", "--payload", payload, "--start").returncode == 0
    assert cli(env, "wait", "sess-1", "--timeout", "0.2").returncode == 1  # still running
    assert cli(env, "wait", "sess-1", "--timeout", "15").returncode == 0
    entry = json.loads((tmp_path / "runner" / "done" / "stub-sess-1.json").read_text())
    assert entry["outcome"] == "ok" and entry["usage"]["cache_read_input_tokens"] == 215000
    assert hr.last_record(tmp_path / "t.jsonl").data == {"mode": "auto"}


def test_detached_run_survives_parent_exit(tmp_path):
    env = runner_env(tmp_path)
    subprocess.run(["bash", "-c", f"\"{sys.executable}\" \"{BR}\" enqueue stub s2 --start >/dev/null; exit 0"],
                   env=env, check=True)
    assert cli(env, "wait", "s2", "--timeout", "15").returncode == 0
    assert (tmp_path / "runner" / "done" / "stub-s2.json").exists()


def test_parallel_entries_both_finish(tmp_path):
    env = runner_env(tmp_path)
    for k in ("p1", "p2"):
        assert cli(env, "enqueue", "stub", k, "--start").returncode == 0
    assert all(cli(env, "wait", k, "--timeout", "15").returncode == 0 for k in ("p1", "p2"))
    status = json.loads(cli(env, "status").stdout)
    assert status["week"]["ok"] == 2 and status["full_runs"]["count"] == 2


CLAUDE_ON_PATH = f"""#!/bin/bash
# Stands in for the handoff job's `claude -p --resume <id> "<turn>" ...`: logs argv, appends the turn and a block.
echo "$@" > "$STUB_ARGV"
cat '{SUCCESS}'
printf '%s\\n' '{{"type": "user", "message": {{"role": "user", "content": "<command-name>/handoff</command-name>\\n<command-args>[bob-runner] unattended run at session end</command-args>"}}}}' >> "$STUB_TRANSCRIPT"
printf '%s\\n' '{{"type": "assistant", "message": {{"role": "assistant", "content": [{{"type": "text", "text": "## Handoff Complete\\n```handoff-record\\n{{\\"mode\\": \\"auto\\", \\"commit\\": \\"b2\\"}}\\n```"}}]}}}}' >> "$STUB_TRANSCRIPT"
"""


def test_real_handoff_job_full_tier_end_to_end(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude").write_text(CLAUDE_ON_PATH)
    (bin_dir / "claude").chmod(0o755)
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "do it"}}) + "\n")
    env = {**os.environ, "BOB_RUNNER_STATE": str(tmp_path / "runner"), "PATH": f"{bin_dir}:{os.environ['PATH']}",
           "BOB_RUNNER_VAULT": str(tmp_path / "no-vault"), "STUB_TRANSCRIPT": str(transcript),
           "STUB_ARGV": str(tmp_path / "argv")}
    env.pop("BOB_RUNNER_JOBS", None)
    payload = json.dumps({"transcript": str(transcript), "session_id": "s1", "cwd": str(tmp_path)})
    assert cli(env, "enqueue", "handoff", "s1", "--tier", "full", "--payload", payload, "--start").returncode == 0
    assert cli(env, "wait", "s1", "--timeout", "30").returncode == 0
    entry = json.loads((tmp_path / "runner" / "done" / "handoff-s1.json").read_text())
    assert (entry["outcome"], entry["tier"], entry["record"]) == ("ok", "full", {"mode": "auto", "commit": "b2"})
    assert (tmp_path / "argv").read_text().startswith("-p --resume s1 /handoff [bob-runner]")


NO_SKILL = """#!/bin/bash
# A session without the handoff skill: Claude Code stores the turn as plain text, and the run fails.
case "$*" in *--resume*)
  echo x >> "$STUB_CALLS"
  echo '{"type": "user", "uuid": "u2", "message": {"role": "user", "content": "/handoff [bob-runner] unattended run at session end"}}' >> "$STUB_TRANSCRIPT"
esac
exit 1
"""


def test_a_run_that_fails_is_not_taken_for_a_resumed_session(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in (("claude", NO_SKILL), ("osascript", f"#!/bin/bash\necho \"$@\" >> '{tmp_path}/notices'\n")):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(json.dumps({"type": "user", "uuid": "u1", "message": {"role": "user", "content": "do it"}}) + "\n")
    env = {**os.environ, "BOB_RUNNER_STATE": str(tmp_path / "runner"), "PATH": f"{bin_dir}:{os.environ['PATH']}",
           "BOB_RUNNER_VAULT": str(tmp_path / "no-vault"), "STUB_TRANSCRIPT": str(transcript),
           "STUB_CALLS": str(tmp_path / "calls")}
    env.pop("BOB_RUNNER_JOBS", None)
    payload = json.dumps({"transcript": str(transcript), "session_id": "s1", "cwd": str(tmp_path)})
    assert cli(env, "enqueue", "handoff", "s1", "--tier", "full", "--payload", payload).returncode == 0
    queued = tmp_path / "runner" / "queue" / "handoff-s1.json"
    queued.write_text(json.dumps({**json.loads(queued.read_text()), "seen": "u1"}))  # as the end hook stores it
    cli(env, "run", "handoff-s1")
    entry = json.loads((tmp_path / "runner" / "failed" / "handoff-s1.json").read_text())
    assert entry["outcome"] == "failed" and (tmp_path / "calls").read_text().split() == ["x", "x"]
    assert "handoff-s1: failed" in (tmp_path / "notices").read_text()


def test_two_runners_for_one_session_run_it_once(tmp_path):
    env = runner_env(tmp_path)
    calls = tmp_path / "calls"
    stub = tmp_path / "jobs" / "claude-stub.sh"
    stub.write_text(f"#!/bin/bash\necho x >> '{calls}'\n" + STUB_CLAUDE)
    cli(env, "enqueue", "stub", "s3")
    runners = [subprocess.Popen([sys.executable, str(BR), "run", "stub-s3"], env=env, stdout=subprocess.PIPE, text=True)
               for _ in range(2)]
    assert [json.loads(r.communicate(timeout=30)[0])["outcome"] for r in runners] == ["ok", "ok"]
    assert calls.read_text().split() == ["x"]
