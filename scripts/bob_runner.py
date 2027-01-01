#!/usr/bin/env python3
"""Run Bob's jobs headlessly, outliving the terminal that queued them (Mac only).

A generic queue, lock, retry and report around a job's command. It knows little about handoffs; a job
module in runner_jobs/ supplies the specifics. The `handoff` job is the only one published here.
Guide: docs/handoffs.md

    bob_runner.py enqueue JOB KEY [--tier T] [--payload JSON] [--start]
    bob_runner.py run NAME
    bob_runner.py status
    bob_runner.py retry NAME
    bob_runner.py skip JOB KEY --reason TEXT
    bob_runner.py wait KEY --timeout N
    bob_runner.py mode JOB [off|dry-run|live]

NAME is <job>-<key>. Prints one JSON object. Exit 0 on success, 2 when the request is refused,
1 on an unexpected error (and for `wait`, when it timed out).

Mac only: it asks sysctl when the machine last booted and osascript to show a notification, and it was only
ever run there. Elsewhere it refuses to queue or run anything.
"""
import argparse
import fcntl
import importlib.util
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from project_root import project_root  # noqa: E402

ROOT = project_root(Path(__file__).resolve().parents[1])
STATE = Path(os.environ.get("BOB_RUNNER_STATE") or ROOT / ".local" / "runner")
JOBS_DIR = Path(os.environ.get("BOB_RUNNER_JOBS") or Path(__file__).resolve().parent / "runner_jobs")
MAX_ATTEMPTS = 2
KEEP_DAYS = 14
STALE_QUEUE_SECONDS = 60  # a queued entry no runner picked up within this is started again
KILL_GRACE_SECONDS = 5
STATUS_DAYS = 7
MISSED_AFTER_MINUTES = 10  # a session that ended this long ago should have a handoff entry
OUTCOMES = ("ok", "partial", "failed", "skipped", "parked")
ATTENTION = ("partial", "failed", "parked")
DIRS = ("queue", "running", "done", "failed", "locks")
ENTRY_DIRS = ("queue", "running", "done", "failed")
MODES = ("off", "dry-run", "live")
SAFE = re.compile(r"[A-Za-z0-9._-]+")
RESUMED = "resumed before it ran"  # a skip reason: the session queues itself again when it ends
# The texts come in as arguments, so that no character in them can break the script
NOTIFY_SCRIPT = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")


class Refused(Exception):
    """The request is unsafe or malformed; nothing was changed."""


class Busy(Exception):
    """Another runner holds the key's lock."""


def on_mac():
    return sys.platform == "darwin"


def require_mac():
    if not on_mac():
        raise Refused("the runner runs on the Mac only")


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def state_dir(name):
    d = STATE / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def entry_name(job, key):
    for part in (job, key):
        if not SAFE.fullmatch(part or ""):
            raise Refused(f"job and key may only use letters, digits, '.', '_' and '-': {part!r}")
    return f"{job}-{key}"


def write_entry(path, entry):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(entry, indent=1) + "\n")
    os.replace(tmp, path)


def read_entry(path):
    return json.loads(path.read_text())


def enqueue(job, key, payload=None, tier=None, delay=0, seen=None):
    """Queue <job>-<key>. Re-queueing a waiting entry replaces its payload; there is never a second copy.

    With a delay, no runner starts it for that many seconds (start_after, epoch seconds). With `seen`, it is skipped
    if the job's seen() gives something else by then: someone went on with the session."""
    require_mac()
    name = entry_name(job, key)
    path = state_dir("queue") / f"{name}.json"
    entry = {"job": job, "key": key, "payload": payload or {}, "tier": tier, "attempts": 0, "enqueued_at": now_iso()}
    if delay:
        entry["start_after"] = time.time() + delay
    if seen is not None:
        entry["seen"] = seen
    write_entry(path, entry)
    return path


