#!/usr/bin/python3
"""Push a metadata-only snapshot of local Claude Code sessions to the personal-board state repo."""
from __future__ import annotations

import base64
import json
import os
import re
import socket
import subprocess
import sys
import time
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
LOCAL_CLAUDE = ROOT / ".local" / "claude"  # this project's own Claude folder, when it has one
CLAUDE_HOME = Path(os.environ.get("PB_CLAUDE_HOME") or (LOCAL_CLAUDE if LOCAL_CLAUDE.is_dir() else Path.home() / ".claude"))
sys.path.insert(0, str(ROOT / "scripts"))
import handoff_record  # noqa: E402  (the one parser of the handoff-record block)
VAULT = Path(os.environ.get("PB_VAULT") or ROOT / "vault")
CACHE = Path(os.environ.get("PB_CACHE") or Path.home() / ".cache" / "personal-board-sync.json")
LINEAR_OPEN = ROOT / ".local" / "linear-open.json"  # open issues with their uuids, written by scripts/linear_api.py
REPO = "alexmoreau/personal-board-state"
FILE = "sessions.json"
HEALTH = ROOT / ".local" / "health" / "state.json"  # written by scripts/health_check.py
GH = "/opt/homebrew/bin/gh"
IDLE_DAYS = 7
HEARTBEAT_S = 20 * 60
COMMAND_NAME_RE = re.compile(r"<command-name>(.*?)</command-name>", re.S)
COMMAND_ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.S)
TICKET_RE = re.compile(r"(?<![\w-])PS-(\d{1,5})\b", re.I)  # not the PS-2 inside project id P-PS-2
SENSITIVE_SKILL_RE = re.compile(r"(^|:)(private-journal|my-letters)$")
# Bump when update_facts changes: cached facts were built by the old rules and are rescanned.
FACTS_VERSION = 6
HANDOFF_COMMIT_RE = re.compile(r"\bvault-commit\b.*(-m|--message)[ =]['\"]?docs: handoff")
HANDOFF_COMMENT_RE = re.compile(r"^\s*(Session: |\*\*Next session prompt\*\*|\*\*Closeout\*\*)")
SESSION_LINE_RE = re.compile(r"^\*\*Session:\*\*[ \t]*`([0-9a-f-]{36})`", re.M)
LINEAR_PROJECT_RE = re.compile(r"linear\.app/[\w-]+/project/[\w-]*?-?([0-9a-f]{12})\b")
FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.S)
JOURNAL_DAYS = 7
THROWAWAY = "-private-tmp-claude-"  # in the transcript folder's name: a trial session in a scratch folder
EMPTY_VAULT = {"journal": {}, "vault": {"tasks": [], "projects": {}}}


def _frontmatter(text: str) -> str:
    m = FRONTMATTER_RE.match(text)
    return m.group(1) if m else ""


def _sensitive(text: str) -> bool:
    return any(l.strip() == "sensitive: true" for l in _frontmatter(text).splitlines())


ENTRY_FILE_RE = re.compile(r"\d{4}-([0-9a-f]{8})\.md")  # notes/journal/<day>/<HHMM>-<sid8>.md
SESSION8_RE = re.compile(r"^\*\*Session:\*\*[ \t]*`([0-9a-f]{8})", re.M)


def journal_index(vault: Path, today: date) -> dict[str, list[str]]:
    """Session id -> vault-relative journal paths from the last week, newest day first.

    A legacy day file is indexed by the full ids of its Session lines; an entry file
    (notes/journal/<day>/<HHMM>-<sid8>.md) by its 8-character id, from the name or else its Session line.
    Notes (<HHMM>-note-<slug>.md) belong to no session. Sensitive files are skipped."""
    out: dict[str, list[str]] = {}
    for back in range(JOURNAL_DAYS + 1):
        day = today - timedelta(days=back)
        folder = vault / f"notes/journal/{day}"
        for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
            if "-note-" in path.name:
                continue
            text = path.read_text(errors="replace")
            if _sensitive(text):
                continue
            m = ENTRY_FILE_RE.fullmatch(path.name) or SESSION8_RE.search(text)
            if m:
                out.setdefault(m.group(1), []).append(path.relative_to(vault).as_posix())
        rel = f"notes/journal/{day}.md"
        path = vault / rel
        if not path.is_file():
            continue
        text = path.read_text(errors="replace")
        if _sensitive(text):
            continue
        for sid in dict.fromkeys(SESSION_LINE_RE.findall(text)):
            out.setdefault(sid, []).append(rel)
    return out


