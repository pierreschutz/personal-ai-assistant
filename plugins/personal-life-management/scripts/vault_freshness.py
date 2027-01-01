#!/usr/bin/env python3
"""Generate the live-file freshness table in vault/planning/current-state.md.

A live file is any vault markdown file whose frontmatter carries both `as_of`
and `refresh` (convention: guides/vault-playbook.md, "Live files").
`refresh` is one of:

  weekly | monthly | quarterly   stale 14 days / 6 weeks / 4 months past as_of
  event                          stale on `review_by: YYYY-MM-DD` if set, else never by date
  YYYY-MM-DD (legacy)            stale on that date; new files use event + review_by
  anything else (legacy)         event-driven, never stale by date

The table is written between the markers below; everything else in the index is
hand-written and left alone. Writing it also bumps the index's own `as_of`,
because the index is live and a regeneration is exactly its refresh.

The table shows status and due date rather than "N days over", so the block only
changes when a file's as_of changes, a file is added or removed, or one crosses
its due date. That keeps `--check` quiet between real changes.

`scan()` is the shared scanner. The session start hook (session-preflight.py) also calls
`refresh()`, so the table stays current without anyone running this script; it
rewrites the block only when it differs and leaves the commit to the session.

Usage:
    vault_freshness.py [--check] [--date YYYY-MM-DD] [--vault PATH]

    (no flag)  rewrite the generated block in current-state.md
    --check    write nothing; exit 1 if the block is out of date or any live
               file is stale, listing why
"""

import argparse
import calendar
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

BEGIN = "<!-- BEGIN GENERATED: freshness -->"
END = "<!-- END GENERATED: freshness -->"
INDEX = Path("planning") / "current-state.md"
SKIP_DIRS = {"archive", ".obsidian", ".git", ".trash"}
WINDOWS = {"weekly": timedelta(days=14), "monthly": timedelta(weeks=6)}
DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
CONFLICT = re.compile(r"(?m)^<<<<<<< ")  # git's opening marker: the file is waiting for a person


def default_vault() -> Path:
    project = os.environ.get("CLAUDE_PROJECT_DIR")
    if project:
        return Path(project) / "vault"
    return Path(__file__).resolve().parents[3] / "vault"


@dataclass
class LiveFile:
    path: str  # vault-relative, forward slashes
    domain: str
    as_of: date
    refresh: str
    due: date | None  # None = event-driven
    stale: bool


def add_months(d: date, months: int) -> date:
    month = d.month - 1 + months
    year, month = d.year + month // 12, month % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def parse_date(value: str) -> date | None:
    m = DATE.search(value)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y-%m-%d").date()
    except ValueError:
        return None


def stale_after(refresh: str, as_of: date, review_by: str = "") -> date | None:
    """The first day the file counts as stale, or None if event-driven."""
    key = refresh.strip().lower()
    if key in WINDOWS:
        return as_of + WINDOWS[key]
    if key == "quarterly":
        return add_months(as_of, 4)
    if key == "event":
        return parse_date(review_by) if review_by else None
    return parse_date(key)


def frontmatter(path: Path) -> dict[str, str]:
    """Top-level scalar keys of the leading YAML block. Enough for as_of/refresh."""
    try:
        with path.open(encoding="utf-8") as fh:
            if fh.readline().strip() != "---":
                return {}
            fields = {}
            for line in fh:
                if line.strip() == "---":
                    return fields
                m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*?)\s*$", line)
                if m:
                    fields[m.group(1)] = m.group(2).strip("'\"")
    except (OSError, UnicodeDecodeError):
        pass
    return {}


def scan(vault: Path, today: date) -> list[LiveFile]:
    found = []
    for root, dirs, files in os.walk(vault):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith("_")]
        for name in files:
            if not name.endswith(".md"):
                continue
            path = Path(root) / name
            rel = path.relative_to(vault)
            if rel == INDEX:
                continue
            fm = frontmatter(path)
            if not fm.get("as_of") or not fm.get("refresh"):
                continue
            as_of = parse_date(fm["as_of"])
            if as_of is None:
                continue
            due = stale_after(fm["refresh"], as_of, fm.get("review_by", ""))
            found.append(
                LiveFile(
                    path=rel.as_posix(),
                    domain=rel.parts[0] if len(rel.parts) > 1 else "",
                    as_of=as_of,
                    refresh=fm["refresh"],
                    due=due,
                    stale=due is not None and today >= due,
                )
            )
    found.sort(key=lambda f: (not f.stale, f.due or date.max, f.path))
    return found


