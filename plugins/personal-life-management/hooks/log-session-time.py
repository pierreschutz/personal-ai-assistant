#!/usr/bin/env python3
"""SessionEnd hook: log the session's start and end, then hand it to the runner or write a short journal entry.

Which of the two depends on the handoff mode (`bob_runner.py mode handoff`):
  live      queue a handoff for this session and start the runner, detached
  dry-run   only write down what `live` would have done, and a short journal entry
  off       a short journal entry, written by a small model (the default, and the only one off the Mac)

Sessions log to .local/time-log/<day>.jsonl, where the next session start looks for one that ended without a handoff.
Does nothing in a project without a vault/ folder. Guide: docs/handoffs.md
"""

import json
import re
import os
import sys
from datetime import datetime
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from project_root import project_root  # noqa: E402

# Claude Code sets CLAUDE_PROJECT_DIR for hooks. In a linked git worktree, this is its main checkout
REPO = project_root(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())

# Part of a folder or branch name → project name, for the log. Add yours.
PROJECT_PATHS = {
    "trip-app": "trip-app",
}
TICKET = re.compile(r"\bPS-(\d+)\b")

DATA_DIR = REPO / ".local" / "time-log"
VAULT_DIR = REPO / "vault"

try:
    import vault_sync  # noqa: E402  (scripts/vault_sync.py)
except Exception:
    # Must never take the vault-independent JSONL time logging down with it.
    vault_sync = None

# The summary helpers, the handoff job and the runner ship with this hook, so import them from this
# checkout. Separately: the short journal entry must survive a broken runner or job module.
try:
    from session_summary import extract_transcript_text, generate_summary  # noqa: E402
except Exception:
    extract_transcript_text = generate_summary = None
sys.path.insert(0, str(SCRIPTS / "runner_jobs"))
try:
    import handoff  # noqa: E402  (scripts/runner_jobs/handoff.py)
    import bob_runner  # noqa: E402
except Exception:
    handoff = bob_runner = None

# Seconds the runner waits before a handoff starts: a shutdown kills it first, so it writes nothing,
# and at next boot recover() parks the entry for the user to resume (bob_runner.py PARK_ON_REBOOT)
HANDOFF_DELAY = 60

# Tools that indicate substantive code work
CODE_TOOLS = {"Write", "Edit", "Bash"}


def is_substantive(parsed):
    """Check if session is substantive enough for a journal entry."""
    if parsed["messages"] <= 3:
        return False
    used_code_tools = bool(CODE_TOOLS & set(parsed["tools"]))
    long_session = parsed["duration_min"] > 5
    return used_code_tools or long_session


def write_journal_entry(date_str, session_id, summary, start_dt):
    """Write this session's journal entry file (one per session). Returns its vault-relative path."""
    time_str = start_dt.strftime("%H:%M")
    first_sentence = summary.split(". ")[0].rstrip(".")
    if len(first_sentence) > 80:
        first_sentence = first_sentence[:77] + "..."
    entry = (
        f"\n### {time_str} — {first_sentence}\n"
        f"**Session:** `{session_id}`\n"
        f"{summary}\n"
    )
    path = vault_sync.write_journal_entry(VAULT_DIR, date_str, session_id, entry, time_str)
    return str(Path(path).relative_to(VAULT_DIR))


def auto_commit_vault(date_str, rel_path):
    """Commit and push only this journal file. Never raises: a hook must not break session end."""
    if vault_sync is None:
        return
    try:
        vault_sync.commit(VAULT_DIR, f"docs: journal session entry {date_str}", [rel_path])
    except Exception:
        pass


def handoff_mode():
    """off, dry-run or live; off when the runner can't be imported, or can't run here (it needs a Mac)."""
    try:
        return bob_runner.read_mode("handoff") if bob_runner.on_mac() else "off"
    except Exception:
        return "off"


def log_tier(session_id, transcript_path, end_reason=None):
    """Dry run: record the tier the live hook would have picked, and why the session ended."""
    tier, reason = handoff.pick_tier(transcript_path)
    line = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "session": session_id,
            "tier": tier, "reason": reason, "end_reason": end_reason}
    bob_runner.STATE.mkdir(parents=True, exist_ok=True)
    with open(bob_runner.STATE / "dry-run.jsonl", "a") as f:
        f.write(json.dumps(line) + "\n")


