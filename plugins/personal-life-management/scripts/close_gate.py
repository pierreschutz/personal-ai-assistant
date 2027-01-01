#!/usr/bin/env python3
"""Close gate: list what is still open in a task file's `## Pending` before a ticket closes.

  close_gate.py PS-N [--vault DIR]

Prints the open items, the count of done ones and the task file's `## Next step`. Exit 1 when items are
open, 0 otherwise (also with no task file or no Pending section), 2 when the vault itself is missing. The
default vault is the main checkout's, so it works from a worktree. The Linear hook (`linear-save-issue.py`) calls
`pending()` to refuse a move to Done or Canceled while items are open.
"""
import argparse
import os
import re
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
OPEN = re.compile(r"^\s*[-*] \[ \]\s*(.*)$")
TICKED = re.compile(r"^\s*[-*] \[[xX]\]\s*(.*)$")
BULLET = re.compile(r"^\s*[-*]\s+(.*)$")
STRUCK = re.compile(r"^\s*(?:[-*]\s+)?~~")
NONE_TEXT = re.compile(r"^(none|n/a|—)(?!\w)", re.IGNORECASE)


def default_vault(root: str = REPO_ROOT) -> str:
    """The vault of the main checkout, also from a linked worktree (which has no vault/ of its own)."""
    try:
        out = subprocess.run(["git", "-C", root, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             capture_output=True, text=True, timeout=5, check=True).stdout.strip()
        if out:
            return os.path.join(os.path.dirname(out.rstrip("/")), "vault")
    except (OSError, subprocess.SubprocessError):
        pass
    return os.path.join(root, "vault")


def section(text: str, heading: str) -> list[str]:
    """Lines under `## heading`, up to the next `## ` heading."""
    lines, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip().lower() == heading.lower()
            continue
        if inside:
            lines.append(line)
    return lines


def pending(task_text: str) -> tuple[list[str], list[str]]:
    """(open, done) items of the `## Pending` section.

    Open: `- [ ] x`, or a plain `-` / `*` bullet (nested ones too) unless its text starts with none / — / n/a.
    Done: `- [x]`, a ~~struck~~ line (also struck text after the box) and a none-bullet. Lines in ``` fences
    and non-bullet continuation lines are ignored.
    """
    open_items, done = [], []
    fenced = False
    for line in section(task_text, "Pending"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        if m := TICKED.match(line):
            done.append(m.group(1).strip())
        elif m := OPEN.match(line):
            text = m.group(1).strip()
            (done if STRUCK.match(text) else open_items).append(text)
        elif STRUCK.match(line):
            done.append(line.strip())
        elif m := BULLET.match(line):
            text = m.group(1).strip()
            (done if NONE_TEXT.match(text) else open_items).append(text)
    return open_items, done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ticket")
    ap.add_argument("--vault", default=None)
    args = ap.parse_args(argv)
    vault = args.vault or default_vault()
    if not os.path.isdir(vault):
        print(f"no vault at {vault}: pass --vault")
        return 2
    path = os.path.join(vault, "tasks", f"{args.ticket}.md")
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, ValueError):
        print(f"{args.ticket}: no readable task file at {path}; nothing to check.")
        return 0
    open_items, done = pending(text)
    if open_items:
        print(f"{args.ticket}: {len(open_items)} open in ## Pending:")
        for item in open_items:
            print(f"- [ ] {item}")
    else:
        print(f"{args.ticket}: no open items in ## Pending.")
    print(f"{len(done)} done")
    nxt = "\n".join(section(text, "Next step")).strip()
    if nxt:
        print(f"\n## Next step\n{nxt}")
    return 1 if open_items else 0


if __name__ == "__main__":
    sys.exit(main())
