#!/usr/bin/env python3
"""Print what Bob reads at the start of a session, in one shot.

It is four documents:

  1. vault/life/alex-brief.md
  2. vault/planning/current-state.md  (the live index of per-domain state files)
  3. the candidate tickets recent handoffs left for Alex to decide (open_items.py), and the newest
     handoffs by name
  4. today's journal entries, vault/notes/journal/YYYY-MM-DD/, if there are any

The primary way to load them is four `Read` calls. This script is the optional
one-Bash-call alternative: same content, one round trip, with the wikilinks in
current-state.md already resolved to real paths so nothing has to be guessed.

Usage:
    session_start_bundle.py [--date YYYY-MM-DD] [--handoffs N] [--items N] [--states]

    --date      pretend today is this date (default: the real today)
    --handoffs  how many recent handoffs to list (default 5; paths only, newest filename first)
    --items     how many candidate tickets to print (default 25)
    --states    also print the full content of the per-domain state files that
                current-state.md links to (useful when planning). Off by default:
                most sessions only need the ones on their topic.
"""

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_items  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import vault_sync  # noqa: E402

VAULT = Path(__file__).resolve().parents[3] / "vault"
JOURNAL_LAST = 6  # newest entries shown; the rest are named, not inlined
JOURNAL_MAX_CHARS = 6000  # about 1.5k tokens

WIKILINK = re.compile(r"\[\[([^\]|#]+)")
GENERATED = re.compile(r"<!-- BEGIN GENERATED.*?<!-- END GENERATED[^>]*-->", re.S)


def read(path: Path) -> str:
    try:
        return path.read_text()
    except OSError as exc:
        return f"(could not read {path}: {exc})"


def banner(title: str, path: Path | None = None) -> str:
    location = f"\n{path}" if path else ""
    return f"\n{'=' * 78}\n{title}{location}\n{'=' * 78}\n"


def resolve_wikilinks(text: str, vault: Path) -> list[Path]:
    """Map [[target]] names in current-state.md to files under the vault.

    Targets come in two shapes: a bare note name (`current-focus`) and a
    vault-relative path (`planning/current-focus`).
    """
    # The generated freshness table links every live file; it's data, not the
    # curated list, so leave it out.
    text = GENERATED.sub("", text)
    resolved, seen = [], set()
    for raw in WIKILINK.findall(text):
        target = raw.strip()
        if not target or target in seen:
            continue
        seen.add(target)

        direct = vault / f"{target}.md"
        if direct.exists():
            resolved.append(direct)
            continue

        name = f"{Path(target).name}.md"
        matches = sorted(p for p in vault.rglob(name) if p.is_file())
        if matches:
            resolved.append(matches[0])
    return resolved


def recent_handoffs(vault: Path, count: int) -> list[Path]:
    handoff_dir = vault / "session-handoffs"
    if not handoff_dir.is_dir():
        return []
    # By filename date: editing an old handoff (a struck item) must not make it "recent"
    return sorted((p for p in handoff_dir.glob("[0-9]*.md") if p.is_file()), reverse=True)[:count]


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--date", help="YYYY-MM-DD (default: today)")
    ap.add_argument("--handoffs", type=int, default=5)
    ap.add_argument("--items", type=int, default=25)
    ap.add_argument("--states", action="store_true")
    ap.add_argument("--vault", type=Path, default=VAULT)
    args = ap.parse_args()

    vault = args.vault
    if not vault.is_dir():
        print(f"Vault not found at {vault}", file=sys.stderr)
        return 1

    if args.date:
        try:
            today = datetime.strptime(args.date, "%Y-%m-%d")
        except ValueError:
            print(f"Bad --date {args.date!r}, expected YYYY-MM-DD", file=sys.stderr)
            return 1
    else:
        today = datetime.now()
    date_str = today.strftime("%Y-%m-%d")

    out = [f"Session-start bundle for {date_str} — vault: {vault}"]

    # 1. Durable identity
    brief = vault / "life" / "alex-brief.md"
    out.append(banner("1. alex-brief.md — durable identity", brief))
    out.append(read(brief))

    # 2. The state index, plus its resolved links
    state_index = vault / "planning" / "current-state.md"
    index_text = read(state_index)
    out.append(banner("2. current-state.md — live index", state_index))
    out.append(index_text)

    linked = resolve_wikilinks(index_text, vault)
    if linked:
        out.append(banner("2b. Per-domain state files linked from current-state.md"))
        out.append("\n".join(f"- {p}" for p in linked))
        out.append(
            "\nRead the ones relevant to this session's topic "
            "(all of them when planning; re-run with --states to inline them)."
        )
        if args.states:
            for path in linked:
                out.append(banner(f"2b. {path.name}", path))
                out.append(read(path))

    # 3. Candidate tickets across recent handoffs, then where the newest handoffs are
    out.append(banner("3. candidate tickets in recent handoffs"))
    try:
        out.append(open_items.render(open_items.gather(vault, today.date(), 14), 14, args.items))
    except Exception as exc:  # noqa: BLE001 - the rest of the bundle still prints
        out.append(f"(open_items.py failed: {exc})")
    handoffs = recent_handoffs(vault, args.handoffs)
    out.append("\nNewest handoffs, read the one this session continues:\n" + (
        "\n".join(f"- {p}" for p in handoffs) or "- none"))

    # 4. Today's journal: the newest entries, capped; older ones are one command away
    entries = vault_sync.day_entries(vault, date_str)
    if entries:
        hidden = max(0, len(entries) - JOURNAL_LAST)
        note = (f"\n\n({hidden} earlier entries: python3 scripts/journal.py show --day {date_str})"
                if hidden else "")
        out.append(banner(f"4. today's journal ({date_str})", vault / "notes" / "journal" / date_str))
        out.append(vault_sync.render_day(vault, date_str, last=JOURNAL_LAST,
                                         max_chars=JOURNAL_MAX_CHARS - len(note)) + note)
    else:
        out.append(
            banner(f"4. today's journal ({date_str}) — not written yet")
            + "Journals have gaps; a missing one is normal and not worth remarking on.\n"
        )

    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
