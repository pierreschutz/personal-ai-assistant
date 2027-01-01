#!/usr/bin/env python3
"""Candidate tickets left in dated handoffs, and stale starter prompts.

    open_items.py list [--days 14] [--show 40] [--json]
    open_items.py close REF [REF…] --why "how it was settled"
    open_items.py prompts [--days 14] [--all] [--json] [--no-linear]
    open_items.py close-prompt PATH [PATH…] --why "why nobody should start it"

Handoffs don't hold tasks: a real task becomes a Linear ticket, which needs Alex's yes. A handoff
that couldn't ask (an unattended run, or a session Alex left before answering) lists them as `- [ ]`
bullets under `## Candidate tickets` in vault/session-handoffs/<date>-<name>.md.
`list` prints the unsettled ones of the last --days days, newest handoff first, repeats merged; the next
session asks Alex once and strikes each. Old `Next Steps` / `Open` sections are not listed.

REF is <handoff>:<line> as printed by list. close strikes exactly those lines and prints the
vault-relative files to commit; it refuses all of them if any isn't an open item. It also takes a line
from an old open-item section (a `- [ ]` box, or a bullet under Next Steps, Open, Next or What's Next),
for handoffs written before the change.

prompts lists the stale starter prompts (tasks/PS-N.prompt.md, session-handoffs/prompts/*.md): not marked
finished, and either the ticket is closed in Linear or the prompt is older than --days. `--all` adds the
other open ones. close-prompt sets `status: used` and records why; it refuses all of them if any isn't an
open prompt.
"""
import argparse
import json
import os
import re
import sys
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
VAULT = ROOT / "vault"
NAME = re.compile(r"^(\d{4})(\d{2})(\d{2})-\d{4}-[\w.-]+$")
HEADING = re.compile(r"^#{2,}\s+(.*)")
OPEN_HEADING = re.compile(r"^(next steps|open|open items|next|what's next)\b", re.I)  # in older handoffs; close only
CANDIDATE_HEADING = re.compile(r"^candidate tickets\b", re.I)
ITEM = re.compile(r"^(\s*- )(\[[ xX]\] )?(.*\S)\s*$")
STRUCK = re.compile(r"^~~.*?~~")
NOTHING = re.compile(r"^(none|n/a|nothing)\b", re.I)
TICKET = re.compile(r"(?<!P-)\bPS-(\d+)\b")  # P-PS-3 is a project
CLOSED = {"completed", "canceled", "duplicate"}
SIMILAR = 0.75
CLOSE_HINT = 'open_items.py close <ref> [<repeat refs>] --why "created PS-N | listed in current-focus | comment on PS-N | dropped | asked YYYY-MM-DD, no answer"'
PROMPT_TICKET = re.compile(r"^(PS-\d+)\b")
# session-preflight.py and task-file-pointer.py use the same words
FINISHED = re.compile(r"^status:\s*['\"]?(?:used|done|closed|complete|superseded)['\"]?\s*$", re.M)
STATUS = re.compile(r"^status:.*$", re.M)
CREATED = re.compile(r"^created:\s*['\"]?(\d{4}-\d{2}-\d{2})", re.M)
LINEAR_TIMEOUT = 5
MAX_TEXT = 220


class Refused(Exception):
    """A reference isn't an open item or prompt; nothing was written."""


@dataclass
class Item:
    ref: str
    day: str
    text: str
    also: list = field(default_factory=list)


@dataclass
class Prompt:
    path: str
    age: int | None
    ticket: str | None
    closed: bool = False


def tickets(text):
    return sorted({f"PS-{n}" for n in TICKET.findall(text)}, key=lambda t: int(t[3:]))


def _lines(path, legacy):
    """(line number, text) of each unsettled bullet under Candidate tickets; with legacy, also old open items."""
    section = None
    for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
        if h := HEADING.match(line):
            section = "candidate" if CANDIDATE_HEADING.match(h.group(1)) else "open" if OPEN_HEADING.match(h.group(1)) else None
            continue
        m = ITEM.match(line)
        if not m or line[:1].isspace() and not m.group(2):
            continue
        box, text = m.group(2), m.group(3)
        if box and box.strip().lower() == "[x]":
            continue
        if not (section == "candidate" or legacy and (box or section == "open")):
            continue
        if not STRUCK.match(text) and not NOTHING.match(text):
            yield n, text


def candidate_lines(path):
    return _lines(path, legacy=False)


def open_lines(path):
    """Candidates plus the open items of an older handoff: what close accepts."""
    return _lines(path, legacy=True)


