#!/usr/bin/env python3
"""Commit named vault paths and sync them to origin, safely, with several writers at once.

Every automated vault writer goes through this: bin/vault-commit, the session hooks and the
handoff job. An unattended agent that isn't published yet uses `--agent` and `park`. Guide: docs/memory.md

    vault_sync.py [--vault DIR] commit -m MSG [--agent] PATH...
    vault_sync.py [--vault DIR] pull
    vault_sync.py [--vault DIR] park --run ID -m MSG [--files F...]

Prints one JSON object. Exit 0 for every sync outcome, 2 when the request is refused,
1 on an unexpected git error.
"""
import argparse
import fcntl
import json
import os
import random
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sensitive_patterns  # noqa: E402  (tests/test_vault_commit.py copies this script alone: add any new sibling module to its copy list)

DEFAULT_VAULT = Path(__file__).resolve().parents[1] / "vault"
AGENT_AUTHOR = "Bob (cloud agent) <bob-agent@example.com>"
BACKOFF = (1, 3, 9)
LOCK_TIMEOUT = 60
OFFLINE = (
    "Could not resolve host", "unable to access", "Could not read from remote repository",
    "does not appear to be a git repository", "Connection timed out", "Network is unreachable",
)
RETRYABLE = ("index.lock", "cannot lock ref")
STASH_CONFLICT = "Applying autostash resulted in conflicts"
FRONTMATTER = re.compile(r"\A---\n(.*?)\n---", re.S)
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\r")
# Pathspecs are literal: "*" or "notes/*.md" names a file called that, never a glob. Without
# this, git expands them and a caller could commit other writers' (or sensitive) files.
GIT_ENV = {**os.environ, "GIT_LITERAL_PATHSPECS": "1"}


class Refused(Exception):
    """The request is unsafe or malformed; nothing was changed."""


class GitError(Exception):
    """git failed in a way this script does not know how to recover from."""


def git(vault, *args, check=True):
    r = subprocess.run(["git", "-c", "color.ui=never", "-C", str(vault), *args],
                       capture_output=True, text=True, env=GIT_ENV)
    if check and r.returncode:
        raise GitError(f"git {' '.join(args)}: {(r.stderr or r.stdout).strip()}")
    return r


def _text(r):
    return (r.stdout or "") + (r.stderr or "")


def _clean(text):
    """git output for a result's detail: no progress-line escapes or colour codes."""
    return ANSI.sub("", text).strip()


def git_dir(vault):
    return Path(git(vault, "rev-parse", "--absolute-git-dir").stdout.strip())


def head(vault):
    return git(vault, "rev-parse", "HEAD").stdout.strip()


def in_progress(vault):
    d = git_dir(vault)
    return any((d / n).exists() for n in ("rebase-merge", "rebase-apply", "MERGE_HEAD"))


def unmerged(vault):
    """Paths with unmerged index entries (conflict markers left in the working tree)."""
    out = git(vault, "ls-files", "-u", "-z").stdout
    files = [e.partition("\t")[2] for e in out.split("\0") if e]
    return list(dict.fromkeys(files))


def refuse_if_blocked(vault):
    """Refused when a new commit must not build on this checkout: it belongs to another repo, or an earlier
    sync left it half done."""
    top = git(vault, "rev-parse", "--show-toplevel").stdout.strip()
    if not os.path.samefile(top, vault):  # a plain folder: git would pull and push the repo around it
        raise Refused(f"{vault} is not a git repo of its own, see docs/memory.md")
    if in_progress(vault):
        raise Refused("a rebase or merge is in progress in this checkout; finish or abort it first")
    files = unmerged(vault)
    if files:
        names = ", ".join(files)
        raise Refused(
            f"unresolved conflict markers in {names} (left by an earlier stash-conflict). Nothing is "
            f"lost: the uncommitted edit is also kept in the stash (`git -C vault stash list`). Resolve "
            f"the markers, then `git -C vault reset -q -- <file>` and `git -C vault stash drop`")


