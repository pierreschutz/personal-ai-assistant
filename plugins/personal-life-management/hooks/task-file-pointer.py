#!/usr/bin/env python3
"""UserPromptSubmit hook: point Bob at a ticket's living task file when a prompt names it.

A ticket that takes several sessions keeps its state in one file, vault/tasks/PS-N.md, rewritten at the end of each
session. A "let's work on PS-N" session must read it before anything else. Written instructions say so too, but they
get missed; a hook runs every time. A SessionStart hook can't see the prompt, so this runs on UserPromptSubmit.

Ticket ids are matched loosely ("PS-12", "ps12", "PS 12"). Each ticket is pointed at once per session, and only when
its task file exists. Silent otherwise.

A "work on PS-N" prompt (or a starter prompt under vault/tasks/) also sets the session title, which some terminals show
as the tab title: "<project> - PS-N - <ticket title>", read from Linear. Without LINEAR_API_KEY, or if the lookup
fails, Claude Code's own title stays. A ticket Bob created or moved In Progress (recorded by linear-save-issue.py on
PostToolUse) is applied on the next prompt instead, unless that prompt names its own "work on" ticket. A plain task-file
path doesn't set the title, and a subagent's report is skipped entirely: the tickets it cites aren't the session's.
"""
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from project_root import project_root  # noqa: E402

TMP_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "tmp"
STATE_DIR = TMP_DIR / "task-file-pointer"
PENDING_DIR = TMP_DIR / "session-title"
TICKET = re.compile(r"\bps[- ]?(\d{1,4})\b", re.IGNORECASE)
WORK_ON = re.compile(r"\bwork(?:ing)? on ps[- ]?(\d{1,4})\b|\btasks/ps-(\d{1,4})\.prompt\.md\b", re.IGNORECASE)
# Prompt statuses that mean nothing is left to start. open_items.py uses the same words
FINISHED = re.compile(r"^status:\s*['\"]?(?:used|done|closed|complete|superseded)['\"]?\s*$", re.M)
# A subagent's report arrives as a prompt; the task files it cites aren't Alex's ticket
AGENT_MESSAGE = "<agent-message"
MAX_TICKETS = 3
MAX_TITLE = 80
LINEAR_TIMEOUT = 3


def tickets_in(prompt: str) -> list[str]:
    seen: list[str] = []
    for m in TICKET.finditer(prompt):
        t = f"PS-{int(m.group(1))}"
        if t not in seen:
            seen.append(t)
    return seen[:MAX_TICKETS]


def work_ticket(prompt: str) -> str | None:
    m = WORK_ON.search(prompt)
    return f"PS-{int(m.group(1) or m.group(2))}" if m else None


def fetch_issue(ticket: str) -> tuple[str, str | None] | None:
    """(title, project name) from Linear, or None when the key or the API is unavailable."""
    key = os.environ.get("LINEAR_API_KEY")
    if not key:
        return None
    query = 'query($id: String!) { issue(id: $id) { title project { name } } }'
    req = urllib.request.Request(
        "https://api.linear.app/graphql",
        data=json.dumps({"query": query, "variables": {"id": ticket}}).encode(),
        headers={"Authorization": key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=LINEAR_TIMEOUT) as resp:
            issue = json.load(resp)["data"]["issue"]
    except Exception:
        return None
    if not issue or not issue.get("title"):
        return None
    return issue["title"], (issue.get("project") or {}).get("name")


def title_for(ticket: str, issue: tuple[str, str | None]) -> str:
    title, project = issue
    parts = [project, ticket, title] if project else [ticket, title]
    text = " - ".join(parts)
    return text if len(text) <= MAX_TITLE else text[: MAX_TITLE - 1] + "…"


def open_prompt(path: Path) -> bool:
    try:
        head = path.read_text().split("\n---", 1)[0]
    except OSError:
        return False
    return FINISHED.search(head) is None


def lines_for(folder: Path, tickets: list[str]) -> dict[str, str]:
    project = project_root(folder)  # a linked git worktree has no vault/: its main checkout
    shown = "vault/tasks" if project == folder.resolve() else project / "vault" / "tasks"
    out = {}
    for t in tickets:
        task = project / "vault" / "tasks" / f"{t}.md"
        if not task.is_file():
            continue
        line = f"[task-file] {t} has a living task file: {shown}/{t}.md. Read it before anything else"
        prompt = task.with_name(f"{t}.prompt.md")
        if prompt.is_file() and open_prompt(prompt):
            line += f", then its open starter prompt {shown}/{t}.prompt.md"
        out[t] = line + ". Rewrite it at the end of the session."
    return out


def load_state(path: Path) -> tuple[set[str], str | None]:
    try:
        raw = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        return set(), None
    if isinstance(raw, list):  # written by an older version: pointed tickets only
        return set(raw), None
    return set(raw.get("pointed") or []), raw.get("titled")


def take_pending(session: str) -> tuple[str, tuple[str, str | None]] | None:
    path = PENDING_DIR / f"{session}.json"
    try:
        raw = json.loads(path.read_text())
        path.unlink()
        return raw["ticket"], (raw["title"], raw.get("project"))
    except (OSError, json.JSONDecodeError, ValueError, TypeError, KeyError):
        return None


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    prompt = data.get("prompt") or ""
    if AGENT_MESSAGE in prompt[:500]:
        return 0
    session = data.get("session_id") or "global"
    tickets = tickets_in(prompt)
    pending = take_pending(session)
    if not tickets and not pending:
        return 0

    state = STATE_DIR / f"{session}.json"
    pointed, titled = load_state(state)

    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    lines = lines_for(project, [t for t in tickets if t not in pointed])

    title = None
    work = work_ticket(prompt)
    if work and work != titled:
        issue = fetch_issue(work)
        if issue:
            title, titled = title_for(work, issue), work
    if not title and not work and pending and pending[0] != titled:
        title, titled = title_for(*pending), pending[0]

    if not lines and not title:
        return 0
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps({"pointed": sorted(pointed | set(lines)), "titled": titled}))
    except OSError:
        pass  # never block a prompt on hook failure

    context = "\n".join(lines.values())
    if not title:
        print(context)
        return 0
    out = {"hookEventName": "UserPromptSubmit", "sessionTitle": title}
    if context:
        out["additionalContext"] = context
    print(json.dumps({"hookSpecificOutput": out}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)
