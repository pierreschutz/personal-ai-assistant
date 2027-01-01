import importlib.util
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).with_name("task-file-pointer.py")
spec = importlib.util.spec_from_file_location("task_file_pointer", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


@pytest.fixture(autouse=True)
def no_linear(monkeypatch, tmp_path):
    monkeypatch.setattr(hook, "fetch_issue", lambda ticket: None)
    monkeypatch.setattr(hook, "PENDING_DIR", tmp_path / "pending")


def make_project(tmp_path: Path) -> Path:
    tasks = tmp_path / "proj" / "vault" / "tasks"
    tasks.mkdir(parents=True)
    (tasks / "PS-12.md").write_text("---\nticket: PS-12\n---\n")
    return tmp_path / "proj"


def run(monkeypatch, tmp_path, project, prompt, session="s1"):
    monkeypatch.setattr(hook, "STATE_DIR", tmp_path / "state")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"prompt": prompt, "session_id": session})))
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert hook.main() == 0
    return out.getvalue()


def test_a_linked_worktree_points_at_the_main_checkouts_file(monkeypatch, tmp_path):
    project, tree = make_project(tmp_path), tmp_path / "tree"
    git = ["git", "-C", str(project), "-c", "user.name=T", "-c", "user.email=t@example.com"]
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"], ["worktree", "add", "-q", str(tree)]):
        subprocess.run([*git, *args], check=True, capture_output=True)
    assert str((project / "vault/tasks/PS-12.md").resolve()) in run(monkeypatch, tmp_path, tree, "work on PS-12")


def test_parses_loose_ticket_ids():
    assert hook.tickets_in("Let's work on PS-12") == ["PS-12"]
    assert hook.tickets_in("work on ps12 and PS 7, then PS-0012") == ["PS-12", "PS-7"]
    assert hook.tickets_in("steps, GPS-12, apps") == []


def test_points_at_existing_task_file(monkeypatch, tmp_path):
    out = run(monkeypatch, tmp_path, make_project(tmp_path), "Let's work on ps12")
    assert "vault/tasks/PS-12.md" in out
    assert "prompt.md" not in out


def test_silent_without_task_file(monkeypatch, tmp_path):
    assert run(monkeypatch, tmp_path, make_project(tmp_path), "Let's work on PS-99") == ""


def test_once_per_session(monkeypatch, tmp_path):
    project = make_project(tmp_path)
    assert run(monkeypatch, tmp_path, project, "PS-12") != ""
    assert run(monkeypatch, tmp_path, project, "back to PS-12") == ""
    assert run(monkeypatch, tmp_path, project, "PS-12", session="s2") != ""


def test_mentions_open_prompt_only(monkeypatch, tmp_path):
    project = make_project(tmp_path)
    prompt = project / "vault" / "tasks" / "PS-12.prompt.md"
    prompt.write_text("---\nstatus: open\n---\n")
    assert "PS-12.prompt.md" in run(monkeypatch, tmp_path, project, "PS-12", session="a")
    prompt.write_text("---\nstatus: used\n---\n")
    assert "PS-12.prompt.md" not in run(monkeypatch, tmp_path, project, "PS-12", session="b")


@pytest.mark.parametrize("status", ["done", "closed", "complete", "superseded", "'used'"])
def test_finished_prompt_not_mentioned(monkeypatch, tmp_path, status):
    project = make_project(tmp_path)
    (project / "vault" / "tasks" / "PS-12.prompt.md").write_text(f"---\nstatus: {status}\n---\n")
    assert "PS-12.prompt.md" not in run(monkeypatch, tmp_path, project, "PS-12")


def test_status_words_in_the_body_do_not_close_a_prompt(monkeypatch, tmp_path):
    project = make_project(tmp_path)
    (project / "vault" / "tasks" / "PS-12.prompt.md").write_text("---\nstatus: open\n---\n\nstatus: used\n")
    assert "PS-12.prompt.md" in run(monkeypatch, tmp_path, project, "PS-12")


