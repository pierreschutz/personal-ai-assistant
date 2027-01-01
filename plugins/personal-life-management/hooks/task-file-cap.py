#!/usr/bin/env python3
"""PreToolUse hook on Write/Edit/MultiEdit of vault/tasks/PS-<n>.md.

Task files are capped at 400 words (`wc -w`, frontmatter included), so that reading one at the start of a
session stays cheap. This denies a write that would leave one over the cap. An edit to a file that is
already over the cap passes if it doesn't make the file longer, so a trim or a tick is never blocked.
Fails open: any error allows the call and prints nothing.
"""
import json
import re
import sys

CAP = 400
TASK_RE = re.compile(r"(^|/)vault/tasks/PS-\d+\.md$")


def _count(text):
    return len(text.split())


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _apply(text, edit):
    old, new = edit.get("old_string", ""), edit.get("new_string", "")
    if not old or old not in text:
        return None
    return text.replace(old, new) if edit.get("replace_all") else text.replace(old, new, 1)


def _resulting_text(tool_name, tool_input):
    """Text the file will hold after the call, or None when it can't be known."""
    path = tool_input.get("file_path", "")
    if not TASK_RE.search(path):
        return None
    if tool_name == "Write":
        return tool_input.get("content", "")
    text = _read(path)
    edits = tool_input.get("edits") if tool_name == "MultiEdit" else [tool_input]
    for edit in edits or []:
        text = _apply(text, edit)
        if text is None:
            return None
    return text


def words_after(tool_name, tool_input):
    text = _resulting_text(tool_name, tool_input)
    return None if text is None else _count(text)


def decide(tool_name, tool_input):
    after = words_after(tool_name, tool_input)
    if after is None or after <= CAP:
        return None
    if tool_name != "Write":
        before = _count(_read(tool_input["file_path"]))
        if after <= before:  # trimming, or editing in place, an already-over-cap file
            return None
    return (f"This would leave the task file at {after} words; the cap is {CAP} (`wc -w`, frontmatter "
            f"included). Trim first: keep what the next session needs, cut how it got there, "
            f"then write once.")


def main():
    try:
        data = json.load(sys.stdin)
        reason = decide(data.get("tool_name", ""), data.get("tool_input") or {})
    except Exception:
        return 0
    if reason:
        json.dump({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": reason}}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