def upstream(vault):
    """('origin', 'main') for the current branch's upstream."""
    ref = git(vault, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}").stdout.strip()
    remote, _, branch = ref.partition("/")
    return remote, branch


def is_sensitive(path):
    try:
        m = FRONTMATTER.match(path.read_text(errors="ignore"))
    except OSError:
        return False
    return bool(m and re.search(r"^sensitive:\s*true\s*$", m.group(1), re.M))


def check_paths(vault, paths, agent=False):
    """Vault-relative paths, or Refused. Accepts vault-relative, absolute, or 'vault/'-prefixed paths."""
    if not paths:
        raise Refused("no paths given: name the files you wrote")
    root = Path(vault).resolve()
    rel = []
    for p in paths:
        s = p[len("vault/"):] if p.startswith("vault/") else p
        full = (Path(s) if Path(s).is_absolute() else root / s).resolve()
        if full == root or root not in full.parents:
            raise Refused(f"not a file inside the vault: {p}")
        if agent and full.is_dir():
            raise Refused(f"agent commits must name files, not directories: {p}")
        if agent and is_sensitive(full):
            raise Refused(f"sensitive file, the agent may not write it: {p}")
        refuse_identifiers(full, p)
        rel.append(str(full.relative_to(root)))
    return rel


def refuse_identifiers(full, shown):
    """An SSN or card number never enters the vault."""
    if not full.is_file():
        return
    hits = sensitive_patterns.blocking(sensitive_patterns.scan_file(full)[0])
    if hits:
        where = ", ".join(f"{kind} on line {n} ({masked})" for kind, n, masked in hits[:3])
        raise Refused(f"{shown} contains {where}: identifiers live outside the vault, see "
                      "guides/vault-playbook.md (keep the last 4 at most)")


@contextmanager
def locked(vault, timeout=None):
    """Serialise vault_sync callers on one checkout (per worktree)."""
    timeout = LOCK_TIMEOUT if timeout is None else timeout
    with open(git_dir(vault) / "vault-sync.lock", "w") as fh:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise Refused("another vault-sync is still running on this checkout; try again")
                time.sleep(0.1)
        yield


def _delay(attempt):
    return BACKOFF[min(attempt, len(BACKOFF) - 1)] + random.uniform(0, 1)


def _rebase_onto_upstream(vault):
    """None when HEAD now sits on top of upstream; otherwise the result dict to report.

    A result of {"status": "retry"} means a transient lock; the caller may try again.
    """
    r = git(vault, "pull", "--rebase", "--autostash", check=False)
    text = _text(r)
    # Git 2.5x rewords the autostash message, and exits 0 either way, so also go by state: a pull
    # that succeeded but left unmerged paths is a stash that didn't reapply cleanly.
    if STASH_CONFLICT in text or (r.returncode == 0 and unmerged(vault)):
        return {"status": "stash-conflict", "sha": head(vault), "files": unmerged(vault),
                "detail": _clean(text)}
    if r.returncode == 0:
        return None
    if in_progress(vault):
        # -z: NUL-terminated, unquoted. Plain --name-only respects core.quotepath (default
        # true) and octal-escapes non-ASCII paths, which would mangle names like "places/Cañon City.md".
        out = git(vault, "diff", "-z", "--name-only", "--diff-filter=U").stdout
        files = [f for f in out.split("\0") if f]
        git(vault, "rebase", "--abort", check=False)
        # Which unpushed commits are stuck: the caller's own, or an earlier writer's that
        # conflicted before and still blocks every later sync on this checkout.
        stuck = git(vault, "log", "--reverse", "--format=%s", "@{u}..HEAD", "--", *files).stdout.splitlines()
        return {"status": "conflict", "sha": head(vault), "files": files, "stuck": stuck}
    if any(s in text for s in OFFLINE):
        return {"status": "offline", "sha": head(vault)}
    if any(s in text for s in RETRYABLE):
        return {"status": "retry"}
    raise GitError(f"git pull: {_clean(text)}")