def boot_time():
    """When the Mac last booted (epoch seconds), or None when sysctl can't say."""
    try:
        out = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"sec = (\d+)", out)
    return int(m.group(1)) if m else None


def _before_boot(entry, boot):
    try:
        return boot is not None and datetime.fromisoformat(entry["enqueued_at"]).timestamp() < boot
    except (KeyError, TypeError, ValueError):
        return False


def _parks_on_reboot(job):
    try:
        return bool(getattr(load_job(job), "PARK_ON_REBOOT", False))
    except Exception:  # noqa: BLE001 - a missing or broken job is recovered and fails in run(), as before
        return False


def locate(name):
    """(state dir, json path) of an entry, or None."""
    for d in ENTRY_DIRS:
        p = STATE / d / f"{name}.json"
        if p.exists():
            return d, p
    return None


def move(path, dest):
    """Move an entry's JSON, and its .log if any, into another state dir."""
    target = state_dir(dest) / path.name
    log = path.with_suffix(".log")
    if log.exists():
        os.replace(log, target.with_suffix(".log"))
    os.replace(path, target)
    return target


def mode_file(job):
    return STATE / f"{job}-mode"


def read_mode(job):
    """off, dry-run or live; off when the file is missing or unreadable."""
    try:
        mode = mode_file(job).read_text().strip()
    except OSError:
        return "off"
    return mode if mode in MODES else "off"


def set_mode(job, mode):
    if mode not in MODES:
        raise Refused(f"mode must be one of {', '.join(MODES)}")
    entry_name(job, "mode")
    STATE.mkdir(parents=True, exist_ok=True)
    mode_file(job).write_text(mode + "\n")


@contextmanager
def hold(key, timeout=None):
    """The key's exclusive lock. timeout=None blocks, 0 tries once, N polls for N seconds; Busy if not taken."""
    fd = os.open(state_dir("locks") / f"{key}.lock", os.O_RDWR | os.O_CREAT, 0o600)
    deadline = None if timeout is None else time.monotonic() + timeout
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if timeout is None else fcntl.LOCK_NB))
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise Busy(key)
                time.sleep(0.2)
        yield
    finally:
        os.close(fd)


def pending(key):
    """Queued or running entry files for a key, whatever the job."""
    return [p for d in ("queue", "running") for p in (STATE / d).glob(f"*-{key}.json")
            if _key_of(p) == key]


def _key_of(path):
    try:
        return read_entry(path).get("key")
    except (OSError, ValueError):
        return None


def wait(key, timeout):
    """True once nothing for `key` is queued or running and its lock is free; False at timeout."""
    deadline = time.monotonic() + timeout
    while True:
        if not pending(key):
            try:
                with hold(key, timeout=0):
                    return True
            except Busy:
                pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


# --- running a job ---------------------------------------------------------------
#
# A job is runner_jobs/<job>.py with three functions:
#   tier(payload: dict, hint: str | None) -> "skip" or a tier name the job knows (handoff: "line", "full")
#   command(payload: dict, tier: str) -> Command | None   (None: no subprocess; after() does the work)
#   after(result: Result) -> Outcome                       (default_outcome covers a plain claude run)
# and, if its session may be resumed before the run:
#   seen(payload: dict) -> str | None                      (the last thing someone typed there; None: can't tell)


@dataclass
class Command:
    argv: list
    cwd: Path
    timeout: int
    pull_vault: bool = False


@dataclass
class Stream:
    is_error: object  # True / False, or None when the stream has no result line
    denials: int
    usage: dict


@dataclass
class Result:
    entry: dict
    tier: str
    returncode: object
    timed_out: bool
    log: object
    stream: object


@dataclass
class Outcome:
    status: str  # ok | partial | failed | skipped
    record: object = None
    detail: str = ""


