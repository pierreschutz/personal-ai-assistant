"""The runner's `handoff` job: pick a session's capture tier (skip, line or full); run the full handoff,
or write the line tier's one-sentence journal entry in-process (no Opus run).

Kept apart from bob_runner.py so the automatic handoff can be taken out without touching the runner.
The SessionEnd hook imports pick_tier from here. Guide: docs/handoffs.md
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_root import project_root  # noqa: E402

ROOT = project_root(Path(__file__).resolve().parents[2])
VAULT = Path(os.environ.get("BOB_RUNNER_VAULT") or ROOT / "vault")
import bob_runner  # noqa: E402
import handoff_record  # noqa: E402
from session_summary import PRIVACY, SummaryError, claude_print, extract_transcript_text  # noqa: E402
import vault_sync  # noqa: E402

SENSITIVE_MAX_AGE = 86400
# Names of skills, without the plugin. A session that used one always gets the full handoff, whose instructions say
# how to write about private things. Empty by default; add your own.
SENSITIVE_SKILLS = set()
READ_ONLY_TOOLS = {"Read", "Grep", "Glob", "LS", "ToolSearch", "Skill"}
TEST_ENV = "BOB_TEST_SESSION"  # set it to 1 for a session that only tries something out: no handoff
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
FILE_TOOLS = EDIT_TOOLS | {"Read"}
# Writes there are working state, not a durable change
NOT_DURABLE_PARTS = (".local",)
GIT_WRITE = re.compile(r"\bgit\b[^|;&\n]*\b(commit|push)\b|\bgh\s+pr\s+(create|merge)\b|\bvault-commit\b")
# claude_ai_: a connector added on claude.ai. Without it: one added in Claude Code
CONNECTOR = re.compile(r"^mcp__(?:claude_ai_)?([Ll]inear[\w-]*?|Gmail|Google_Calendar)__(\w+)$")
READ_VERBS = ("get", "list", "search", "read", "suggest", "download",
              "retrieve", "query", "describe", "view", "check", "extract", "aggregate")
INJECTED = "/handoff [bob-runner] unattended run at session end"
# A typed /handoff, bare or plugin-qualified (/personal-life-management:handoff)
HANDOFF_COMMAND = re.compile(r"<command-name>/(?:[\w-]+:)?handoff</command-name>")
FULL_TIMEOUT = 1200
PARK_ON_REBOOT = True  # a handoff a shutdown cut off waits for the user to resume the session (bob_runner.recover)
# Writes the line tier's sentence, and the journal entry a failed last attempt falls back to
FALLBACK_MODEL = "claude-sonnet-5-5"
SUMMARY_PROMPT = ("Summarize this Claude Code session in 2-4 sentences. "
                  "Focus on what was accomplished, key decisions made, and outcomes. "
                  "Write in past tense, be concise.")
FALLBACK_PROMPT = SUMMARY_PROMPT + f" {PRIVACY}" + ' Reply with only JSON: {"summary": "<2-4 sentences>"}'
# The line tier: one sentence as the session's journal entry, no handoff file
LINE_PROMPT = ("Summarize this Claude Code session in one sentence: what the user asked and what came of it. "
               f"{PRIVACY} "
               'Reply with only JSON: {"summary": "<one sentence>"}')
JSON_OBJECT = re.compile(r"\{.*\}", re.S)


def sensitive_paths(vault, cache=None, max_age=SENSITIVE_MAX_AGE):
    """Vault-relative paths of `sensitive: true` files, cached for a day under the runner state."""
    cache = Path(cache or bob_runner.STATE / "sensitive-paths.txt")
    try:
        if time.time() - cache.stat().st_mtime < max_age:
            return set(cache.read_text().splitlines())  # a path may hold spaces
    except OSError:
        pass
    out = subprocess.run(["grep", "-rl", "--include=*.md", "^sensitive: true", str(vault)],
                         capture_output=True, text=True)
    paths = {Path(p).relative_to(vault).as_posix() for p in out.stdout.split("\n") if p}
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text("".join(f"{p}\n" for p in sorted(paths)))
    except OSError:
        pass
    return paths


def is_durable(tool, roots):
    name, inp = tool.name, tool.input
    if name in EDIT_TOOLS:
        path = Path(str(inp.get("file_path") or inp.get("notebook_path") or ""))
        for root in roots:
            try:
                rel = path.resolve().relative_to(Path(root).resolve())
            except ValueError:
                continue
            return bool(rel.parts) and rel.parts[0] not in NOT_DURABLE_PARTS
        return False
    if name == "Bash":
        return bool(GIT_WRITE.search(str(inp.get("command") or "")))
    if name == "Artifact":
        return inp.get("action") in (None, "publish")
    m = CONNECTOR.match(name)
    return bool(m) and not m.group(2).lower().startswith(READ_VERBS)


def _roots(transcript):
    """The project, and the linked git worktree of it that the session started in, if any."""
    start = _start_cwd(transcript)
    if not start or project_root(start) != ROOT:
        return [ROOT]
    start = Path(start)  # may be a subfolder of the worktree, whose top folder has a .git file
    return [ROOT, next((p for p in (start, *start.parents) if (p / ".git").exists()), start)]


def _touches_sensitive(tool, needles):
    if tool.name in ("Grep", "Glob"):
        path = str(tool.input.get("path") or "").rstrip("/")
        text = f"{path} {tool.input.get('pattern') or ''}"
        i = path.find("vault")
        rel = path[i:] if i >= 0 else ""
        if rel and any(n == rel or n.startswith(rel + "/") for n in needles):  # a folder holding a sensitive file
            return True
    elif tool.name in FILE_TOOLS:
        text = str(tool.input.get("file_path") or "")
    elif tool.name == "Bash":
        text = str(tool.input.get("command") or "")
    else:
        return False
    return any(n in text for n in needles)


def _when(ts):
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


def _record_time(transcript, record):
    for i, entry in enumerate(handoff_record.main_thread(transcript)):
        if i == record.index:
            return _when(entry.get("timestamp"))
    return None


def subagent_tool_uses(transcript, since=None, until=None):
    """Tool uses in the session's subagent transcripts (<session>/subagents/*.jsonl), after `since` and before `until`.

    The main thread shows only the Agent call; edits and commits a subagent made are in its own file."""
    out = []
    for path in sorted((Path(transcript).with_suffix("") / "subagents").glob("*.jsonl")):
        try:
            lines = path.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict) or entry.get("type") != "assistant":
                continue
            when = _when(entry.get("timestamp"))
            if since is not None and (when is None or when <= since):
                continue
            if until is not None and (when is None or when >= until):
                continue
            content = (entry.get("message") or {}).get("content")
            out += [handoff_record.ToolUse(b.get("name", ""), b.get("input") or {}) for b in content or []
                    if isinstance(b, dict) and b.get("type") == "tool_use"] if isinstance(content, list) else []
    return out


def _start_cwd(transcript):
    for entry in handoff_record.main_thread(transcript or ""):
        if entry.get("cwd"):
            return entry["cwd"]
    return None


def _entrypoint(transcript):
    for entry in handoff_record.main_thread(transcript):
        if entry.get("entrypoint"):
            return entry["entrypoint"]
    return None


def pick_tier(transcript, env=None, platform=None, vault=None):
    """(tier, reason) for a finished session: skip, line or full.

    full: sensitive, interrupted handoff or a durable change. line: the rest of a conversation with tool use or
    several messages (one Sonnet summary sentence as the journal entry). skip: test, empty and one-message sessions."""
    env = os.environ if env is None else env
    platform = platform or sys.platform
    if env.get("BOB_RUNNER") == "1":
        return "skip", "runner-child"
    if env.get(TEST_ENV) == "1":
        return "skip", "test-session"
    if platform != "darwin":
        return "skip", "not-darwin"
    if _entrypoint(transcript) not in (None, "cli"):
        return "skip", "not-cli"
    whole = handoff_record.work_after(transcript)
    if not whole.messages:
        return "skip", "no-message"
    record = handoff_record.last_record(transcript)
    after = handoff_record.work_after(transcript, record) if record else whole
    if record and not after.tool_uses:
        return "skip", "after-record-no-tools"
    needles = [f"vault/{p}" for p in sensitive_paths(vault or VAULT)]
    every = whole.tool_uses + subagent_tool_uses(transcript)
    if (needles and any(_touches_sensitive(t, needles) for t in every)) or any(
            t.name == "Skill" and str(t.input.get("skill", "")).split(":")[-1] in SENSITIVE_SKILLS for t in every):
        return "full", "sensitive"
    if any(HANDOFF_COMMAND.search(m) for m in after.messages) or any(
            t.name == "Skill" and str(t.input.get("skill", "")).split(":")[-1] == "handoff" for t in after.tool_uses):
        return "full", "interrupted-handoff"
    sub = subagent_tool_uses(transcript, _record_time(transcript, record) if record else None)
    if any(is_durable(t, _roots(transcript)) for t in after.tool_uses + sub):
        return "full", "durable-change"
    if len(whole.messages) <= 1 and all(t.name in READ_ONLY_TOOLS for t in every):
        return "skip", "no-writes"
    return "line", "q-and-a"


# --- journal fallback entry ------------------------------------------------------------

def fallback_summary(transcript_text, run=None, prompt=FALLBACK_PROMPT):
    """The session summary from Sonnet. Raises SummaryError with the reason when the call fails."""
    prompt = f"{prompt}\n\n<transcript>\n{transcript_text}\n</transcript>"
    return parse_summary(claude_print(prompt, FALLBACK_MODEL, **({"run": run} if run else {})))


def parse_summary(text):
    """The reply's JSON "summary"; unparseable text is the summary itself."""
    m = JSON_OBJECT.search(text)
    try:
        data = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict) and isinstance(data.get("summary"), str) and data["summary"].strip():
        return data["summary"].strip()
    return text.strip()