def journal_paths(index: dict[str, list[str]], sid: str) -> list[str]:
    """A session's journal paths: its entry files (by 8-character id) and legacy day files, newest day first."""
    paths = list(dict.fromkeys(index.get(sid[:8], []) + index.get(sid, [])))
    return sorted(paths, key=lambda p: p[len("notes/journal/"):][:10], reverse=True)


def vault_index(vault: Path) -> dict:
    """Task files (PS-N) and project docs (by Linear project hash) that exist and are not sensitive.

    A top-level index.md or overview.md claims projects by `linear:` or, failing that, a body link; a nested
    index.md, overview.md or README.md only by `linear:`, so a board or sub-project can have its own doc."""
    if not (vault / "tasks").is_dir():
        raise OSError(f"{vault}/tasks is not a directory")
    tasks = []
    for path in (vault / "tasks").glob("PS-*.md"):
        if re.fullmatch(r"PS-\d+\.md", path.name) and not _sensitive(path.read_text(errors="replace")):
            tasks.append(path.stem)
    tasks.sort(key=lambda t: int(t[3:]))
    docs = []
    top = [(d / name, True) for d in sorted((vault / "projects").glob("*")) for name in ("index.md", "overview.md")]
    nested = sorted(p for name in ("index.md", "overview.md", "README.md") for p in (vault / "projects").glob(f"*/*/**/{name}"))
    for path, use_body in top + [(p, False) for p in nested]:
        if not path.is_file():
            continue
        text = path.read_text(errors="replace")
        if _sensitive(text):
            continue
        front = "\n".join(l for l in _frontmatter(text).splitlines() if l.startswith("linear:"))
        body = FRONTMATTER_RE.sub("", text, count=1) if use_body else ""
        docs.append((path.relative_to(vault).as_posix(), LINEAR_PROJECT_RE.findall(front), LINEAR_PROJECT_RE.findall(body)))
    projects: dict[str, str] = {}
    for pass_ in (1, 2):
        for rel, front, body in docs:
            for key in (front if pass_ == 1 else body):
                projects.setdefault(key, rel)
    return {"tasks": tasks, "projects": dict(sorted(projects.items()))}


def _ticket_ids(text: str | None) -> list[str]:
    return [f"PS-{n}" for n in TICKET_RE.findall(text or "")]