def load_job(name):
    path = JOBS_DIR / f"{name}.py"
    if not SAFE.fullmatch(name) or not path.exists():
        raise Refused(f"no such job: {name}")
    spec = importlib.util.spec_from_file_location(f"runner_job_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Writes:
    """The stream's Write/Edit calls and their results, to tell which denied ones a later call made good.

    Anything ambiguous (a reused id, a call or result missing from the stream) is dropped, so the denial counts."""

    def __init__(self):
        self.calls = {}    # tool_use id -> (position, tool, path), or None once the id is reused
        self.results = {}  # tool_use id -> (position, succeeded), or None once the id is reused
        self.pos = 0

    def feed(self, msg):
        message = msg.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            self.pos += 1
            kind = block.get("type")
            if kind == "tool_use" and isinstance(uid := block.get("id"), str):
                given = block.get("input")
                path = given.get("file_path") if isinstance(given, dict) else None
                self.calls[uid] = None if uid in self.calls else (self.pos, block.get("name"), path)
            elif kind == "tool_result" and isinstance(uid := block.get("tool_use_id"), str):
                ok = block.get("is_error") in (None, False)
                self.results[uid] = None if uid in self.results else (self.pos, ok)

    def recovered(self, denial):
        """True when a Write/Edit made after this denied Write/Edit was refused succeeded on the same path."""
        if not isinstance(denial, dict):
            return False
        tool, uid, given = denial.get("tool_name"), denial.get("tool_use_id"), denial.get("tool_input")
        path = given.get("file_path") if isinstance(given, dict) else None
        if tool not in ("Write", "Edit") or not isinstance(uid, str):
            return False
        if not isinstance(path, str) or not os.path.isabs(path):  # a relative path may name another file by then
            return False
        call, refusal = self.calls.get(uid), self.results.get(uid)
        if not call or not refusal or call[1:] != (tool, path) or refusal[1]:
            return False
        return any(c and c[0] > refusal[0] and c[1] in ("Write", "Edit") and c[2] == path
                   and (r := self.results.get(other)) and r[1] and r[0] > c[0]
                   for other, c in self.calls.items())


def parse_stream(log):
    """The stream-json result line's error flag, denied tool count and usage. Never raises.

    A denied Write/Edit that a later Write/Edit to the same path made good is not counted; every other denial is."""
    result, writes = None, _Writes()
    try:
        with open(log, errors="replace") as f:
            for line in f:
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") == "result":
                    result = msg
                elif msg.get("type") in ("assistant", "user"):
                    writes.feed(msg)
    except OSError:
        pass
    if result is None:
        return Stream(None, 0, {})
    failed = bool(result.get("is_error")) or result.get("subtype", "success") != "success"  # e.g. error_max_turns
    denied = result.get("permission_denials") or []
    denied = denied if isinstance(denied, list) else [denied]
    return Stream(failed, sum(not writes.recovered(d) for d in denied), result.get("usage") or {})


def default_outcome(result):
    stream = result.stream
    if result.timed_out or stream is None or stream.is_error is not False:
        return Outcome("failed", detail="timed out" if result.timed_out else "no successful result in the stream")
    if stream.denials:
        return Outcome("partial", detail=f"{stream.denials} tool use(s) denied")
    return Outcome("ok")


def child_env(job):
    # BOB_RUNNER tells the SessionEnd hook that this is no new session. bin/ is for `vault-commit`.
    return {**os.environ, "BOB_RUNNER": "1", "BOB_RUNNER_JOB": job,
            "PATH": f"{ROOT / 'bin'}:{os.environ.get('PATH', '')}"}


def pull_vault():
    """Bring the vault up to date before a job that reads it (SessionStart hooks don't fire on --resume)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import vault_sync
    try:
        vault_sync.pull(Path(os.environ.get("BOB_RUNNER_VAULT") or ROOT / "vault"))
    except Exception:
        pass  # offline or blocked: the job still runs on the checkout as it is


def run_command(cmd, entry, tier, log):
    if cmd is None:
        return Result(entry, tier, None, False, None, None)
    if cmd.pull_vault:
        pull_vault()
    timed_out, code = False, None
    with open(log, "w") as out:
        # Own process group, so a timeout can stop claude's children too (git, MCP servers) and not the runner
        proc = subprocess.Popen(cmd.argv, cwd=cmd.cwd, env=child_env(entry["job"]),
                                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True)
        try:
            code = proc.wait(timeout=cmd.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_group(proc)
    return Result(entry, tier, code, timed_out, log, parse_stream(log))


def kill_group(proc):
    """SIGTERM the child's whole process group, then SIGKILL whatever is left after a grace period."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        proc.wait(timeout=KILL_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)  # children that outlived the leader or ignored SIGTERM
    except (ProcessLookupError, PermissionError):  # macOS: EPERM once only zombies are left
        pass
    proc.wait()


def notify(title, message):
    """A macOS notification. Never raises; one that macOS refused is written to runner-errors.log."""
    argv = ["osascript", *(a for line in NOTIFY_SCRIPT for a in ("-e", line)), title, message]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=10)
        problem = f"exit {r.returncode}: {(r.stderr or '').strip()}" if r.returncode else None
    except (OSError, subprocess.SubprocessError) as err:
        problem = f"{type(err).__name__}: {err}"
    if problem:
        try:
            STATE.mkdir(parents=True, exist_ok=True)
            with open(STATE / "runner-errors.log", "a") as log:
                log.write(f"{now_iso()} notification not shown ({problem}): {message}\n")
        except OSError:
            pass