def scan(vault, today, days):
    """Candidate tickets of the last `days` days, newest handoff first."""
    out = []
    since = today - timedelta(days=days)
    for path in sorted((vault / "session-handoffs").glob("*.md"), reverse=True):
        m = NAME.match(path.stem)
        if not m or not since <= (day := date(*map(int, m.groups()))) <= today:
            continue
        out += [Item(f"{path.stem}:{n}", day.isoformat(), text) for n, text in candidate_lines(path)]
    return out


def merge(items):
    """Near-identical items naming the same tickets become one, under the newest reference."""
    out = []
    for item in items:
        key = " ".join(re.findall(r"[a-z0-9]+", item.text.lower()))
        for kept, kept_key in out:
            if tickets(kept.text) == tickets(item.text) and SequenceMatcher(None, kept_key, key).ratio() >= SIMILAR:
                kept.also.append(item.ref)
                break
        else:
            out.append((item, key))
    return [item for item, _ in out]


def linear_states(ids):
    """{ticket: state type}, or None when the key or the API is unavailable."""
    key = os.environ.get("LINEAR_API_KEY")
    if not key:
        return None
    states = {}
    try:
        for i in range(0, len(ids), 100):
            numbers = ",".join(t[3:] for t in ids[i:i + 100])
            query = ('{issues(first:100,filter:{team:{key:{eq:"PS"}},number:{in:[%s]}})'
                     "{nodes{identifier state{type}}}}" % numbers)
            req = urllib.request.Request("https://api.linear.app/graphql", json.dumps({"query": query}).encode(),
                                         {"Content-Type": "application/json", "Authorization": key})
            with urllib.request.urlopen(req, timeout=LINEAR_TIMEOUT) as resp:
                for node in json.load(resp)["data"]["issues"]["nodes"]:
                    states[node["identifier"]] = node["state"]["type"]
    except Exception:  # noqa: BLE001 - offline or an API change: show everything instead
        return None
    return states


def gather(vault, today, days):
    """Candidate tickets, repeats merged."""
    return merge(scan(vault, today, days))


def line_for(item):
    text = item.text if len(item.text) <= MAX_TEXT else item.text[:MAX_TEXT - 1] + "…"
    also = f" (+{len(item.also)} repeat: {', '.join(item.also)})" if item.also else ""
    return f"- {text}  [{item.ref}]{also}"


def render(items, days, show):
    if not items:
        return f"No candidate tickets in handoffs of the last {days} days."
    lines = [f"{len(items)} candidate ticket(s) in handoffs of the last {days} days, newest first. Ask Alex once "
             f"which to create (or comment on an existing ticket), then strike every one asked, answered or not: {CLOSE_HINT}."]
    day = None
    for item in items[:show]:
        if item.day != day:
            day = item.day
            lines.append(f"\n{day}")
        lines.append(line_for(item))
    if len(items) > show:
        lines.append(f"\n{len(items) - show} more: --show {len(items)}")
    return "\n".join(lines)


def close(vault, refs, why, today):
    """Strike each referenced item. Returns the vault-relative files changed."""
    by_file = {}
    for ref in refs:
        name, _, line = ref.rpartition(":")
        path = vault / "session-handoffs" / f"{name}.md"
        if not NAME.match(name) or not line.isdigit() or not path.is_file():
            raise Refused(f"not an item reference: {ref}")
        if int(line) not in dict(open_lines(path)):
            raise Refused(f"no open item at {ref}; list again, lines may have moved")
        by_file.setdefault(path, set()).add(int(line))
    for path, numbers in by_file.items():
        lines = path.read_text(errors="replace").splitlines(keepends=True)
        for n in numbers:
            m = ITEM.match(lines[n - 1].rstrip("\n"))
            box = "[x] " if m.group(2) else ""
            lines[n - 1] = f"{m.group(1)}{box}~~{m.group(3).replace('~~', '')}~~ Done {today:%Y-%m-%d}: {why}\n"
        path.write_text("".join(lines))
    return [p.relative_to(vault).as_posix() for p in by_file]


def frontmatter(text):
    """The frontmatter body, or None when the file has none."""
    if not text.startswith("---\n"):
        return None
    head, sep, _ = text[4:].partition("\n---")
    return head if sep else None


