#!/usr/bin/env python3
"""Read a session transcript's handoff-record block and the work that came after it.

The one parser of the block, for the session-end hook and the runner's handoff job. A missing or unparseable
block means "no complete capture". The block's keys are in the handoff skill, Step 9. Guide: docs/handoffs.md
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path

RUNNER_MARK = "[bob-runner]"
COMPLETE_MARK = "handoff complete"  # matched case-insensitively: runs write "Handoff complete" too
BLOCK_RE = re.compile(r"```handoff-record[ \t]*\n(.*?)```", re.S)
# A run that fenced the block as plain JSON, keyed by its name. Any other JSON fence isn't a record
WRAPPED_RE = re.compile(r"```json[ \t]*\n(.*?)```", re.S)
WRAPPER_KEYS = ("handoff_record", "handoff-record")
# Other names unattended runs gave the written files; read as "files"
FILE_KEYS = ("handoff", "task_files", "tasks", "prompts")
# The runner's turn as plain text: Claude Code stores it so when the session doesn't have the skill
PLAIN_TURN_RE = re.compile(r"/(?:[\w-]+:)?handoff\s+" + re.escape(RUNNER_MARK))
ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.S)
COMMAND_RE = re.compile(r"<command-name>(\S+?)</command-name>")
# User-type entries Claude Code writes itself, not text someone typed
SYSTEM_PREFIXES = ("<task-notification>", "<local-command-", "<bash-stdout>", "<bash-stderr>")
# Built-in commands that manage the session rather than ask for work; skill commands still count
BUILTIN_COMMANDS = {"/clear", "/exit", "/quit", "/resume", "/compact", "/model", "/login", "/logout",
                    "/config", "/status", "/cost", "/help", "/fast", "/permissions", "/context"}


@dataclass
class Record:
    data: dict
    index: int  # position in main_thread()


@dataclass
class ToolUse:
    name: str
    input: dict


@dataclass
class Work:
    messages: list
    tool_uses: list


def main_thread(path):
    """User and assistant entries of the main conversation: no sidechains, no api-request copies."""
    try:
        f = open(path, errors="replace")
    except OSError:
        return
    with f:
        for line in f:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict) and entry.get("type") in ("user", "assistant") and not entry.get("isSidechain"):
                yield entry


def _blocks(entry, kind):
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if kind == "text" else []
    return [b for b in content or [] if isinstance(b, dict) and b.get("type") == kind]


def is_runner_turn(text):
    args = ARGS_RE.search(text)
    return (text.startswith(RUNNER_MARK) or bool(PLAIN_TURN_RE.match(text))
            or bool(args and args.group(1).lstrip().startswith(RUNNER_MARK)))


def typed_text(entry):
    """The text of a message the user typed, or None (assistant, meta, tool results, a compaction's recap,
    interrupts, runner turns)."""
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isCompactSummary"):
        return None
    text = next((b.get("text", "").strip() for b in _blocks(entry, "text") if b.get("text", "").strip()), "")
    if not text or "[Request interrupted" in text or is_runner_turn(text) or text.startswith(SYSTEM_PREFIXES):
        return None
    command = COMMAND_RE.search(text)
    if command and command.group(1) in BUILTIN_COMMANDS:
        return None
    return text


def record_in(entry):
    """The block's data when this assistant entry is a "Handoff Complete" message ending in a JSON object block, else None."""
    if entry.get("type") != "assistant":
        return None
    found = None
    for block in _blocks(entry, "text"):
        text = block.get("text", "")
        for pattern, wrapped in ((BLOCK_RE, False), (WRAPPED_RE, True)):
            # Only the block that ends a "Handoff Complete" message; an example quoted in chat doesn't count
            m = next((m for m in pattern.finditer(text) if not text[m.end():].strip()), None)
            if m is None or COMPLETE_MARK not in text[:m.start()].lower():
                continue
            data = parse_block(m.group(1))
            if wrapped:
                data = next((data[k] for k in WRAPPER_KEYS if k in data), None) if isinstance(data, dict) else None
            if isinstance(data, dict):
                found = normalize(data)
    return found


def normalize(data):
    """The block with every written file listed under "files", vault-relative, whatever keys the run used."""
    if not any(k in data for k in ("files", *FILE_KEYS)):
        return data
    files = []
    for key in ("files", *FILE_KEYS):
        value = data.get(key)
        for rel in [value] if isinstance(value, str) else value if isinstance(value, list) else []:
            if isinstance(rel, str) and rel and (rel := rel.removeprefix("vault/")) not in files:
                files.append(rel)
    return {**data, "files": files}


def parse_block(body):
    """The block's JSON, or its YAML when a run wrote that instead (read only if PyYAML is installed).
    YAML scalars stay strings, so an all-digit sha isn't read as a number."""
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        pass
    try:
        import yaml
        data = yaml.load(body, Loader=yaml.BaseLoader)
    except Exception:  # noqa: BLE001 - no PyYAML, or not YAML either: no record
        return None
    return {k: None if v in ("null", "~", "") else v for k, v in data.items()} if isinstance(data, dict) else None


def last_record(path):
    """The last handoff-record block that ends a "Handoff Complete" assistant message and holds a JSON object, or None."""
    found = None
    for i, entry in enumerate(main_thread(path)):
        data = record_in(entry)
        if data is not None:
            found = Record(data, i)
    return found


def work_after(path, record=None):
    """The user's messages and the assistant's tool uses after `record` (the whole session when None)."""
    work = Work([], [])
    for i, entry in enumerate(main_thread(path)):
        if record is not None and i <= record.index:
            continue
        if (text := typed_text(entry)) is not None:
            work.messages.append(text)
        if entry.get("type") == "assistant":
            work.tool_uses += [ToolUse(b.get("name", ""), b.get("input") or {}) for b in _blocks(entry, "tool_use")]
    return work