def finish(path, entry, outcome, stream):
    name = path.stem
    entry.update(outcome=outcome.status, detail=outcome.detail, record=outcome.record,
                 usage=stream.usage if stream else {}, finished_at=now_iso())
    write_entry(path, entry)
    dest = "failed" if outcome.status == "failed" else "done"
    other = STATE / ("done" if dest == "failed" else "failed") / path.name
    for stale in (other, other.with_suffix(".log")):  # an older outcome of the same entry
        stale.unlink(missing_ok=True)
    final = move(path, dest)
    if outcome.status in ("partial", "failed"):
        notify("Bob runner", f"{name}: {outcome.status} — bob_runner.py retry {name}")
    return final


def execute(path):
    """Run one entry already in running/ whose key lock this process holds. Returns the final entry.

    The entry always leaves running/: a job that raises fails it, with a notification.
    """
    entry = read_entry(path)
    entry.setdefault("attempts", 0)
    if entry["attempts"] >= MAX_ATTEMPTS:  # its runner died on the last attempt
        return read_entry(finish(path, entry, Outcome("failed", detail="runner died twice"), None))
    try:
        return _execute(path, entry)
    except Exception as err:  # noqa: BLE001 - a broken job must not strand the entry or later runs
        return read_entry(finish(path, entry, Outcome("failed", detail=f"{type(err).__name__}: {err}"), None))


def _resumed(job, entry):
    """Whether someone typed in the session after it was queued. False when there is nothing to compare."""
    stored, seen = entry.get("seen"), getattr(job, "seen", None)
    now = seen(entry["payload"]) if stored is not None and seen else None
    return now is not None and now != stored


def _execute(path, entry):
    job = load_job(entry["job"])
    payload = entry["payload"]
    tier = job.tier(payload, entry.get("tier"))
    outcome, stream = Outcome("skipped"), None
    while tier != "skip":
        if _resumed(job, entry):  # it may be open right now, and two processes must not work on one session
            outcome = Outcome("skipped", detail=RESUMED)
            break
        entry.update(attempts=entry["attempts"] + 1, tier=tier, started_at=now_iso())
        write_entry(path, entry)
        result = run_command(job.command(payload, tier), entry, tier, path.with_suffix(".log"))
        outcome, stream = job.after(result), result.stream
        if outcome.status != "failed" or entry["attempts"] >= MAX_ATTEMPTS:
            break
    entry["tier"] = tier
    return read_entry(finish(path, entry, outcome, stream))


