"""A short summary of a session: the transcript excerpt and the summary call. Standard library only.

Kept out of the runner and the handoff job so the hook's `off` mode (a short journal entry, no handoff)
survives a broken runner module. Guide: docs/handoffs.md
"""
import json
import os
import subprocess
import tempfile
from pathlib import Path

SUMMARY_MODEL = "claude-haiku-4-5-20251001"
CLAUDE_TIMEOUT = 120
# In every summary prompt: the journal entry is committed and pushed with nobody reading it first
PRIVACY = "Never quote or detail anything private; refer to it abstractly."


class SummaryError(Exception):
    """A summary call that returned no text; the message says why."""


def claude_print(prompt, model, timeout=CLAUDE_TIMEOUT, run=subprocess.run):
    """The text of a one-turn `claude -p` reply. Raises SummaryError with the reason.

    `claude -p` uses the login Claude Code already has, so no API key is needed. No tools, no settings (so no
    plugins or hooks), no saved session, and a temp cwd so the project's CLAUDE.md isn't loaded."""
    env = {**os.environ, "BOB_RUNNER": "1"}
    argv = ["claude", "-p", "--model", model, "--output-format", "json", "--no-session-persistence",
            "--tools", "", "--max-turns", "1", "--setting-sources", ""]
    try:
        proc = run(argv, input=prompt, capture_output=True, text=True, timeout=timeout, env=env,
                   cwd=tempfile.gettempdir())
    except (OSError, subprocess.SubprocessError) as err:
        raise SummaryError(f"{type(err).__name__}: {err}") from err
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise SummaryError(f"exit {proc.returncode}: {(proc.stderr or proc.stdout or 'no output').strip()[:200]}")
    if data.get("is_error") or proc.returncode:
        raise SummaryError(str(data.get("result") or data.get("subtype") or f"exit {proc.returncode}").strip()[:200])
    text = str(data.get("result") or "").strip()
    if not text:
        raise SummaryError("empty reply")
    return text


def extract_transcript_text(transcript_path):
    """Extract user and assistant text messages for LLM summarization."""
    path = Path(transcript_path)
    if not path.exists():
        return ""

    texts = []
    total_len = 0
    max_total = 30000
    max_per_msg = 500

    with open(path, "r") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            entry_type = entry.get("type")
            if entry_type not in ("user", "assistant"):
                continue

            msg = entry.get("message", {})
            role = msg.get("role", "")
            content = msg.get("content", "")

            # Extract text from content
            text = ""
            if isinstance(content, str):
                text = content.strip()
            elif isinstance(content, list):
                parts = []
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        parts.append(block.get("text", ""))
                text = "\n".join(parts).strip()

            if not text:
                continue

            # Truncate individual message
            if len(text) > max_per_msg:
                text = text[:max_per_msg] + "..."

            prefix = "User" if role == "user" else "Assistant"
            entry_text = f"{prefix}: {text}"

            if total_len + len(entry_text) > max_total:
                break
            texts.append(entry_text)
            total_len += len(entry_text)

    return "\n\n".join(texts)


def generate_summary(transcript_text, run=subprocess.run):
    """A 2-4 sentence session summary from Haiku, or None on failure."""
    try:
        return claude_print(
            "Summarize this Claude Code session in 2-4 sentences. "
            "Focus on what was accomplished, key decisions made, and outcomes. "
            f"Write in past tense, be concise. {PRIVACY}\n\n"
            f"<transcript>\n{transcript_text}\n</transcript>", SUMMARY_MODEL, run=run)
    except SummaryError:
        return None