def queue_handoff(hook_input, start_dt, date_str):
    """Live: queue this session's capture and start a detached runner, unless its tier is skip."""
    session_id, transcript_path = hook_input.get("session_id"), hook_input["transcript_path"]
    if not session_id:  # bob_runner refuses an empty key: record why, then refuse so main() writes the journal line
        line = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "session": session_id or "",
                "tier": None, "reason": "no session id", "end_reason": hook_input.get("reason")}
        bob_runner.STATE.mkdir(parents=True, exist_ok=True)
        with open(bob_runner.STATE / "dry-run.jsonl", "a") as f:
            f.write(json.dumps(line) + "\n")
        raise bob_runner.Refused("no session id")
    tier, reason = handoff.pick_tier(transcript_path)
    if tier == "skip":
        try:  # `bob_runner.py status` counts the reason, and the next session start doesn't report a miss
            bob_runner.skip("handoff", session_id, f"tier rule: {reason}")
        except Exception:
            pass
        return
    payload = {"transcript": transcript_path, "session_id": session_id, "cwd": hook_input.get("cwd", ""),
               "start": start_dt.isoformat(timespec="seconds"), "date": date_str,
               "end_reason": hook_input.get("reason")}  # clear, logout, prompt_input_exit, other...
    bob_runner.spawn(bob_runner.enqueue("handoff", session_id, payload, tier, delay=HANDOFF_DELAY,
                                        seen=handoff.seen(payload)).stem)


def first_start(transcript_path):
    """The transcript's first timestamp as local time, or now when it has none."""
    try:
        with open(transcript_path) as f:
            for line in f:
                try:
                    ts = json.loads(line).get("timestamp")
                except (json.JSONDecodeError, AttributeError):
                    continue
                if ts:
                    return local_start(ts)
    except OSError:
        pass
    return datetime.now().astimezone()


def runner_only(hook_input, transcript_path):
    """The runner path for a session parse_transcript drops: queue it (live) or log its tier (dry-run)."""
    mode = handoff_mode()
    try:
        if mode == "live":
            start_dt = first_start(transcript_path)
            queue_handoff(hook_input, start_dt, start_dt.strftime("%Y-%m-%d"))
        elif mode == "dry-run":
            log_tier(hook_input.get("session_id", "unknown"), transcript_path, hook_input.get("reason"))
    except Exception:
        pass


def journal_sid(session_id, transcript_path):
    """8 alphanumerics for the journal entry's file name, which readers match as `HHMM-<8>.md`: the
    session id, else the transcript's (its file is `<session uuid>.jsonl`), else `nosessid`."""
    for cand in (session_id or "", Path(transcript_path).stem):
        if re.fullmatch(r"[0-9A-Za-z]{8}", cand[:8]):
            return cand[:8]
    return "nosessid"


def journal_line(transcript_path, result, date_str, start_dt):
    """A short journal entry for substantive sessions (modes off and dry-run)."""
    if generate_summary is None or not is_substantive(result):
        return
    try:
        if vault_sync.has_journal_entry(VAULT_DIR, date_str, result["session_id"]):
            return  # never replace a manual handoff's richer entry
    except Exception:
        pass
    transcript_text = extract_transcript_text(transcript_path)
    if transcript_text:
        summary = generate_summary(transcript_text)
        if summary:
            rel_path = write_journal_entry(date_str, result["session_id"], summary, start_dt)
            auto_commit_vault(date_str, rel_path)


def detached(fn, *args):
    """Run fn(*args) in a detached child and return at once.

    Claude Code gives a SessionEnd hook 1.5 s unless it sets a timeout. Reading a long
    transcript or asking for a summary takes longer, so inline work would be killed."""
    sys.stdout.flush()
    if os.fork():
        return
    try:
        os.setsid()
        devnull = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(devnull, fd)
        fn(*args)
    except Exception:
        pass
    finally:
        os._exit(0)


def detect_project(cwd, git_branch):
    """Detect project from working directory or git branch."""
    combined = f"{cwd} {git_branch}"
    for path_fragment, project_name in PROJECT_PATHS.items():
        if path_fragment in combined:
            return project_name
    return "general"