def recover(now=None, boot=None, start=True):
    """Start a detached run for each orphan: a running/ entry whose runner died (lock free), or a queue/
    entry no runner picked up within STALE_QUEUE_SECONDS of when it was due. Returns the names started.

    An orphan queued before the Mac last booted was cut off by a shutdown. When its job sets
    PARK_ON_REBOOT it is finished as parked instead, so the user can resume the session. With start=False
    that is all it does: the session start hook calls it to name what was cut off, and starts nothing."""
    now = now or time.time()
    boot = boot_time() if boot is None else boot
    orphans = []
    for where in ("running", "queue"):
        for path in sorted((STATE / where).glob("*.json")) if (STATE / where).exists() else []:
            key = _key_of(path)
            try:
                if key is None:
                    continue
                waiting = read_entry(path)
                if where == "queue" and not _before_boot(waiting, boot):
                    due = max(path.stat().st_mtime, waiting.get("start_after") or 0)
                    if now - due < STALE_QUEUE_SECONDS:
                        continue
                with hold(key, timeout=0):
                    if path.exists():
                        entry = read_entry(path)
                        if _before_boot(entry, boot) and _parks_on_reboot(entry.get("job")):
                            finish(path, entry, Outcome("parked", detail="the Mac shut down before it ran"), None)
                            continue
                        if not start:
                            continue
                        if where == "running":
                            move(path, "queue")  # run() takes it from there; attempts carry over
                        orphans.append(path.stem)
            except (Busy, OSError, ValueError):
                continue
    for name in orphans:
        spawn(name)
    return orphans


def run(name):
    """Recover orphans, then run this entry under its key's lock. Returns the entry as it ends up."""
    require_mac()
    _wait_until_due(name)
    recover()
    found = locate(name)
    key = _key_of(found[1]) if found else None
    if key is None:
        raise Refused(f"no such entry: {name}")
    with hold(key):
        where, path = locate(name) or (None, found[1])
        if where == "queue":
            result = execute(move(path, "running"))
        else:
            result = read_entry(path) if path.exists() else {}  # another runner took it
    prune()
    return result


def _wait_until_due(name):
    """Sleep until a queued entry's start_after (a shutdown meanwhile kills the runner before it writes anything)."""
    found = locate(name)
    if not found or found[0] != "queue":
        return
    try:
        wait_for = (read_entry(found[1]).get("start_after") or 0) - time.time()
    except (OSError, ValueError):
        return
    if wait_for > 0:
        time.sleep(wait_for)


def prune(now=None, days=KEEP_DAYS):
    """Delete done/ and failed/ files older than `days`. Returns the paths deleted."""
    cutoff = (now or time.time()) - days * 86400
    gone = []
    for d in ("done", "failed"):
        for f in sorted((STATE / d).glob("*")) if (STATE / d).exists() else []:
            if f.stat().st_mtime < cutoff:
                f.unlink()
                gone.append(f)
    return gone


JOURNAL_SESSION = re.compile(r"^\*\*Session:\*\*\s*`([0-9A-Za-z-]+)`", re.M)