def journal_entry(summary, session_id, start):
    """The SessionEnd hook's entry format, with the full session ID."""
    first_sentence = summary.split(". ")[0].rstrip(".")
    if len(first_sentence) > 80:
        first_sentence = first_sentence[:77] + "..."
    return f"\n### {start:%H:%M} — {first_sentence}\n**Session:** `{session_id}`\n{summary}\n"


def _start(payload):
    """The session's local start: the payload's (the hook sets it), else the transcript's first timestamp."""
    if payload.get("start"):
        return datetime.fromisoformat(payload["start"])
    for entry in handoff_record.main_thread(payload.get("transcript") or ""):
        if when := _when(entry.get("timestamp")):
            return when.astimezone()
    return datetime.now().astimezone()


def write_fallback_entry(payload, summary, tier="fallback"):
    """Write the session's journal entry file (one per session) and commit it."""
    start = _start(payload)
    day = payload.get("date") or f"{start:%Y-%m-%d}"
    entry = journal_entry(summary, payload["session_id"], start)
    path = vault_sync.write_journal_entry(VAULT, day, payload["session_id"], entry, f"{start:%H:%M}")
    rel = str(Path(path).relative_to(Path(VAULT)))
    record = {"mode": "auto", "tier": tier, "journal": rel, "commit": None, "at": bob_runner.now_iso()}
    try:
        res = vault_sync.commit(VAULT, f"docs: journal session entry {day}", [rel])
    except Exception as err:  # noqa: BLE001 - the entry is written; only the commit failed
        return bob_runner.Outcome("partial", record=record, detail=f"commit: {type(err).__name__}: {err}")
    record["commit"] = res.get("sha")
    if res.get("status") not in ("pushed", "nothing"):
        return bob_runner.Outcome("partial", record=record, detail=f"commit {res.get('status')}")
    return bob_runner.Outcome("ok", record=record)


