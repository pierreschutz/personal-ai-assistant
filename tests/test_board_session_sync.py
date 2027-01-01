"""The task board's list of sessions: what the sync script reads, and what it must never publish."""
import importlib.util
import json
import os
import sys
import uuid
from datetime import date
from pathlib import Path

import pytest

SYNC = Path(__file__).resolve().parent.parent / "artifacts/personal-board/session-sync/sync.py"
spec = importlib.util.spec_from_file_location("board_session_sync", SYNC)
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)

SID = str(uuid.UUID(int=0x1234567890))
NOW = 1_800_000_000.0  # 2027-01-15


def user(text, ts="2027-01-15T07:00:00Z", branch=None):
    return {"type": "user", "message": {"content": text}, "gitBranch": branch, "timestamp": ts, "entrypoint": "cli"}


def tool(name, tool_input, ts="2027-01-15T07:05:00Z"):
    return {"type": "assistant", "timestamp": ts, "message": {"content": [{"type": "tool_use", "name": name, "input": tool_input}]}}


def facts_of(*records):
    facts = {}
    for record in records:
        sync.update_facts(facts, record)
    return facts


def test_tickets_come_from_the_first_message_and_the_branch():
    facts = facts_of(user("Let's work on ps-12", branch="fix/PS-4-tap"), user("and PS-3"))
    assert sync.tickets(facts) == ["PS-12", "PS-4"]
    assert sync._ticket_ids("P-PS-7 is a project, PS-8 a ticket") == ["PS-8"]


def test_a_session_with_a_ticket_or_a_private_skill_publishes_no_title():
    titled = {"type": "ai-title", "aiTitle": "Compare two quotes"}
    assert sync.title_and_privacy(facts_of(titled, user("hi")), []) == ("Compare two quotes", False)
    assert sync.title_and_privacy(facts_of(titled, user("PS-1")), ["PS-1"]) == (None, False)
    private = facts_of(titled, user("hi"), tool("Skill", {"skill": "notes:private-journal"}))
    assert sync.title_and_privacy(private, ["PS-1"]) == (None, True)
    typed = facts_of(titled, user("<command-name>/my-letters</command-name><command-args>move</command-args>"))
    assert typed["private"]


def test_facts_never_hold_what_was_typed():
    facts = facts_of(user("something I would rather keep to myself"), tool("Bash", {"command": "cat notes.md"}))
    assert "rather" not in json.dumps(facts) and "notes.md" not in json.dumps(facts)


def test_a_handoff_goes_stale_when_work_follows_it():
    facts = {"record_at": "2027-01-15T08:00:00Z", "last_tool_at": "2027-01-15T07:59:00Z"}
    assert sync.handoff_state(facts, None) == ("2027-01-15T08:00:00Z", False)
    assert sync.handoff_state({**facts, "last_tool_at": "2027-01-15T08:01:00Z"}, None)[1]
    assert sync.handoff_state({}, None) == (None, False)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_the_vault_index_leaves_out_sensitive_notes(tmp_path):
    link = "/".join(["https://linear.app", "x", "project", "%s"])
    write(tmp_path / "tasks/PS-12.md", "# PS-12")
    write(tmp_path / "tasks/PS-3.md", "---\nsensitive: true\n---\n")
    write(tmp_path / "tasks/PS-12.prompt.md", "not a task file")
    write(tmp_path / "projects/app/overview.md", f"---\nlinear: {link % ('app-' + 'a' * 12)}\n---\n")
    write(tmp_path / "projects/letters/overview.md", f"---\nsensitive: true\nlinear: {link % ('b' * 12)}\n---\n")
    assert sync.vault_index(tmp_path) == {"tasks": ["PS-12"], "projects": {"a" * 12: "projects/app/overview.md"}}


def test_a_vault_without_projects_still_lists_its_tasks(tmp_path):
    write(tmp_path / "tasks/PS-12.md", "# PS-12")
    assert sync.vault_index(tmp_path) == {"tasks": ["PS-12"], "projects": {}}


def test_the_journal_index_finds_entries_of_the_last_week(tmp_path):
    for day, head in (("2027-01-15", ""), ("2027-01-14", "---\nsensitive: true\n---\n"), ("2027-01-01", "")):
        write(tmp_path / f"notes/journal/{day}/0930-{SID[:8]}.md", f"{head}### 09:30 - Title\n")
    index = sync.journal_index(tmp_path, date(2027, 1, 15))
    assert sync.journal_paths(index, SID) == [f"notes/journal/2027-01-15/0930-{SID[:8]}.md"]


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """A computer with one session's transcript, and no session open."""
    claude, vault = tmp_path / "claude", tmp_path / "vault"
    write(claude / f"projects/app/{SID}.jsonl", "".join(json.dumps(r) + "\n" for r in (user("Let's work on PS-12"), tool("Bash", {"command": "ls"}))))
    os.utime(claude / f"projects/app/{SID}.jsonl", (NOW - 60, NOW - 60))
    for folder in (claude / "sessions", vault / "notes/journal", vault / "tasks", vault / "projects"):
        folder.mkdir(parents=True)
    monkeypatch.setattr(sync, "CLAUDE_HOME", claude)
    monkeypatch.setattr(sync, "VAULT", vault)
    monkeypatch.setattr(sync, "boot_time", lambda: 0.0)
    monkeypatch.setenv("PB_RUNNER_DONE", str(tmp_path / "runner/done"))
    return tmp_path


def only_row(cache=None):
    snap, _ = sync.snapshot(cache or {}, NOW)
    assert len(snap["sessions"]) == 1
    return snap["sessions"][0]


def test_a_closed_session_without_a_handoff(computer):
    row = only_row()
    assert (row["state"], row["ticket"], row["title"], row["live"]) == ("no_handoff", "PS-12", None, False)


def test_an_open_session(computer):
    write(computer / "claude/sessions/1.json", json.dumps({"pid": os.getpid(), "sessionId": SID, "status": "busy"}))
    assert (only_row()["state"], only_row()["status"]) == ("open", "busy")


@pytest.mark.parametrize("entry, state, failure", [
    ({"outcome": "failed", "detail": "no record"}, "no_handoff", {"outcome": "failed", "detail": "no record"}),
    ({"outcome": "skipped", "detail": "one question", "finished_at": "2027-01-15T08:00:00Z"}, "skipped", None)])
def test_what_the_runner_did(computer, entry, state, failure):
    write(computer / f"runner/done/handoff-{SID}.json", json.dumps(entry))
    row = only_row()
    assert (row["state"], row["auto_handoff"]) == (state, failure)


def test_a_restart_makes_an_open_session_interrupted(computer, monkeypatch):
    monkeypatch.setattr(sync, "boot_time", lambda: NOW - 10)
    assert only_row({"live_ids": [SID], "run_at": NOW - 100})["state"] == "interrupted"


def test_an_unknown_argument_publishes_nothing(monkeypatch, capsys):
    monkeypatch.setattr(sync, "push", lambda *a: pytest.fail("pushed"))
    assert sync.main(["--halp"]) == 2
    assert "--halp" in capsys.readouterr().err