def missed_handoffs(time_log, journal, now=None, state=None, minutes=MISSED_AFTER_MINUTES):
    """[(sid8, date)] for sessions in today's and yesterday's time log that ended over `minutes` ago with no
    handoff-<sid8>* entry in any state (a skip entry counts) and no journal entry file or `**Session:**` line.

    A detector only: nothing is requeued. Runner children never reach the time log, and headless sessions get a
    skip entry from the tier rule, so neither shows up here."""
    now = now or datetime.now().astimezone()
    days = [(now - timedelta(days=n)).strftime("%Y-%m-%d") for n in (1, 0)]
    ended = {}
    for day in days:
        try:
            lines = (Path(time_log) / f"{day}.jsonl").read_text().splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                rec = json.loads(line)
                sid, end = rec["session_id"][:8], datetime.fromisoformat(rec["end"].replace("Z", "+00:00"))
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if now - end >= timedelta(minutes=minutes):
                ended.setdefault(sid, day)
            else:
                ended[sid] = None  # resumed and ended again just now: not yet due
    ended = {s: d for s, d in ended.items() if d}
    if not ended:
        return []
    state = Path(state or STATE)
    entries = {p.name[len("handoff-"):][:8] for where in ENTRY_DIRS if (state / where).is_dir()
               for p in (state / where).glob("handoff-*.json")}
    journaled = set()
    for day in days:
        try:
            journaled |= {m[:8] for m in JOURNAL_SESSION.findall((Path(journal) / f"{day}.md").read_text())}
        except OSError:
            pass
        journaled |= {f.stem.partition("-")[2] for f in (Path(journal) / day).glob("*-*.md")}  # entry files
    return sorted(((s, d) for s, d in ended.items() if s not in entries and s not in journaled),
                  key=lambda sd: (sd[1], sd[0]))


# --- CLI-level operations -----------------------------------------------------------

def spawn(name):
    """Start `run NAME` detached: its own session, no tty, so closing the terminal doesn't stop it."""
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "runner-errors.log", "a") as err:  # the only trace of a runner that dies outside finish()
        return subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "run", name],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                                start_new_session=True).pid


def retry(name):
    """Queue a failed, partial or parked entry again, with fresh attempts, and start it."""
    require_mac()
    found = locate(name)
    entry = read_entry(found[1]) if found else {}
    if not found or not (found[0] == "failed" or entry.get("outcome") in ("partial", "parked")):
        raise Refused(f"only a failed, partial or parked entry can be retried: {name}")
    for k in ("outcome", "detail", "record", "usage", "started_at", "finished_at", "start_after", "seen"):
        entry.pop(k, None)
    entry["attempts"] = 0
    entry["enqueued_at"] = now_iso()  # queued before a reboot, recover() would park it again
    write_entry(found[1], entry)
    path = move(found[1], "queue")
    spawn(name)
    return path


def skip(job, key, reason):
    """Record that <job>-<key> needs no run: a finished entry with outcome skipped, replacing a failed one."""
    require_mac()
    name = entry_name(job, key)
    found = locate(name)
    if found and found[0] in ("queue", "running"):
        raise Refused(f"{name} is {found[0]}; skip it once it finishes")
    entry = {"job": job, "key": key, "payload": {}, "tier": "skip", "attempts": 0,
             "outcome": "skipped", "detail": reason, "finished_at": now_iso()}
    path = state_dir("done") / f"{name}.json"
    write_entry(path, entry)
    if found and found[1] != path:
        found[1].unlink()
        found[1].with_suffix(".log").unlink(missing_ok=True)
    return path


def _finished(entry):
    try:
        return datetime.fromisoformat(entry["finished_at"])
    except (KeyError, TypeError, ValueError):
        return None


def _median(values):
    return round(statistics.median(values)) if values else None