# --- full tier ------------------------------------------------------------------

def _last_runner_turn(transcript):
    last = None
    for i, entry in enumerate(handoff_record.main_thread(transcript)):
        content = (entry.get("message") or {}).get("content")
        texts = [content] if isinstance(content, str) else [
            b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text"]
        if entry.get("type") == "user" and any(handoff_record.is_runner_turn(t.strip()) for t in texts):
            last = i
    return last


def full_after(result):
    """ok needs a new handoff-record block after the injected turn; "commit": null or a denied tool is partial.

    A last attempt that fails falls back to a summary journal entry."""
    outcome = _full_outcome(result)
    if outcome.status == "failed" and result.entry.get("attempts", 0) >= bob_runner.MAX_ATTEMPTS:
        outcome.detail = "; ".join(filter(None, [outcome.detail, journal_fallback(result.entry["payload"])]))
    return outcome


def _full_outcome(result):
    outcome = bob_runner.default_outcome(result)
    if outcome.status == "failed":
        return outcome
    transcript = result.entry["payload"]["transcript"]
    record, turn = handoff_record.last_record(transcript), _last_runner_turn(transcript)
    if record is None or (turn is not None and record.index < turn):
        return bob_runner.Outcome("failed", detail="no new handoff-record block")
    outcome.record = record.data
    if outcome.status == "ok" and record.data.get("commit") is None:
        return bob_runner.Outcome("partial", record=record.data, detail="commit failed")
    return outcome


def journal_fallback(payload):
    """The last full attempt failed: write a summary journal entry so the session still shows up.

    Never over an existing entry (a manual /handoff's is richer). Returns a note for the outcome detail."""
    try:
        start = _start(payload)
        day = payload.get("date") or f"{start:%Y-%m-%d}"
        if vault_sync.has_journal_entry(VAULT, day, payload["session_id"]):
            return "journal entry already present"
        try:
            summary = fallback_summary(extract_transcript_text(payload["transcript"]) or "")
        except SummaryError as err:
            return f"journal fallback: summary call failed: {err}"
        out = write_fallback_entry({**payload, "date": day, "start": start.isoformat()}, summary)
        return "journal fallback written" + (f" ({out.detail})" if out.detail else "")
    except Exception as err:  # noqa: BLE001 - the run already failed; the fallback must not raise
        return f"journal fallback: {type(err).__name__}: {err}"


# --- line tier ------------------------------------------------------------------

def line_after(result):
    """Write the one-sentence journal entry. Never over an existing entry (a manual /handoff's is richer).

    A failed summary call is `failed` with the reason and writes nothing, so the runner retries."""
    payload = result.entry["payload"]
    try:
        start = _start(payload)
        day = payload.get("date") or f"{start:%Y-%m-%d}"
        if vault_sync.has_journal_entry(VAULT, day, payload["session_id"]):
            return bob_runner.Outcome("ok", detail="journal entry already present")
        summary = fallback_summary(extract_transcript_text(payload["transcript"]) or "", prompt=LINE_PROMPT)
        if not (summary or "").strip():
            return bob_runner.Outcome("failed", detail="empty summary")
        return write_fallback_entry({**payload, "date": day, "start": start.isoformat()}, summary, tier="line")
    except SummaryError as err:
        return bob_runner.Outcome("failed", detail=f"summary call failed: {err}")
    except Exception as err:  # noqa: BLE001 - a failed attempt is retried, not raised
        return bob_runner.Outcome("failed", detail=f"{type(err).__name__}: {err}")


# --- job interface (bob_runner) ----------------------------------------------------

def tier(payload, hint):
    if hint == "full":
        return hint
    env = {k: v for k, v in os.environ.items() if k not in ("BOB_RUNNER", TEST_ENV)}  # hook-time checks only
    return pick_tier(payload["transcript"], env=env)[0]


def seen(payload):
    """The last message someone typed in the session, by its id; None when there is none."""
    last = None
    for entry in handoff_record.main_thread(payload.get("transcript") or ""):
        if handoff_record.typed_text(entry) is not None:
            last = entry.get("uuid") or entry.get("timestamp") or last
    return last


def command(payload, tier):
    if tier == "line":
        return None  # in-process: after() makes the one Sonnet call and writes the entry
    # --resume finds a transcript only from the folder the session started in, which a session that
    # later moved into a worktree no longer reports as its cwd
    cwd = Path(_start_cwd(payload.get("transcript")) or payload.get("cwd") or ROOT)
    cwd = cwd if cwd.is_dir() else ROOT
    # A session in a linked worktree writes its handoff in the main checkout's vault
    vault = [] if VAULT.is_relative_to(cwd) else ["--add-dir", str(VAULT)]
    argv = ["claude", "-p", "--resume", payload["session_id"], INJECTED, *vault, "--model", "opus",
            "--permission-mode", "auto", "--permission-prompts", "none",
            "--output-format", "stream-json", "--verbose", "--max-turns", "80"]
    return bob_runner.Command(argv, cwd, FULL_TIMEOUT, pull_vault=True)


def after(result):
    return line_after(result) if result.tier == "line" else full_after(result)