def sync(vault, retries=len(BACKOFF), sleep=time.sleep):
    """Rebase onto upstream and push, retrying rejected pushes. Caller holds the lock."""
    remote, branch = upstream(vault)
    for attempt in range(retries + 1):
        last = attempt == retries
        res = _rebase_onto_upstream(vault)
        if res and res["status"] != "retry":
            return res
        if res is None:
            p = git(vault, "push", remote, f"HEAD:{branch}", check=False)
            if p.returncode == 0:
                return {"status": "pushed", "sha": head(vault)}
            if any(s in _text(p) for s in OFFLINE):
                return {"status": "offline", "sha": head(vault)}
        if last:
            break
        sleep(_delay(attempt))
    return {"status": "rejected", "sha": head(vault), "detail": f"not synced after {retries + 1} attempts"}


def _git_retrying(vault, *args, retries=len(BACKOFF), sleep=time.sleep):
    """git with the same bounded backoff as sync when another process holds index.lock."""
    for attempt in range(retries + 1):
        r = git(vault, *args, check=False)
        if r.returncode == 0 or attempt == retries or not any(s in _text(r) for s in RETRYABLE):
            return r
        sleep(_delay(attempt))


def _ahead(vault):
    return git(vault, "rev-list", "--count", "@{u}..HEAD").stdout.strip() != "0"


def _staged_deletion(vault, rel):
    """Gone from disk and index but in HEAD: `git mv`/`git rm` already staged it, so `git add` would refuse it."""
    return (not (Path(vault) / rel).exists()
            and not git(vault, "ls-files", "--", rel).stdout.strip()
            and git(vault, "cat-file", "-e", f"HEAD:{rel}", check=False).returncode == 0)


def commit(vault, message, paths, agent=False, retries=len(BACKOFF), sleep=time.sleep):
    """Commit exactly `paths`, then sync. Also pushes earlier unpushed commits."""
    if not message.strip():
        raise Refused("a commit message is required")
    rel = check_paths(vault, paths, agent)
    with locked(vault):
        refuse_if_blocked(vault)
        to_add = [p for p in rel if not _staged_deletion(vault, p)]
        r = _git_retrying(vault, "add", "-A", "--", *to_add, retries=retries, sleep=sleep) if to_add else None
        if r and r.returncode:
            raise Refused(f"git add: {_clean(_text(r))}")
        if git(vault, "diff", "--cached", "--quiet", "--", *rel, check=False).returncode == 1:
            args = ["commit", "-q", "-m", message]
            if agent:
                args += ["--author", AGENT_AUTHOR]
            r = _git_retrying(vault, *args, "--", *rel, retries=retries, sleep=sleep)
            if r.returncode:
                raise GitError(f"git commit: {_clean(_text(r))}")
        elif not _ahead(vault):
            return {"status": "nothing"}
        return sync(vault, retries, sleep)


JOURNAL_HEADER = """---
title: "Journal — {d}"
created: {d}
updated: {d}
tags: [journal]
---

# {d}

## Day Summary

## Session Log
"""


def append_journal(vault, day, text):
    """Append `text` to the day's journal (creating it with the standard header). Returns the vault-relative path."""
    rel = f"notes/journal/{day}.md"
    f = Path(vault) / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    content = f.read_text() if f.exists() else JOURNAL_HEADER.format(d=day)
    if not content.endswith("\n"):
        content += "\n"
    content += text.rstrip("\n") + "\n"
    content = re.sub(r"^updated: .+$", f"updated: {day}", content, count=1, flags=re.M)
    f.write_text(content)
    return rel


SESSION_LINE = re.compile(r"^\*\*Session:\*\* `([^`]+)`")
HEADING = re.compile(r"^(#+) ")
ENTRY_LEVEL = 3  # session entries are ### headings under ## Session Log