def _comment_tickets(inp: dict) -> list[str]:
    """PS-N of the issue a comment call targets. save_comment took `issueId`; PostComment takes `target.id`, a uuid,
    named through the open-issue cache (whatever its age: the pair never changes). Unknown uuid: none."""
    target = inp.get("target") if isinstance(inp.get("target"), dict) else {}
    ref = str(inp.get("issueId") or target.get("id") or "")
    if _ticket_ids(ref) or not ref:
        return _ticket_ids(ref)
    try:
        rows = json.loads(LINEAR_OPEN.read_text())["issues"]
        return [r["id"] for r in rows if r.get("uuid") == ref]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _user_text(content) -> str | None:
    """Text of a user message (string or text blocks); None when it carries no text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [c.get("text") or "" for c in content if isinstance(c, dict) and c.get("type") == "text"]
        return "\n".join(parts) if parts else None
    return None


def update_facts(facts: dict, rec: dict) -> None:
    """Fold one parsed transcript record into facts. Never stores prompt text."""
    facts.setdefault("ai_title", None)
    facts.setdefault("entrypoint", None)
    facts.setdefault("started_at", None)
    facts.setdefault("cwd", None)
    facts.setdefault("git_branch", None)
    facts.setdefault("opening_tickets", [])
    facts.setdefault("handoff_tickets", [])
    facts.setdefault("handoff_at", None)
    facts.setdefault("record_at", None)
    facts.setdefault("last_tool_at", None)
    facts.setdefault("private", False)
    facts.setdefault("seen_user", False)
    kind = rec.get("type")
    if kind == "ai-title" and rec.get("aiTitle"):
        facts["ai_title"] = rec["aiTitle"]
        return
    if kind not in ("user", "assistant"):
        return
    facts["entrypoint"] = facts["entrypoint"] or rec.get("entrypoint")
    facts["started_at"] = facts["started_at"] or rec.get("timestamp")
    facts["cwd"] = rec.get("cwd") or facts["cwd"]
    facts["git_branch"] = rec.get("gitBranch") or facts["git_branch"]
    content = (rec.get("message") or {}).get("content")
    if kind == "user":
        text = _user_text(content)
        cmd = COMMAND_NAME_RE.search(text or "")
        if cmd:
            if SENSITIVE_SKILL_RE.search(cmd.group(1).strip().lstrip("/")):
                facts["private"] = True
            args = COMMAND_ARGS_RE.search(text)
            text = args.group(1).strip() if args else ""
            if not text:
                return
        elif rec.get("isMeta") or (text or "").lstrip().startswith("<local-command"):
            return
        if not facts["seen_user"] and text is not None:
            facts["seen_user"] = True
            facts["opening_tickets"] = list(dict.fromkeys(_ticket_ids(text)))
        return
    if not rec.get("isSidechain") and handoff_record.record_in(rec) is not None:
        facts["record_at"] = rec.get("timestamp")
    for c in content if isinstance(content, list) else []:
        if not isinstance(c, dict) or c.get("type") != "tool_use":
            continue
        facts["last_tool_at"] = rec.get("timestamp")
        name, inp = c.get("name") or "", c.get("input") or {}
        if name == "Skill" and SENSITIVE_SKILL_RE.search(str(inp.get("skill") or "")):
            facts["private"] = True
        elif name.endswith(("save_comment", "__PostComment")) and HANDOFF_COMMENT_RE.match(inp.get("body") or ""):
            facts["handoff_at"] = rec.get("timestamp")
            for t in _comment_tickets(inp):
                if t not in facts["handoff_tickets"]:
                    facts["handoff_tickets"].append(t)
        elif (name.endswith("git_commit") and str(inp.get("message") or "").startswith("docs: handoff")) \
                or (name == "Bash" and HANDOFF_COMMIT_RE.search(str(inp.get("command") or ""))):
            # The handoff skill's last step; covers handoffs that post no Linear comment.
            # git_commit is the trusted-repos MCP, retired but still in older transcripts.
            facts["handoff_at"] = rec.get("timestamp")


def tickets(facts: dict) -> list[str]:
    """Deduped ticket ids: handoff comments, opening prompt, git branch, ai title."""
    out: list[str] = []
    for t in (
        list(facts.get("handoff_tickets") or [])
        + list(facts.get("opening_tickets") or [])
        + _ticket_ids(facts.get("git_branch"))[:1]
        + _ticket_ids(facts.get("ai_title"))[:1]
    ):
        t = t.upper()
        if t not in out:
            out.append(t)
    return out


def title_and_privacy(facts: dict, ticket_ids: list[str]) -> tuple[str | None, bool]:
    """(title, private). Private sessions and ticketed sessions publish no title."""
    if facts.get("private"):
        return None, True
    if ticket_ids:
        return None, False
    return facts.get("ai_title"), False


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def short_home(path: str | None) -> str | None:
    home = str(Path.home())
    return "~" + path[len(home):] if path and path.startswith(home) else path


def boot_time() -> float:
    res = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True)
    m = re.search(r"sec\s*=\s*(\d+)", res.stdout)
    return float(m.group(1)) if m else 0.0


def registry() -> tuple[dict[str, dict], dict[str, dict]]:
    """(live, dead) registry entries by session id; dead = file left behind by a dead pid."""
    live: dict[str, dict] = {}
    dead: dict[str, dict] = {}
    for reg in (CLAUDE_HOME / "sessions").glob("*.json"):
        try:
            entry = json.loads(reg.read_text())
        except (OSError, ValueError):
            continue
        pid, sid = entry.get("pid"), entry.get("sessionId")
        if isinstance(pid, int) and sid:
            (live if pid_alive(pid) else dead)[sid] = entry
    return live, dead


def runner_done() -> Path:
    return Path(os.environ.get("PB_RUNNER_DONE") or ROOT / ".local" / "runner" / "done")


def auto_handoff_failure(sid: str) -> dict | None:
    """{"outcome", "detail"} of the runner's failed, partial or parked capture of this session, else None."""
    for d in (runner_done().parent / "failed", runner_done()):
        try:
            entry = json.loads((d / f"handoff-{sid}.json").read_text())
        except (OSError, ValueError):
            continue
        if entry.get("outcome") in ("failed", "partial", "parked"):
            return {"outcome": entry["outcome"], "detail": str(entry.get("detail") or "")[:200]}
    return None