def test_bad_stdin_is_silent(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    assert hook.main() == 0


def fake_linear(monkeypatch, issues):
    calls = []

    def fetch(ticket):
        calls.append(ticket)
        return issues.get(ticket)

    monkeypatch.setattr(hook, "fetch_issue", fetch)
    return calls


def test_work_on_ticket_parses_intent():
    assert hook.work_ticket("Let's work on PS-12") == "PS-12"
    assert hook.work_ticket("lets work on ps 21 now") == "PS-21"
    assert hook.work_ticket("Let's work on PS-21 — follow vault/tasks/PS-21.prompt.md") == "PS-21"
    assert hook.work_ticket("follow vault/tasks/PS-22.prompt.md") == "PS-22"
    assert hook.work_ticket("is PS-31 related?") is None
    assert hook.work_ticket("updated vault/tasks/PS-30.md and committed") is None


def test_agent_report_sets_nothing(monkeypatch, tmp_path):
    calls = fake_linear(monkeypatch, {"PS-12": ("Plan a weekend trip", None)})
    project = make_project(tmp_path)
    set_pending(monkeypatch, tmp_path, "s1", {"ticket": "PS-32", "title": "New thing", "project": None})
    report = 'Another Claude session sent a message:\n<agent-message from="a1">\n  work on PS-12, see vault/tasks/PS-12.md'
    assert run(monkeypatch, tmp_path, project, report) == ""
    assert calls == []
    assert (tmp_path / "pending" / "s1.json").exists()


def test_title_format():
    assert hook.title_for("PS-12", ("Plan a weekend trip", "trip-app")) == "trip-app - PS-12 - Plan a weekend trip"
    assert hook.title_for("PS-7", ("Return the library books", None)) == "PS-7 - Return the library books"
    assert len(hook.title_for("PS-7", ("x" * 200, "P"))) <= hook.MAX_TITLE


def test_sets_session_title_with_task_pointer(monkeypatch, tmp_path):
    fake_linear(monkeypatch, {"PS-12": ("Plan a weekend trip", "trip-app")})
    out = json.loads(run(monkeypatch, tmp_path, make_project(tmp_path), "Let's work on PS-12"))["hookSpecificOutput"]
    assert out["hookEventName"] == "UserPromptSubmit"
    assert out["sessionTitle"] == "trip-app - PS-12 - Plan a weekend trip"
    assert "vault/tasks/PS-12.md" in out["additionalContext"]


def test_sets_title_without_task_file_once(monkeypatch, tmp_path):
    calls = fake_linear(monkeypatch, {"PS-99": ("Thing", None)})
    project = make_project(tmp_path)
    out = json.loads(run(monkeypatch, tmp_path, project, "work on PS-99"))["hookSpecificOutput"]
    assert out["sessionTitle"] == "PS-99 - Thing"
    assert "additionalContext" not in out
    assert run(monkeypatch, tmp_path, project, "back to work on PS-99") == ""
    assert calls == ["PS-99"]


def test_mention_or_failed_lookup_keeps_default_title(monkeypatch, tmp_path):
    calls = fake_linear(monkeypatch, {})
    project = make_project(tmp_path)
    assert "sessionTitle" not in run(monkeypatch, tmp_path, project, "is PS-12 related?")
    assert run(monkeypatch, tmp_path, project, "work on PS-99") == ""
    assert calls == ["PS-99"]


def set_pending(monkeypatch, tmp_path, session, issue):
    monkeypatch.setattr(hook, "PENDING_DIR", tmp_path / "pending")
    (tmp_path / "pending").mkdir(exist_ok=True)
    (tmp_path / "pending" / f"{session}.json").write_text(json.dumps(issue))


def test_applies_pending_title_on_next_prompt_once(monkeypatch, tmp_path):
    project = make_project(tmp_path)
    set_pending(monkeypatch, tmp_path, "s1", {"ticket": "PS-32", "title": "New thing", "project": "trip-app"})
    out = json.loads(run(monkeypatch, tmp_path, project, "ok go on"))["hookSpecificOutput"]
    assert out["sessionTitle"] == "trip-app - PS-32 - New thing"
    assert run(monkeypatch, tmp_path, project, "next") == ""


def test_work_on_prompt_beats_pending(monkeypatch, tmp_path):
    fake_linear(monkeypatch, {"PS-99": ("Thing", None)})
    set_pending(monkeypatch, tmp_path, "s1", {"ticket": "PS-32", "title": "New thing", "project": None})
    out = json.loads(run(monkeypatch, tmp_path, make_project(tmp_path), "work on PS-99"))["hookSpecificOutput"]
    assert out["sessionTitle"] == "PS-99 - Thing"
