#!/usr/bin/env python3
"""SessionStart hook: pull the vault, then tell Bob in a few lines what the last sessions left.

Written instructions ("read the latest handoff, check what is stale") get missed. A hook runs every time, so this one
does the checks and prints the result into the session. Bob still reads the files it names when they matter:

  - what isn't set up: no vault, no remote for it, no Linear key, no automatic handoffs
  - the vault pull, only when there is something to act on (conflict, offline, parked agent branches)
  - the table of stale notes in planning/current-state.md, rewritten when out of date. The hook never commits
  - live notes past their refresh date (the scanner is vault_freshness.py)
  - uncommitted and unpushed vault changes
  - candidate tickets a handoff couldn't ask about (open_items.py), so the session asks once
  - automatic handoffs that failed or were cut off, prompts they wrote, and sessions that ended without one
  - the two newest handoffs and today's journal, as paths

A check that breaks is left out: nothing here may stop a session from starting. Keep the output short, since it
stays in the session's context. Guide: docs/handoffs.md

Run it by hand:  session-preflight.py --project DIR < /dev/null
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

if sys.version_info < (3, 10):  # before the imports and annotations below, which an older Python can't read
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext":
          "Preflight didn't run: it needs Python 3.10 or newer, and python3 is %d.%d.%d. Tell Alex once "
          "(docs/handoffs.md)." % tuple(sys.version_info[:3])}}))
    sys.exit(0)

ROOT = Path(__file__).resolve().parents[3]  # plugins/personal-life-management/hooks/ → the clone
sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "scripts"), str(ROOT / "scripts")]
from project_root import project_root  # noqa: E402
from vault_freshness import refresh, scan  # noqa: E402
import open_items  # noqa: E402

MAX_STALE = 8
MAX_CANDIDATES = 5
CANDIDATE_CHARS = 100
CANDIDATE_DAYS = 14
MAX_RUNNER = 3
ATTENTION_DAYS = 7  # bob_runner status window
PROMPT_HOURS = 24
PROMPT_TICKET = re.compile(r"^tasks/(PS-\d+)\.prompt\.md$")
PULL_TIMEOUT = 30  # seconds, then the pull is stopped and the other checks run
KILL_GRACE = 5
RUN_HANDOFF = "run /handoff before closing"


def on_mac() -> bool:
    return sys.platform == "darwin"


def own_repo(vault: Path) -> bool:
    """False for a plain folder, also inside another repo, where git would answer for that repo."""
    top = git_out(vault, "rev-parse", "--show-toplevel")
    return top is not None and os.path.samefile(top.strip(), vault)


def vault_gap(vault: Path) -> str | None:
    """Why the vault can't be pulled, or None."""
    if not own_repo(vault):
        return "vault/ is not a git repo of its own, so notes can't be committed or pulled (docs/memory.md)"
    git_dir = Path((git_out(vault, "rev-parse", "--absolute-git-dir") or "").strip())
    if (git_dir / "rebase-merge").is_dir() or (git_dir / "rebase-apply").is_dir():  # git then knows no upstream either
        return "a rebase is open in vault/, so notes can't be committed or pulled until you finish or abort it"
    if git_out(vault, "rev-parse", "@{u}") is None:
        return "vault/ has no remote branch, so notes are committed but not pushed or pulled (docs/memory.md)"
    return None


def handoff_gap(project: Path) -> str | None:
    """Why sessions end without an automatic handoff, or None. Mode `off` was chosen, so runner_lines reports it."""
    scripts = project / "scripts"
    if not (scripts / "bob_runner.py").is_file() or not (scripts / "runner_jobs" / "handoff.py").is_file():
        return f"no runner (scripts/bob_runner.py), so no automatic handoffs: {RUN_HANDOFF}"
    if not on_mac():
        return f"automatic handoffs run on a Mac only: {RUN_HANDOFF}"
    if not (project / ".local" / "runner" / "handoff-mode").is_file():
        return f"automatic handoffs were never switched on (bob_runner.py mode handoff live): {RUN_HANDOFF}"
    return None


def missing_line(project: Path) -> str | None:
    """Everything that isn't set up, in one line, so a part that is absent never looks like a part with no news."""
    vault = project / "vault"
    gaps = []
    for check in (lambda: vault_gap(vault),
                  lambda: None if os.environ.get("LINEAR_API_KEY") else "no LINEAR_API_KEY, so scripts can't look up tickets",
                  lambda: handoff_gap(project)):
        try:
            gap = check()
        except Exception:
            gap = None
        if gap:
            gaps.append(gap)
    return f"Not set up: {'; '.join(gaps)}." if gaps else None