def parse_transcript(transcript_path):
    """Parse a session transcript and extract time/activity data."""
    path = Path(transcript_path)
    if not path.exists():
        return None

    first_ts = None
    last_ts = None
    first_user_msg = None
    user_msg_count = 0
    tools_used = set()
    projects_seen = set()
    tickets = set()

    with open(path, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            ts = entry.get("timestamp")
            if ts:
                if first_ts is None:
                    first_ts = ts
                last_ts = ts

            # Detect project from cwd/branch on each entry
            cwd = entry.get("cwd", "")
            branch = entry.get("gitBranch", "")
            if cwd or branch:
                proj = detect_project(cwd, branch)
                if proj != "general":
                    projects_seen.add(proj)

            # Count user messages and capture first one
            if entry.get("type") == "user":
                msg = entry.get("message", {})
                if msg.get("role") == "user":
                    content = msg.get("content", "")
                    text = ""
                    if isinstance(content, str):
                        text = content.strip()
                    elif isinstance(content, list):
                        for block in content:
                            if isinstance(block, dict) and block.get("type") == "text":
                                text = block.get("text", "").strip()
                                if text:
                                    break
                    if text and len(text) > 5 and "[Request interrupted" not in text:
                        if not text.startswith("<"):
                            tickets.update(f"PS-{n}" for n in TICKET.findall(text))
                        user_msg_count += 1
                        if first_user_msg is None:
                            first_user_msg = text[:100]

            # Track tools used from assistant messages
            if entry.get("type") == "assistant":
                msg = entry.get("message", {})
                content = msg.get("content", [])
                if isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            tools_used.add(block.get("name", "unknown"))

    if not first_ts or not last_ts:
        return None

    # Parse timestamps and compute duration
    try:
        start = datetime.fromisoformat(first_ts.replace("Z", "+00:00"))
        end = datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
        duration_min = round((end - start).total_seconds() / 60, 1)
    except (ValueError, TypeError):
        return None

    # Skip very short sessions (< 1 minute)
    if duration_min < 1:
        return None

    # The first alphabetically, if the session touched several
    project = min(projects_seen, default="general")

    return {
        "start": first_ts,
        "end": last_ts,
        "duration_min": duration_min,
        "project": project,
        "summary": first_user_msg or "(no user messages)",
        "messages": user_msg_count,
        "tools": sorted(tools_used),
        "tickets": sorted(tickets, key=lambda t: int(t[3:]))[:10],
    }


def local_start(ts):
    """Transcript timestamps are UTC ('...Z'); convert to the machine's local time."""
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
    except (ValueError, TypeError, AttributeError):
        return datetime.now().astimezone()


def main():
    if os.environ.get("BOB_RUNNER") == "1":
        return  # a runner child: the session it captures already logged its time
    if not VAULT_DIR.is_dir():
        return
    # Read hook input from stdin
    try:
        hook_input = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, EOFError):
        return

    if not hook_input.get("transcript_path"):
        return
    # Before anything that reads the transcript: a long one takes more than the 1.5 s this hook gets.
    try:
        detached(end_of_session, hook_input)
    except OSError:  # no process to spare
        end_of_session(hook_input)


def end_of_session(hook_input):
    """Everything the hook does with a finished session, in the detached child."""
    session_id, transcript_path = hook_input.get("session_id", "unknown"), hook_input["transcript_path"]
    result = parse_transcript(transcript_path)
    if not result:
        # Under a minute (or unreadable): no time log or journal line, but the runner still sees it,
        # since a quick "make a ticket" session can still change something
        runner_only(hook_input, transcript_path)
        return

    result["session_id"] = journal_sid(session_id, transcript_path)

    # Date the log and journal by the session's local start, not the transcript's UTC stamp
    start_dt = local_start(result["start"])
    date_str = start_dt.strftime("%Y-%m-%d")

    # Ensure data directory exists
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # Append to daily log
    log_file = DATA_DIR / f"{date_str}.jsonl"
    with open(log_file, "a") as f:
        f.write(json.dumps(result, separators=(",", ":")) + "\n")

    # A short journal entry, unless the runner takes the session
    mode = handoff_mode()
    if mode == "live":
        try:
            queue_handoff({**hook_input, "session_id": session_id}, start_dt, date_str)
            return  # queued, or skipped by the tier rule: either way no short entry from here
        except Exception:
            pass  # queuing failed: fall back to the short journal entry
    if mode == "dry-run":
        try:
            log_tier(session_id, transcript_path, hook_input.get("reason"))
        except Exception:
            pass
    try:
        journal_line(transcript_path, result, date_str, start_dt)
    except Exception:
        pass  # Never break existing time-logging behavior


if __name__ == "__main__":
    main()