def skip_reason(sid: str, last_tool_at: str | None) -> str | None:
    """The reason a session was marked as needing no handoff (runner tier rule or `bob_runner.py skip`), while no
    tool has run since the mark; else None."""
    try:
        entry = json.loads((runner_done() / f"handoff-{sid}.json").read_text())
    except (OSError, ValueError):
        return None
    if entry.get("outcome") != "skipped" or _epoch(last_tool_at) > _epoch(entry.get("finished_at")):
        return None
    return str(entry.get("detail") or "no reason given")[:200]


def journal_only(sid: str, last_tool_at: str | None) -> bool:
    """Whether the runner kept this session to a one-sentence journal entry (its `line` tier: nothing lasting changed),
    and no tool has run since."""
    try:
        entry = json.loads((runner_done() / f"handoff-{sid}.json").read_text())
    except (OSError, ValueError):
        return False
    return (entry.get("tier"), entry.get("outcome")) == ("line", "ok") \
        and _epoch(last_tool_at) <= _epoch(entry.get("finished_at"))


def _epoch(ts: str | None) -> float:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def handoff_state(facts: dict, seen_at: str | None) -> tuple[str | None, bool]:
    """(handoff time, stale). A record block goes stale when a tool ran after it; the old
    Session: comment / docs: handoff markers are tool calls themselves, so they never do."""
    marks = [(t, src) for t, src in ((facts.get("handoff_at") or seen_at, "legacy"),
                                      (facts.get("record_at"), "record")) if t]
    if not marks:
        return None, False
    at, src = max(marks, key=lambda m: _epoch(m[0]))
    stale = src != "legacy" and _epoch(facts.get("last_tool_at")) > _epoch(at)
    return at, stale