def _headings(lines):
    """{line index: heading level}, skipping '#' lines inside ``` fences."""
    out, fenced = {}, False
    for i, line in enumerate(lines):
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and (m := HEADING.match(line)):
            out[i] = len(m.group(1))
    return out


def upsert_journal(vault, day, session_id, entry):
    """Replace this session's entry in the day's journal, or append it. Returns the vault-relative path.

    An entry matches when its **Session:** ID shares the first 8 characters with `session_id` (some
    writers give 8, some the full ID). It runs from its heading to the next heading
    of the same or higher level. Holds the vault-sync lock for the read-modify-write, so several
    runners finishing at once don't drop each other's entries.
    """
    with locked(vault):
        return _upsert_journal(vault, day, session_id, entry)


def _upsert_journal(vault, day, session_id, entry):
    rel = f"notes/journal/{day}.md"
    f = Path(vault) / rel
    lines = f.read_text().splitlines(keepends=True) if f.exists() else []
    heads = _headings(lines)
    hit = next((i for i, line in enumerate(lines)
                if (m := SESSION_LINE.match(line)) and m.group(1)[:8] == session_id[:8]), None)
    start = max((h for h in heads if h < hit), default=None) if hit is not None else None
    if start is None or heads[start] < ENTRY_LEVEL:
        return append_journal(vault, day, entry)
    end = min((h for h in heads if h > start and heads[h] <= heads[start]), default=len(lines))
    new = entry.strip("\n") + "\n" + ("\n" if end < len(lines) else "")
    content = "".join(lines[:start]) + new + "".join(lines[end:])
    f.write_text(re.sub(r"^updated: .+$", f"updated: {day}", content, count=1, flags=re.M))
    return rel


ENTRY_TIME = re.compile(r"^### (\d{1,2}:\d{2})\b")


def _entry_spans(lines):
    """[(8-character session ID or None, heading time or None, start, end)] for each ### entry."""
    heads = _headings(lines)
    spans = []
    for start in sorted(h for h, level in heads.items() if level == ENTRY_LEVEL):
        end = min((h for h in heads if h > start and heads[h] <= ENTRY_LEVEL), default=len(lines))
        sid = next((m.group(1)[:8] for line in lines[start:end] if (m := SESSION_LINE.match(line))), None)
        when = m.group(1) if (m := ENTRY_TIME.match(lines[start])) else None
        spans.append((sid, when, start, end))
    return spans


def has_journal_entry(vault, day, session_id):
    """Whether this session (8-character match) has an entry: an entry file that day or the day before (a
    session crossing midnight keeps its start day's file), or a legacy ### section in the day file."""
    if _session_file(vault, day, session_id):
        return True
    f = Path(vault) / f"notes/journal/{day}.md"
    lines = f.read_text().splitlines(keepends=True) if f.exists() else []
    return any(sid == session_id[:8] for sid, _, _, _ in _entry_spans(lines))


# --- one entry file per session ------------------------------------------
# notes/journal/<day>/<hhmm>-<sid8>.md. Parallel sessions write different files, so nothing clobbers.
# Old notes/journal/<day>.md day files stay readable as entries.

@dataclass(frozen=True)
class JournalEntry:
    time: str  # "HH:MM", "" when unknown
    session8: str  # first 8 characters of the session ID, "" when the entry names none
    text: str
    path: Path


def _hhmm(value):
    """'09:00' or '0900' -> '0900'."""
    digits = str(value).replace(":", "")
    if not re.fullmatch(r"\d{3,4}", digits):
        raise ValueError(f"not a time: {value!r}")
    return digits.zfill(4)


def journal_entry_path(vault, day, session_id, hhmm):
    return Path(vault) / "notes" / "journal" / day / f"{_hhmm(hhmm)}-{session_id[:8]}.md"


