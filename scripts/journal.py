#!/usr/bin/env python3
"""Journal entries, one file per session.

    journal.py [--vault DIR] write --day D --time HH:MM --session ID --file F [--sensitive]
    journal.py [--vault DIR] note --day D --time HH:MM --slug KEBAB --file F [--sensitive]
    journal.py [--vault DIR] show --day D [--last N]
    journal.py [--vault DIR] show --since YYYY-MM-DD
    journal.py [--vault DIR] show --days N

`write` is the session's entry (D = the session's START day; a handoff rewrites it). `note` is a note that
belongs to no session (a phone call, an errand): its own file, never replaced by a handoff. Both print the
vault-relative path; commit it with vault-commit. `--sensitive` (or a leading `sensitive: true` frontmatter
block in F) marks the file sensitive: Bob never quotes it elsewhere. `show --since` prints every calendar
day from that date through today; `show --days N` the N most recent days that have entries (not calendar
days). Both oldest first. Layout and legacy day files: vault_sync.day_entries.
"""
import argparse
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vault_sync  # noqa: E402


def journal_days(vault):
    folder = Path(vault) / "notes" / "journal"
    return sorted({m.group(1) for p in folder.iterdir() if (m := re.fullmatch(r"(\d{4}-\d{2}-\d{2})(?:\.md)?", p.name))}) \
        if folder.is_dir() else []


def recent_days(vault, n):
    days = journal_days(vault)
    return days[-n:] if n > 0 else []


def days_since(vault, since, today=None):
    end = (today or date.today()).isoformat()
    return [d for d in journal_days(vault) if since.isoformat() <= d <= end]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vault", default=str(vault_sync.DEFAULT_VAULT))
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("--day", required=True)
    w.add_argument("--time", required=True)
    w.add_argument("--session", required=True)
    w.add_argument("--file", required=True)
    w.add_argument("--sensitive", action="store_true")
    n = sub.add_parser("note")
    n.add_argument("--day", required=True)
    n.add_argument("--time", required=True)
    n.add_argument("--slug", required=True)
    n.add_argument("--file", required=True)
    n.add_argument("--sensitive", action="store_true")
    sh = sub.add_parser("show")
    sh.add_argument("--day")
    sh.add_argument("--days", type=int)
    sh.add_argument("--since", type=date.fromisoformat, help="YYYY-MM-DD: calendar days from it through today")
    sh.add_argument("--last", type=int)
    a = ap.parse_args(argv)
    vault = Path(a.vault)
    if a.cmd in ("write", "note"):
        if not (vault / "notes" / "journal").is_dir():
            print(f"no vault at {vault}: pass --vault <repo>/vault", file=sys.stderr)
            return 2
        text = sys.stdin.read() if a.file == "-" else Path(a.file).read_text()
        try:
            if a.cmd == "write":
                path = vault_sync.write_journal_entry(vault, a.day, a.session, text, a.time, sensitive=a.sensitive)
            else:
                path = vault_sync.write_journal_note(vault, a.day, a.time, a.slug, text, sensitive=a.sensitive)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
        print(path.relative_to(vault))
        return 0
    if sum(x is not None for x in (a.day, a.days, a.since)) != 1:
        ap.error("show needs exactly one of --day, --days or --since")
    days = [a.day] if a.day else days_since(vault, a.since) if a.since else recent_days(vault, a.days)
    parts = []
    for d in days:
        body = vault_sync.render_day(vault, d, last=a.last)
        if body:
            parts.append(body if a.day else f"# {d}\n\n{body}")
    print("\n\n".join(parts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