def stale_line(vault: Path, today: date) -> str | None:
    stale = [f for f in scan(vault, today) if f.stale]
    if not stale:
        return None
    names = [f"{f.path[:-3]} (due {f.due:%m-%d})" for f in stale[:MAX_STALE]]
    more = f", +{len(stale) - MAX_STALE} more" if len(stale) > MAX_STALE else ""
    return (
        f"Stale live files ({len(stale)}): {', '.join(names)}{more}. "
        "Flag staleness before citing one; full table in vault/planning/current-state.md."
    )


def freshness_line(vault: Path, today: date) -> str | None:
    """Regenerate the current-state freshness table so it can't drift between manual runs."""
    if not refresh(vault, today):
        return None
    return "Freshness table refreshed: planning/current-state.md — commit it."


def git_out(vault: Path, *args) -> str | None:
    r = subprocess.run(["git", "-C", str(vault), *args], capture_output=True, text=True, timeout=5)
    return r.stdout if r.returncode == 0 else None


def vault_line(vault: Path) -> str | None:
    status = git_out(vault, "status", "--porcelain")
    if status is None:
        return None
    dirty = len([l for l in status.splitlines() if l.strip()])
    ahead = git_out(vault, "rev-list", "--count", "@{u}..HEAD")
    unpushed = int(ahead.strip()) if ahead and ahead.strip().isdigit() else 0
    parts = [f"{dirty} uncommitted"] if dirty else []
    if unpushed:
        parts.append(f"{unpushed} unpushed")
    return f"Vault: {', '.join(parts)}." if parts else None


def pointers_line(project: Path, vault: Path, today: date) -> str:
    handoff_dir = vault / "session-handoffs"
    handoffs = []
    if handoff_dir.is_dir():
        # By filename date: striking an item in an old handoff must not make it "latest"
        files = sorted((p for p in handoff_dir.glob("*.md") if p.is_file()),
                       key=lambda p: (p.name[0].isdigit(), p.name), reverse=True)
        handoffs = [p.relative_to(project).as_posix() for p in files[:2]]
    journal_dir = vault / "notes" / "journal"
    day = f"{today:%Y-%m-%d}"
    found = next((p for p in (journal_dir / day, journal_dir / f"{day}.md") if p.exists()), None)
    journal_txt = (found.relative_to(project).as_posix() + ("/" if found.is_dir() else "")
                   if found else "no journal yet today")
    return f"Latest handoffs: {', '.join(handoffs) or 'none'}. Journal: {journal_txt}."


def candidates_line(vault: Path, today: date) -> str | None:
    """Tickets a handoff proposed but couldn't create without Alex's yes: ask once, then strike them.

    Without the key the hook can't tell whether Linear is connected (the connector needs none), so the line says both."""
    items = open_items.gather(vault, today, CANDIDATE_DAYS)
    if not items:
        return None
    shown = "; ".join(f"{i.text if len(i.text) <= CANDIDATE_CHARS else i.text[:CANDIDATE_CHARS - 1] + '…'} [{i.ref}]"
                      for i in items[:MAX_CANDIDATES])
    more = f", +{len(items) - MAX_CANDIDATES} more (open_items.py list)" if len(items) > MAX_CANDIDATES else ""
    unlisted = "" if os.environ.get("LINEAR_API_KEY") else (
        ' (no Linear tools: add the approved ones under "Tasks without a ticket" in vault/planning/current-focus.md)')
    return (f"Candidate tickets ({len(items)}) from handoffs: {shown}{more}. After the opening request, ask Alex once "
            f"which to create{unlisted}, then strike every one asked, answered or not: {open_items.CLOSE_HINT}, "
            "and commit the changed notes with bin/vault-commit.")