ENTRY_HEAD = re.compile(r"^###\s+(?:\d{1,2}:\d{2}\s*[—-]\s*)?(.+)")
ENTRY_NAME = re.compile(r"(\d{4})-([0-9A-Za-z]{8})\.md")  # a session's entry file; notes never match
NOTE_NAME = re.compile(r"(\d{4})-note-[a-z0-9]+(?:-[a-z0-9]+)*\.md")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _session_file(vault, day, session_id):
    """This session's entry file on `day`, else on the day before; None when it has none."""
    sid8 = session_id[:8]
    days = [day]
    try:
        days.append((date.fromisoformat(day) - timedelta(days=1)).isoformat())
    except ValueError:
        pass
    for d in days:
        folder = Path(vault) / "notes" / "journal" / d
        hits = sorted(f for f in folder.glob(f"*-{sid8}.md")
                      if (m := ENTRY_NAME.fullmatch(f.name)) and m.group(2) == sid8) if folder.is_dir() else []
        if hits:
            return hits[0]
    return None


def _split_sensitive(text, sensitive):
    """A leading frontmatter block that says `sensitive: true` is dropped and turns the flag on."""
    m = FRONTMATTER.match(text)
    if m and re.search(r"^sensitive:\s*true\s*$", m.group(1), re.M):
        return text[_frontmatter_end(text):], True
    return text, sensitive


def _atomic_write(path, body):
    tmp = path.parent / f".{path.name}.{os.getpid()}.tmp"
    tmp.write_text(body)
    os.replace(tmp, path)


def _entry_body(title, day, extra, text, sensitive):
    flag = "sensitive: true\n" if sensitive else ""
    return f"---\ntitle: {json.dumps(title, ensure_ascii=False)}\ndate: {day}\n{extra}{flag}tags: [journal]\n---\n\n" \
           f"{text.strip(chr(10))}\n"


def write_journal_entry(vault, day, session_id, text, hhmm, sensitive=False):
    """Write this session's entry file; a session that already has one that day (or the day before, when it
    crossed midnight) is rewritten in place.

    Only a first write uses `hhmm`, so a rewrite never deletes a file and the returned path is always the
    one to commit. Atomic (temp file + os.replace), no lock needed: sessions write distinct files.
    `sensitive`, or a leading frontmatter block with `sensitive: true`, marks the file sensitive."""
    sid8 = session_id[:8]
    text, sensitive = _split_sensitive(text, sensitive)
    path = _session_file(vault, day, session_id) or journal_entry_path(vault, day, session_id, hhmm)
    path.parent.mkdir(parents=True, exist_ok=True)
    head = next((m.group(1).strip() for line in text.splitlines() if (m := ENTRY_HEAD.match(line))), "")
    _atomic_write(path, _entry_body(head or f"Session {sid8}", path.parent.name, f"session: {sid8}\n", text, sensitive))
    return path


def write_journal_note(vault, day, hhmm, slug, text, sensitive=False):
    """A journal note that belongs to no session: notes/journal/<day>/<HHMM>-note-<slug>.md, never rewritten
    by a handoff. A taken name gets -2, -3, … Returns the path."""
    if not SLUG.fullmatch(slug or ""):
        raise ValueError(f"slug must be kebab-case (a-z, 0-9, -): {slug!r}")
    text, sensitive = _split_sensitive(text, sensitive)
    folder = Path(vault) / "notes" / "journal" / day
    folder.mkdir(parents=True, exist_ok=True)
    stem, n = f"{_hhmm(hhmm)}-note-{slug}", 1
    while True:
        path = folder / (f"{stem}.md" if n == 1 else f"{stem}-{n}.md")
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            n += 1
            continue
        os.close(fd)
        break
    head = next((m.group(1).strip() for line in text.splitlines() if (m := re.match(r"^#+\s+(.+)", line))), "")
    _atomic_write(path, _entry_body(head or slug, day, "", text, sensitive))
    return path


def _frontmatter_end(text):
    if text.startswith("---\n"):
        end = text.find("\n---\n", 3)
        if end != -1:
            return end + 5
    return 0