def health() -> dict | None:
    """What the Mac's health check last found, for the board's status line; None before its first run."""
    try:
        state = json.loads(HEALTH.read_text())
        return {"checked_at": state["checked_at"], "problems": [
            {k: item[k] for k in ("title", "detail", "since")} for item in state["items"].values() if item["confirmed"]]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def scan_transcript(path: Path, prev: dict | None) -> dict:
    """Incrementally fold complete lines of a transcript into facts."""
    size = path.stat().st_size
    offset = (prev or {}).get("offset") or 0
    facts = (prev or {}).get("facts")
    if facts is None or size < offset:
        offset, facts = 0, {}
    with path.open("rb") as f:
        f.seek(offset)
        data = f.read()
    end = data.rfind(b"\n") + 1
    for line in data[:end].decode("utf-8", errors="replace").split("\n"):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            update_facts(facts, rec)
    return {"offset": offset + end, "size": size, "facts": facts}


def snapshot(cache: dict, now: float) -> tuple[dict, dict]:
    live, dead = registry()
    cutoff = now - IDLE_DAYS * 86400
    transcripts: dict[str, Path] = {}
    mtimes: dict[Path, float] = {}
    for path in (CLAUDE_HOME / "projects").glob("*/*.jsonl"):
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if THROWAWAY in path.parent.name:
            continue
        if path.stem in live or mtime >= cutoff:
            mtimes[path] = mtime
            prev = transcripts.get(path.stem)
            if not prev or mtimes[prev] < mtime:
                transcripts[path.stem] = path
    restarted = bool(cache.get("live_ids")) and boot_time() > (cache.get("run_at") or 0)
    was_live = set(cache.get("live_ids") or [])
    sticky = set(cache.get("interrupted") or [])
    seen = cache.get("handoffs") or {}
    old_scan = (cache.get("scan") or {}) if cache.get("facts_version") == FACTS_VERSION else {}
    new_scan: dict[str, dict] = {}
    today = datetime.fromtimestamp(now, ZoneInfo("America/Los_Angeles")).date()
    try:
        if not (VAULT / "notes/journal").is_dir():
            raise OSError(f"{VAULT}/notes/journal is not a directory")
        vault_cache = {"journal": journal_index(VAULT, today), "vault": vault_index(VAULT)}
    except OSError as e:
        print(f"vault index unreadable, keeping last: {e}", file=sys.stderr)
        vault_cache = cache.get("vault_cache") or EMPTY_VAULT
    rows = []
    interrupted: list[str] = []
    handoffs: dict[str, str] = {}
    for sid in set(transcripts) | set(live):
        entry = live.get(sid)
        path = transcripts.get(sid)
        facts: dict = {}
        if path:
            key = str(path)
            new_scan[key] = scan_transcript(path, old_scan.get(key))
            facts = new_scan[key]["facts"]
        if not entry and (facts.get("entrypoint") == "sdk-cli" or not facts.get("seen_user")):
            continue
        reg = entry or dead.get(sid) or {}
        handoff_at, handoff_stale = handoff_state(facts, seen.get(sid))
        if handoff_at:
            handoffs[sid] = handoff_at
        skipped = None if entry or (handoff_at and not handoff_stale) else skip_reason(sid, facts.get("last_tool_at"))
        if entry:
            state = "open"
        elif handoff_at and not handoff_stale:
            state = "handoff"
        elif skipped:
            state = "skipped"
        elif journal_only(sid, facts.get("last_tool_at")):
            state = "journal"
        elif sid in dead or sid in sticky or (restarted and sid in was_live):
            state = "interrupted"
            interrupted.append(sid)
        else:
            state = "no_handoff"
        ids = tickets(facts)
        title, private = title_and_privacy(facts, ids)
        started = reg.get("startedAt")
        rows.append({
            "id": sid,
            "live": bool(entry),
            "status": (entry or {}).get("status") or "closed",
            "state": state,
            "title": title,
            "private": private,
            "ticket": ids[0] if ids else None,
            "tickets": ids,
            "handoff_at": handoff_at,
            "handoff_stale": handoff_stale,
            "skip_reason": skipped,
            "journal": [] if private else journal_paths(vault_cache["journal"], sid),
            # Only while the session still lacks a handoff: a later manual /handoff clears the flag
            "auto_handoff": auto_handoff_failure(sid) if state in ("no_handoff", "interrupted") else None,
            "started_at": iso(started / 1000) if started else facts.get("started_at"),
            "last_activity": iso(mtimes[path]) if path else None,
        })
    rows.sort(key=lambda r: r["last_activity"] or "", reverse=True)
    snap = {"generated_at": iso(now), "host": socket.gethostname().split(".")[0],
            "vault": vault_cache["vault"], "health": health(), "sessions": rows}
    new_cache = dict(cache)
    new_cache.update({"scan": new_scan, "live_ids": sorted(live), "run_at": now,
                      "interrupted": interrupted, "handoffs": handoffs, "facts_version": FACTS_VERSION,
                      "vault_cache": vault_cache})
    return snap, new_cache


def change_key(snap: dict) -> str:
    def bucket(ts: str | None) -> str:
        return ts[:14] + f"{int(ts[14:16]) // 15 * 15:02d}" if ts else ""
    rows = sorted((r["id"], r["live"], r["status"] == "waiting", r["state"], r["private"],
                   bucket(r["last_activity"]), r["title"] or "", r["handoff_at"] or "",
                   json.dumps(r.get("auto_handoff")), r.get("skip_reason") or "", tuple(r.get("journal") or [])) for r in snap["sessions"])
    return json.dumps([rows, json.dumps(snap.get("vault"), sort_keys=True), (snap.get("health") or {}).get("problems")])


def gh(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([GH, "api", *args], capture_output=True, text=True)


def remote_sha() -> str | None:
    res = gh(f"repos/{REPO}/contents/{FILE}", "--jq", ".sha")
    return res.stdout.strip() if res.returncode == 0 else None


def push(snap: dict, sha: str | None) -> str:
    content = base64.b64encode((json.dumps(snap, indent=1) + "\n").encode()).decode()
    args = [f"repos/{REPO}/contents/{FILE}", "-X", "PUT", "-f", f"message=sync {snap['generated_at']}",
            "-f", f"content={content}", "--jq", ".content.sha"]
    res = gh(*args, *(["-f", f"sha={sha}"] if sha else []))
    if res.returncode != 0 and sha is not None:
        res = gh(*args, *(["-f", f"sha={s}"] if (s := remote_sha()) else []))
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip())
    return res.stdout.strip()


KNOWN_ARGS = {"--force", "--print", "--dry-run"}


def main(argv: list[str]) -> int:
    unknown = [a for a in argv if a not in KNOWN_ARGS]
    if unknown:
        print(f"unknown argument: {' '.join(unknown)} (known: {', '.join(sorted(KNOWN_ARGS))})", file=sys.stderr)
        return 2
    force = "--force" in argv
    try:
        cache = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        cache = {}
    now = time.time()
    snap, new_cache = snapshot(cache, now)
    if "--print" in argv:
        print(json.dumps(snap, indent=1))
        return 0
    if "--dry-run" in argv:
        live = sum(r["live"] for r in snap["sessions"])
        changed = "changed" if cache.get("key") != change_key(snap) else "unchanged"
        print(f"{snap['generated_at']} dry run: {len(snap['sessions'])} sessions ({live} live), "
              f"{changed} since the last push, nothing pushed")
        return 0
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    key = change_key(snap)
    last = cache.get("pushed_at")
    fresh = bool(last) and now - datetime.fromisoformat(last).timestamp() < HEARTBEAT_S
    if not force and cache.get("key") == key and fresh:
        CACHE.write_text(json.dumps(new_cache))
        return 0
    sha = push(snap, cache.get("sha") or remote_sha())
    new_cache.update({"key": key, "sha": sha, "pushed_at": snap["generated_at"]})
    CACHE.write_text(json.dumps(new_cache))
    live = sum(r["live"] for r in snap["sessions"])
    print(f"{snap['generated_at']} pushed {len(snap['sessions'])} sessions ({live} live)")
    return 0


def run(argv: list[str]) -> int:
    """main, with a crash's traceback followed by one timed line; check.py and a reader date the failure by it."""
    try:
        return main(argv)
    except Exception as e:
        traceback.print_exc()
        print(f"{iso(time.time())} failed: {type(e).__name__}: {' '.join(str(e).split())}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