def render(entries: list[LiveFile]) -> str:
    rows = [
        "| File | Domain | as_of | refresh | Due | Status |",
        "|---|---|---|---|---|---|",
    ]
    for f in entries:
        link = f"[[{f.path[:-3]}]]"
        due = f.due.isoformat() if f.due else "event-driven"
        status = "**STALE**" if f.stale else "OK"
        rows.append(f"| {link} | {f.domain} | {f.as_of} | {f.refresh} | {due} | {status} |")
    stale = sum(f.stale for f in entries)
    rows.append("")
    rows.append(
        f"{len(entries)} live files, {stale} stale. "
        "Generated by `vault_freshness.py` — edit the files' frontmatter, not this table."
    )
    return "\n".join(rows)


def replace_block(text: str, block: str) -> str:
    start, end = text.find(BEGIN), text.find(END)
    if start == -1 or end == -1 or end < start:
        raise ValueError(f"markers {BEGIN!r} / {END!r} not found in order")
    return text[: start + len(BEGIN)] + "\n" + block + "\n" + text[end:]


def current_block(text: str) -> str | None:
    start, end = text.find(BEGIN), text.find(END)
    if start == -1 or end == -1 or end < start:
        return None
    return text[start + len(BEGIN) : end].strip("\n")


def set_as_of(text: str, today: date) -> str:
    if not text.startswith("---\n"):
        return text
    close = text.find("\n---", 4)
    head, rest = text[:close], text[close:]
    head, n = re.subn(r"(?m)^as_of:.*$", f"as_of: {today}", head)
    return head + rest if n else text


def conflicted(text: str) -> bool:
    """Whether the index holds conflict markers. Writing it then would edit both sides: set_as_of
    rewrites every `as_of:` line, so two different sides came out identical."""
    return bool(CONFLICT.search(text))


def refresh(vault: Path, today: date, entries: list[LiveFile] | None = None) -> bool:
    """Rewrite the freshness block (and bump the index's as_of) if it is out of date.

    Returns True when the index was written. A missing index, missing markers or
    a merge conflict return False and write nothing; a write error propagates to the caller.
    """
    index = vault / INDEX
    if not index.is_file():
        return False
    text = index.read_text(encoding="utf-8")
    block = render(scan(vault, today) if entries is None else entries)
    if conflicted(text) or current_block(text) in (None, block):
        return False
    index.write_text(set_as_of(replace_block(text, block), today), encoding="utf-8")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--date", help="YYYY-MM-DD (default: today)")
    ap.add_argument("--vault", type=Path, default=default_vault())
    args = ap.parse_args()

    today = datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else date.today()
    index = args.vault / INDEX
    if not index.exists():
        print(f"Index not found: {index}", file=sys.stderr)
        return 2

    entries = scan(args.vault, today)
    block = render(entries)
    text = index.read_text(encoding="utf-8")

    if args.check:
        problems = []
        if current_block(text) != block:
            problems.append(f"{INDEX.as_posix()}: freshness table out of date (run vault_freshness.py)")
        for f in entries:
            if f.stale:
                problems.append(f"stale: {f.path} (as_of {f.as_of}, refresh {f.refresh}, due {f.due})")
        print("\n".join(problems) if problems else f"OK: {len(entries)} live files, none stale")
        return 1 if problems else 0

    if conflicted(text):
        print(f"{index}: conflict markers, resolve them first", file=sys.stderr)
        return 2
    try:
        new = replace_block(text, block)
    except ValueError as exc:
        print(f"{index}: {exc}", file=sys.stderr)
        return 2
    new = set_as_of(new, today)
    if new != text:
        index.write_text(new, encoding="utf-8")
    stale = sum(f.stale for f in entries)
    print(f"{index}: {len(entries)} live files, {stale} stale")
    return 0


if __name__ == "__main__":
    sys.exit(main())