def _legacy_remainder(lines, spans, day):
    """The legacy day file's text outside its ### entries: frontmatter, the `# <day>` title, and HTML comments
    dropped; '' when only headings and whitespace remain (the empty standard header)."""
    inside = {i for _, _, start, end in spans for i in range(start, end)}
    text = "".join(line for i, line in enumerate(lines) if i not in inside)
    text = text[_frontmatter_end(text):]
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(rf"^#\s+{re.escape(day)}\s*$\n?", "", text, count=1, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text).strip("\n")
    if not any(line.strip() and not HEADING.match(line) for line in text.splitlines()):
        return ""
    return text


def day_entries(vault, day):
    """Every entry of the day, sorted by time: the session entry files and notes, the ### sections of a
    legacy day file, and last that file's other text (Day Summary, park lines) as one entry.

    A session in both keeps the entry file."""
    entries = []
    folder = Path(vault) / "notes" / "journal" / day
    for f in sorted(folder.glob("*-*.md")) if folder.is_dir() else []:
        if m := ENTRY_NAME.fullmatch(f.name):
            hhmm, sid8 = m.groups()
        elif m := NOTE_NAME.fullmatch(f.name) or re.fullmatch(r"(\d{4})-note-.+\.md", f.name):
            hhmm, sid8 = m.group(1), ""
        else:
            continue
        text = f.read_text()
        entries.append(JournalEntry(f"{hhmm[:2]}:{hhmm[2:]}", sid8, text[_frontmatter_end(text):].strip("\n"), f))
    have = {e.session8 for e in entries if e.session8}
    legacy = Path(vault) / "notes" / "journal" / f"{day}.md"
    rest = None
    if legacy.is_file():
        lines = legacy.read_text().splitlines(keepends=True)
        spans = _entry_spans(lines)
        for sid, when, start, end in spans:
            if sid and sid in have:
                continue
            when = when or ""
            entries.append(JournalEntry(when.zfill(5) if when else "", sid or "", "".join(lines[start:end]).strip("\n"), legacy))
        if text := _legacy_remainder(lines, spans, day):
            rest = JournalEntry("", "", text, legacy)
    entries.sort(key=lambda e: e.time)
    return entries + [rest] if rest else entries


def render_day(vault, day, last=None, max_chars=None):
    """The day's entries as one text, oldest first; '' when none. `last` keeps the newest N entries;
    `max_chars` drops the oldest ones, then cuts the front of what is left, so the result fits."""
    entries = day_entries(vault, day)
    if last is not None:
        entries = entries[-last:] if last > 0 else []
    texts = [e.text for e in entries]
    out = "\n\n".join(texts)
    if max_chars is not None and len(out) > max_chars:
        while len(texts) > 1 and len("\n\n".join(texts)) > max_chars:
            texts.pop(0)
        out = "\n\n".join(texts)
        if len(out) > max_chars:
            out = "…" + out[len(out) - max_chars + 1:] if max_chars > 0 else ""
    return out


def dedupe_journal(vault, day):
    """Drop the copies a `merge=union` rebase left in the day's journal. Returns its path if it changed.

    When two writers edit one entry, union keeps both sides: the same session and heading time twice
    (the later copy is the rebased, newer one), or a bare heading stacked on the entry's. A session's
    separate entries have different times and are kept.
    """
    with locked(vault):
        rel = f"notes/journal/{day}.md"
        f = Path(vault) / rel
        if not f.exists():
            return None
        lines = f.read_text().splitlines(keepends=True)
        spans = _entry_spans(lines)
        last = {(sid, when): start for sid, when, start, _ in spans if sid and when}
        drop = [(start, end) for sid, when, start, end in spans if sid and when and last[(sid, when)] != start]
        for (sid, when, start, end), nxt in zip(spans, spans[1:]):
            bare = sid is None and not any(line.strip() for line in lines[start + 1:end])
            if bare and when and nxt[0] and nxt[1] == when:
                drop.append((start, end))
        if not drop:
            return None
        for start, end in sorted(drop, reverse=True):
            del lines[start:end]
        f.write_text("".join(lines))
        return rel