def status(now=None):
    """Queued, running and failed entries; what needs attention; the last 7 days' outcomes, why the skipped
    runs were skipped, and the tokens of full runs.

    skip_reasons counts each skip reason, "tier rule: " stripped. after-record-no-tools means the session had
    already recorded a handoff (someone typed /handoff) and did no work after it: not proof that nobody did."""
    now = now or datetime.now().astimezone()
    names = {d: sorted(p.stem for p in (STATE / d).glob("*.json")) if (STATE / d).exists() else []
             for d in ENTRY_DIRS}
    finished = []
    for d in ("done", "failed"):
        for name in names[d]:
            try:
                finished.append((name, read_entry(STATE / d / f"{name}.json")))
            except (OSError, ValueError):
                continue
    attention = sorted(({"name": n, "outcome": e.get("outcome"), "detail": e.get("detail", ""),
                         "finished_at": e.get("finished_at")}
                        for n, e in finished if e.get("outcome") in ATTENTION),
                       key=lambda a: a["finished_at"] or "", reverse=True)
    week = [e for _, e in finished if (t := _finished(e)) and now - t <= timedelta(days=STATUS_DAYS)]
    full = [e["usage"] for e in week if e.get("tier") == "full" and e.get("usage")]
    return {
        "queued": names["queue"], "running": names["running"], "failed": names["failed"],
        "attention": attention,
        "week": {o: sum(e.get("outcome") == o for e in week) for o in OUTCOMES},
        "skip_reasons": dict(Counter((e.get("detail") or "").removeprefix("tier rule: ") or "unknown"
                                     for e in week if e.get("outcome") == "skipped")),
        "full_runs": {
            "count": len(full),
            "median_input_tokens": _median([u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                                            + u.get("cache_read_input_tokens", 0) for u in full]),
            "median_cache_read": _median([u.get("cache_read_input_tokens", 0) for u in full]),
        },
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Bob's headless job runner")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("enqueue", help="queue <job>-<key>")
    e.add_argument("job")
    e.add_argument("key")
    e.add_argument("--tier")
    e.add_argument("--payload", default="{}", help="JSON object")
    e.add_argument("--start", action="store_true", help="start a detached run right away")
    r = sub.add_parser("run", help="run one queued entry (normally started detached)")
    r.add_argument("name")
    sub.add_parser("status", help="queue state and the last 7 days")
    t = sub.add_parser("retry", help="re-run a failed, partial or parked entry")
    t.add_argument("name")
    k = sub.add_parser("skip", help="record that <job>-<key> needs no run, with the reason")
    k.add_argument("job")
    k.add_argument("key")
    k.add_argument("--reason", required=True)
    w = sub.add_parser("wait", help="block until nothing is queued or running for KEY")
    w.add_argument("key")
    w.add_argument("--timeout", type=float, required=True)
    m = sub.add_parser("mode", help="show or set a job's mode")
    m.add_argument("job")
    m.add_argument("mode", nargs="?", choices=MODES)
    a = ap.parse_args(argv)
    code = 0
    try:
        if a.cmd == "enqueue":
            try:
                payload = json.loads(a.payload)
            except json.JSONDecodeError as err:
                raise Refused(f"--payload is not JSON: {err}")
            if not isinstance(payload, dict):
                raise Refused("--payload must be a JSON object")
            name = enqueue(a.job, a.key, payload, a.tier).stem
            res = {"status": "queued", "entry": name}
            if a.start:
                res["pid"] = spawn(name)
        elif a.cmd == "run":
            signal.signal(signal.SIGHUP, signal.SIG_IGN)
            res = run(a.name)
        elif a.cmd == "status":
            res = status()
        elif a.cmd == "retry":
            res = {"status": "queued", "entry": retry(a.name).stem}
        elif a.cmd == "skip":
            res = {"status": "skipped", "entry": skip(a.job, a.key, a.reason).stem}
        elif a.cmd == "wait":
            clear = wait(a.key, a.timeout)
            res, code = {"status": "clear" if clear else "timeout"}, 0 if clear else 1
        else:
            if a.mode:
                set_mode(a.job, a.mode)
            res = {"job": a.job, "mode": read_mode(a.job)}
    except Refused as err:
        res, code = {"status": "refused", "detail": str(err)}, 2
    except Exception as err:  # noqa: BLE001 - one JSON line, never a traceback, for the hook and preflight
        res, code = {"status": "error", "detail": f"{type(err).__name__}: {err}"}, 1
    print(json.dumps(res))
    return code


if __name__ == "__main__":
    sys.modules.setdefault("bob_runner", sys.modules[__name__])  # jobs `import bob_runner` get this module
    sys.exit(main())