def _runner_entries(state: Path, where: str):
    for path in sorted((state / where).glob("*.json")) if (state / where).is_dir() else []:
        try:
            entry = json.loads(path.read_text())
            finished = datetime.fromisoformat(entry["finished_at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        yield path.stem, entry, finished


def _prompt_used(path: Path) -> bool:
    """A prompt whose frontmatter says it's used or finished: don't offer it again. task-file-pointer.py and
    open_items.py use the same words."""
    try:
        head = path.read_text().split("\n---", 1)[0]
    except OSError:
        return False
    return path.name.endswith(".md") and re.search(r"^status:\s*['\"]?(?:used|done|closed|complete|superseded)['\"]?\s*$", head, re.M) is not None


def missed_line(project: Path, state: Path, now: datetime) -> str | None:
    """Sessions that ended with no handoff entry and no journal line: surfaced, never requeued."""
    import bob_runner
    missed = bob_runner.missed_handoffs(project / ".local" / "time-log",
                                        project / "vault" / "notes" / "journal", now=now, state=state)
    if not missed:
        return None
    shown = ", ".join(f"{sid} ({day})" for sid, day in missed[:MAX_RUNNER])
    more = f", +{len(missed) - MAX_RUNNER} more" if len(missed) > MAX_RUNNER else ""
    return (f"auto-handoff missed: {shown}{more} — no runner entry or journal Session line. "
            "Tell Alex once; it isn't queued again.")


def park_cut_off(state: Path) -> None:
    """Runs that a shutdown cut off are still in queue/ or running/. Let the runner file them, so they can be named."""
    import bob_runner
    bob_runner.STATE = state
    bob_runner.recover(start=False)


def runner_lines(project: Path, now: datetime | None = None) -> list[str]:
    """Automatic handoffs: paused mode, runs that need a retry, next-session prompts the runner wrote."""
    now = now or datetime.now().astimezone()
    state = project / ".local" / "runner"
    lines = []
    try:
        mode = (state / "handoff-mode").read_text().strip()
    except OSError:
        mode = None  # no mode file: never switched on, which handoff_gap says
    if mode == "off":
        lines.append("Auto-handoff off — run /handoff before closing.")
    if mode == "live":
        try:
            if line := missed_line(project, state, now):
                lines.append(line)
        except Exception:
            pass  # the detector must never cost the other runner lines
    try:
        if state.is_dir():
            park_cut_off(state)
    except Exception:
        pass
    recent = [(name, e) for where in ("failed", "done") for name, e, t in _runner_entries(state, where)
              if now - t <= timedelta(days=ATTENTION_DAYS)]
    attention = [(n, e) for n, e in recent if e.get("outcome") in ("failed", "partial")]
    parked = [(n, e) for n, e in recent if e.get("outcome") == "parked"]
    if parked:
        shown = ", ".join(f"claude --resume {e.get('key') or n.removeprefix('handoff-')}" for n, e in parked[:MAX_RUNNER])
        lines.append(f"Shutdown cut off {len(parked)} session(s) before its handoff ran — resume: {shown}. "
                     f"Or hand off unattended: python3 scripts/bob_runner.py retry {parked[0][0]}.")
    if attention:
        shown = ", ".join(f"{n} ({e['outcome']}: {e.get('detail') or 'no detail'})" for n, e in attention[:MAX_RUNNER])
        partial = any(e["outcome"] == "partial" for n, e in attention)
        lines.append(f"Runner: {len(attention)} run(s) need attention — {shown}. "
                     "Retry: python3 scripts/bob_runner.py retry <name>."
                     + (' A partial run may only need a commit: docs/handoffs.md, "Commit by hand".' if partial else ""))
    prompts = []
    for name, e, t in _runner_entries(state, "done"):
        if not name.startswith("handoff-") or now - t > timedelta(hours=PROMPT_HOURS):
            continue
        for f in (e.get("record") or {}).get("files") or []:
            if _prompt_used(project / "vault" / f):
                continue
            m = PROMPT_TICKET.match(f)
            if m:
                prompts.append(f"Let's work on {m.group(1)} — follow vault/{f}")
            elif f.startswith("session-handoffs/prompts/"):
                prompts.append(f"follow vault/{f}")
    if prompts:
        lines.append("Auto-handoff prompts: " + "; ".join(prompts[:MAX_RUNNER]))
    return lines


def pull_lines(root: Path) -> list[str]:
    """Pull root/vault (scripts/vault_sync.py) and say what needs acting on; [] when all is well."""
    vault = root / "vault"
    if not vault.is_dir():
        return []
    if vault_gap(vault):  # missing_line says so
        return []
    try:
        import vault_sync
        res = vault_sync.pull(vault)
        parked = vault_sync.parked(vault)
    except Exception as e:  # noqa: BLE001 — a hook must never break session start
        return [f"vault pull failed: {e}"]
    lines = []
    status = res["status"]
    if status in ("conflict", "stash-conflict"):
        lines.append(f"Vault pull stopped ({status}): {res.get('files') or res.get('detail')}. Resolve before writing those files.")
    elif status == "offline":
        lines.append("Vault pull skipped (offline): the vault may be behind origin.")
    if parked:
        lines.append(f"{len(parked)} parked agent change(s) to merge or drop: {', '.join(parked)}")
    return lines


def pull_vault(root: Path, timeout: float = PULL_TIMEOUT) -> list[str]:
    """pull_lines in a process of its own, stopped with every git it started after `timeout` seconds."""
    if not (root / "vault").is_dir():
        return []
    token = f"preflight-{os.getpid()}-{time.time_ns()}"  # git writes it in the reflog, which tells whose a rebase is
    proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--project", str(root), "--pull-only"],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                            start_new_session=True, env={**os.environ, "GIT_REFLOG_ACTION": token})
    try:
        return json.loads(proc.communicate(timeout=timeout)[0])
    except ValueError:
        return ["vault pull failed: no answer from the pull"]
    except subprocess.TimeoutExpired:
        stop_group(proc)
    lines = [f"Vault pull gave up after {timeout:g} s: the vault may be behind origin."]
    try:
        return lines + undo_pull(root / "vault", token)
    except Exception as e:  # noqa: BLE001 - say it, and start the session
        return lines + [f"Check vault/ for an open rebase: {e}"]


def stop_group(proc) -> None:
    """SIGTERM first, so that git removes its lock files; then SIGKILL for what is left."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):  # macOS: EPERM once only zombies are left
            pass
        try:
            proc.communicate(timeout=KILL_GRACE)
        except subprocess.TimeoutExpired:
            pass


def undo_pull(vault: Path, token: str) -> list[str]:
    """Abort the rebase a stopped pull left open, if it is that pull's own; say so if another one is open."""
    import vault_sync
    with vault_sync.locked(vault, timeout=KILL_GRACE):  # no other session's pull is halfway while we hold this
        if not vault_sync.in_progress(vault):
            return []
        log = vault_sync.git_dir(vault) / "logs" / "HEAD"
        starts = [l for l in log.read_text(errors="replace").splitlines() if "(start): " in l] if log.is_file() else []
        if starts and token in starts[-1] and vault_sync.git(vault, "rebase", "--abort", check=False).returncode == 0:
            return []
    return ["A rebase is still open in vault/. Finish or abort it."]


def build(project: Path, today: date) -> str:
    vault = project / "vault"
    head = f"Preflight {today:%Y-%m-%d}:"
    if not vault.is_dir():
        return f"{head}\nNot set up: no vault/ folder in {project}, so there are no notes or handoffs (docs/memory.md)."
    lines = [head]
    for check in (lambda: missing_line(project), lambda: freshness_line(vault, today), lambda: stale_line(vault, today),
                  lambda: vault_line(vault) if own_repo(vault) else None, lambda: candidates_line(vault, today)):
        try:
            line = check()
        except Exception:
            line = None
        if line:
            lines.append(line)
    try:
        lines.extend(runner_lines(project))
    except Exception:
        pass
    try:
        lines.append(pointers_line(project, vault, today))
    except Exception:
        pass
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project", type=Path, help="the folder that holds vault/ (default: $CLAUDE_PROJECT_DIR, else here)")
    parser.add_argument("--pull-only", action="store_true", help=argparse.SUPPRESS)  # pull_vault's own process
    args = parser.parse_args(argv)
    if args.pull_only:
        print(json.dumps(pull_lines(args.project.resolve())))
        return 0
    try:
        sys.stdin.read()
    except Exception:
        pass
    folder = (args.project or Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())).resolve()
    project = project_root(folder)
    try:
        pulled = pull_vault(project)
    except Exception:
        pulled = []
    text = None
    try:
        text = build(project, date.today())
    except Exception:
        pass
    if text and project != folder:
        text += f"\nThis folder has no vault/ of its own (a git worktree?): vault/, bin/ and scripts/ here are the ones in {project}."
    context = "\n".join(pulled + ([text] if text else []))
    if context:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