def parked(vault):
    """Parked agent branches known locally, e.g. ['bob/r1-abc1234']."""
    remote, _ = upstream(vault)
    refs = git(vault, "for-each-ref", "--format=%(refname:short)", f"refs/remotes/{remote}/bob/").stdout.split()
    return [r.partition("/")[2] for r in refs]


def pull(vault, retries=2, sleep=time.sleep):
    """Bring the checkout up to date (session start). Never pushes."""
    with locked(vault):
        refuse_if_blocked(vault)
        git(vault, "fetch", "-q", "--prune", upstream(vault)[0], check=False)  # all branches, so parked() sees bob/*
        for attempt in range(retries + 1):
            res = _rebase_onto_upstream(vault)
            if not (res and res["status"] == "retry"):
                return res or {"status": "pulled", "sha": head(vault)}
            if attempt < retries:
                sleep(_delay(attempt))
        return {"status": "offline", "sha": head(vault), "detail": "git lock held; try again"}


def park(vault, run_id, message, files, today=None):
    """Agent only: push the one unpushed commit to bob/<run_id>-<sha7>, reset to upstream, log it in the journal."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", run_id):
        raise Refused("run id may only use letters, digits, '.', '_' and '-'")
    with locked(vault):
        if git(vault, "status", "--porcelain").stdout.strip():
            raise Refused("park needs a clean agent worktree; commit or discard changes first")
        if git(vault, "rev-list", "--count", "@{u}..HEAD").stdout.strip() != "1":
            raise Refused("park expects exactly one unpushed commit (the conflicted unit)")
        remote, branch = upstream(vault)
        target = f"bob/{run_id}-{head(vault)[:7]}"
        p = git(vault, "push", remote, f"HEAD:refs/heads/{target}", check=False)
        if p.returncode:
            if any(s in _text(p) for s in OFFLINE):
                return {"status": "offline", "sha": head(vault)}
            raise GitError(f"git push: {_text(p).strip()}")
        git(vault, "fetch", "-q", remote)
        git(vault, "reset", "-q", "--hard", f"{remote}/{branch}")
    where = ", ".join(f"`{f}`" for f in files) or "unknown files"
    rel = append_journal(vault, today or date.today().isoformat(),
                         f"- Bob parked \"{message}\" on `{target}`; conflicted in {where}.")
    return {"status": "parked", "branch": target,
            "journal": commit(vault, f"journal: Bob parked {target}", [rel], agent=True)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Path-scoped vault commit + sync")
    ap.add_argument("--vault", type=Path, default=DEFAULT_VAULT)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("commit", help="commit exactly PATH... and sync")
    c.add_argument("-m", "--message", required=True)
    c.add_argument("--agent", action="store_true")
    c.add_argument("paths", nargs="*")
    sub.add_parser("pull", help="rebase onto upstream; never pushes")
    k = sub.add_parser("park", help="agent only: move the conflicted unit to bob/<run>-<sha>")
    k.add_argument("--run", required=True)
    k.add_argument("-m", "--message", required=True)
    k.add_argument("--files", nargs="*", default=[])
    a = ap.parse_args(argv)
    try:
        if a.cmd == "commit":
            res = commit(a.vault, a.message, a.paths, agent=a.agent)
        elif a.cmd == "pull":
            res = pull(a.vault)
        else:
            res = park(a.vault, a.run, a.message, a.files)
        code = 0
    except Refused as e:
        res, code = {"status": "refused", "detail": str(e)}, 2
    except GitError as e:
        res, code = {"status": "error", "detail": str(e)}, 1
    print(json.dumps(res))
    return code


if __name__ == "__main__":
    sys.exit(main())