def open_prompts(vault, today):
    """Starter prompts not marked finished, oldest first."""
    out = []
    paths = [*(vault / "tasks").glob("*.prompt.md"), *(vault / "session-handoffs" / "prompts").glob("*.md")]
    for path in paths:
        head = frontmatter(path.read_text(errors="replace"))
        if head is None or FINISHED.search(head):
            continue
        created = CREATED.search(head)
        age = (today - date.fromisoformat(created.group(1))).days if created else None
        m = PROMPT_TICKET.match(path.name) or re.search(r"^ticket:\s*['\"]?(PS-\d+)", head, re.M)
        out.append(Prompt(path.relative_to(vault).as_posix(), age, m.group(1) if m else None))
    return sorted(out, key=lambda p: (-(p.age if p.age is not None else 10**6), p.path))


def gather_prompts(vault, today, linear=True):
    """(open prompts with `closed` filled in, Linear was read)."""
    prompts = open_prompts(vault, today)
    ids = sorted({p.ticket for p in prompts if p.ticket}, key=lambda t: int(t[3:]))
    states = (linear_states(ids) if ids else {}) if linear else None
    for p in prompts:
        p.closed = (states or {}).get(p.ticket) in CLOSED
    return prompts, states is not None


def stale(prompt, days):
    return prompt.closed or prompt.age is None or prompt.age > days


def render_prompts(prompts, days, show_all, checked):
    picked = [p for p in prompts if show_all or stale(p, days)]
    head = (f"{sum(stale(p, days) for p in prompts)} stale of {len(prompts)} open starter prompt(s): "
            f"ticket closed, or older than {days} days.")
    if not checked:
        head += " Linear not checked, so closed tickets aren't marked."
    lines = [head]
    for p in picked:
        age = "no created date" if p.age is None else f"{p.age}d"
        closed = f", {p.ticket} closed" if p.closed else ""
        lines.append(f"- {p.path} ({age}{closed})")
    return "\n".join(lines)


def _vault_relative(vault, path):
    """`prompts` lists vault-relative paths; also take `vault/…` from the repo root, or an absolute path."""
    p = Path(path)
    if p.is_absolute():
        try:
            return p.resolve().relative_to(Path(vault).resolve()).as_posix()
        except ValueError:
            return path
    return path.removeprefix("vault/")


def close_prompts(vault, paths, why, today):
    """Mark each prompt used. Returns the vault-relative files changed."""
    open_paths = {p.path for p in open_prompts(vault, today)}
    paths = list(dict.fromkeys(_vault_relative(vault, p) for p in paths))
    for path in paths:
        if path not in open_paths:
            raise Refused(f"not an open starter prompt: {path}")
    for path in paths:
        text = (vault / path).read_text()
        head = frontmatter(text)
        line = f"status: used\nclosed_why: {json.dumps(f'{today:%Y-%m-%d}: {why}', ensure_ascii=False)}"
        new = STATUS.sub(lambda _: line, head, count=1) if STATUS.search(head) else f"{head}\n{line}"
        (vault / path).write_text("---\n" + new + text[4 + len(head):])
    return paths


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vault", type=Path, default=VAULT)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--days", type=int, default=14)
    ls.add_argument("--show", type=int, default=40)
    ls.add_argument("--json", action="store_true")
    cl = sub.add_parser("close")
    cl.add_argument("refs", nargs="+")
    cl.add_argument("--why", required=True)
    pr = sub.add_parser("prompts")
    pr.add_argument("--days", type=int, default=14)
    pr.add_argument("--all", action="store_true")
    pr.add_argument("--json", action="store_true")
    pr.add_argument("--no-linear", action="store_true")
    cp = sub.add_parser("close-prompt")
    cp.add_argument("paths", nargs="+", help="vault-relative, as printed by prompts")
    cp.add_argument("--why", required=True)
    args = ap.parse_args()
    if args.cmd in ("close", "close-prompt"):
        try:
            if args.cmd == "close":
                files = close(args.vault, args.refs, args.why, date.today())
            else:
                files = close_prompts(args.vault, args.paths, args.why, date.today())
            print("\n".join(files))
        except Refused as err:
            print(err, file=sys.stderr)
            return 2
        return 0
    if args.cmd == "prompts":
        prompts, checked = gather_prompts(args.vault, date.today(), not args.no_linear)
        if args.json:
            print(json.dumps({"prompts": [{**asdict(p), "stale": stale(p, args.days)} for p in prompts],
                              "linear": checked}))
        else:
            print(render_prompts(prompts, args.days, args.all, checked))
        return 0
    items = gather(args.vault, date.today(), args.days)
    if args.json:
        print(json.dumps({"candidates": [asdict(i) for i in items]}))
    else:
        print(render(items, args.days, args.show))
    return 0

if __name__ == "__main__":
    sys.exit(main())
