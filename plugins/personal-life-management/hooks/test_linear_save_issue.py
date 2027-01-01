"""Tests for the linear-save-issue hook: PreToolUse validation and gates, PostToolUse circuit, warnings and title.

No network, no LINEAR_API_KEY and no vault: what the hook would look up is replaced or made in a temporary folder.
"""
import importlib
import importlib.util
import io
import json
import os
import subprocess
import sys

import pytest

HOOK_DIR = os.path.dirname(os.path.abspath(__file__))
PLUGIN_ROOT = os.path.dirname(HOOK_DIR)


@pytest.fixture(scope="session")
def hook_module():
    spec = importlib.util.spec_from_file_location(
        "linear_save_issue",
        os.path.join(HOOK_DIR, "linear-save-issue.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="session")
def config():
    """The published config with made-up ids: the real file holds only zero placeholders."""
    with open(os.path.join(PLUGIN_ROOT, "config", "linear-config.json")) as f:
        config = json.load(f)
    config["assignee_id"] = "user-alex"
    config["label_ids"] = {name: f"label-{name.lower()}" for name in config["label_ids"]}
    config["state_ids"] = {name: f"state-{name.lower()}" for name in config["state_ids"]}
    return config


@pytest.fixture(autouse=True)
def own_session_notes(hook_module, monkeypatch, tmp_path):
    """Keep the hook's notes between calls in the test's folder, never in the real ~/.claude."""
    monkeypatch.setattr(hook_module, "CIRCUIT_DIR", str(tmp_path / "circuit"))
    monkeypatch.setattr(hook_module, "TITLE_DIR", str(tmp_path / "title"))


# --- Label validation ---

def test_known_label_allowed(hook_module, config):
    result = hook_module.validate({"title": "Fix login", "labels": ["Bug"]}, config)
    assert result is None

def test_known_domain_label_allowed(hook_module, config):
    result = hook_module.validate({"title": "Tax prep", "labels": ["money"]}, config)
    assert result is None

def test_multiple_known_labels_allowed(hook_module, config):
    result = hook_module.validate({"title": "New feature", "labels": ["Feature", "Chore"]}, config)
    assert result is None

def test_unknown_label_blocked(hook_module, config):
    result = hook_module.validate({"title": "Task", "labels": ["invalidlabel"]}, config)
    assert result is not None
    assert "invalidlabel" in result

def test_unknown_label_message_lists_valid(hook_module, config):
    result = hook_module.validate({"title": "Task", "labels": ["notreal"]}, config)
    assert result is not None
    assert any(label in result for label in ["Bug", "Feature", "money"])

def test_label_validation_case_insensitive(hook_module, config):
    result = hook_module.validate({"title": "Task", "labels": ["bug"]}, config)
    assert result is None

def test_no_labels_allowed(hook_module, config):
    result = hook_module.validate({"title": "Task"}, config)
    assert result is None

def test_empty_labels_allowed(hook_module, config):
    result = hook_module.validate({"title": "Task", "labels": []}, config)
    assert result is None

# --- State validation ---

def test_known_state_allowed(hook_module, config):
    result = hook_module.validate({"title": "Task", "state": "In Progress"}, config)
    assert result is None

def test_backlog_state_allowed(hook_module, config):
    result = hook_module.validate({"title": "Task", "state": "Backlog"}, config)
    assert result is None

def test_done_state_allowed(hook_module, config):
    result = hook_module.validate({"title": "Task", "state": "Done"}, config)
    assert result is None

def test_canceled_state_allowed(hook_module, config):
    result = hook_module.validate({"title": "Task", "state": "Canceled"}, config)
    assert result is None

def test_unknown_state_blocked(hook_module, config):
    result = hook_module.validate({"title": "Task", "state": "closed"}, config)
    assert result is not None
    assert "closed" in result

def test_state_validation_case_insensitive(hook_module, config):
    result = hook_module.validate({"title": "Task", "state": "in progress"}, config)
    assert result is None

def test_no_state_allowed(hook_module, config):
    result = hook_module.validate({"title": "Task"}, config)
    assert result is None

# --- Combined ---

def test_valid_labels_and_state_allowed(hook_module, config):
    result = hook_module.validate(
        {"title": "Implement X", "labels": ["Feature"], "state": "Todo"},
        config,
    )
    assert result is None

def test_invalid_label_with_valid_state_blocked(hook_module, config):
    result = hook_module.validate(
        {"title": "Task", "labels": ["fake"], "state": "Todo"},
        config,
    )
    assert result is not None

def test_valid_label_with_invalid_state_blocked(hook_module, config):
    result = hook_module.validate(
        {"title": "Task", "labels": ["Bug"], "state": "wip"},
        config,
    )
    assert result is not None
    assert "wip" in result


# --- PostToolUse: session title record ---

def issue(status="In Progress", project="trip-app"):
    return {"id": "PS-12", "title": "Plan a weekend trip", "status": status, "project": project}


def run(hook_module, monkeypatch, tmp_path, tool_input, response, session="s1", event="PostToolUse"):
    monkeypatch.setattr(hook_module, "CIRCUIT_DIR", str(tmp_path / "circuit"))
    monkeypatch.setattr(hook_module, "TITLE_DIR", str(tmp_path / "title"))
    payload = {"session_id": session, "tool_input": tool_input, "tool_response": response}
    if event:
        payload["hook_event_name"] = event
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook_module.main()
    path = tmp_path / "title" / f"{session}.json"
    return json.loads(path.read_text()) if path.exists() else None


def test_records_ticket_moved_in_progress(hook_module, monkeypatch, tmp_path):
    # MCP results arrive as content blocks holding the issue JSON as text
    response = [{"type": "text", "text": json.dumps(issue())}]
    got = run(hook_module, monkeypatch, tmp_path, {"id": "PS-12", "state": "In Progress"}, response)
    assert got == {"ticket": "PS-12", "title": "Plan a weekend trip", "project": "trip-app"}


def test_records_ticket_created_in_progress(hook_module, monkeypatch, tmp_path):
    got = run(hook_module, monkeypatch, tmp_path, {"title": "Plan a weekend trip", "state": "In Progress"}, issue(project=None))
    assert got == {"ticket": "PS-12", "title": "Plan a weekend trip", "project": None}


def test_ignores_other_states_and_updates_without_state(hook_module, monkeypatch, tmp_path):
    assert run(hook_module, monkeypatch, tmp_path, {"id": "PS-12", "state": "Done"}, issue(status="Done")) is None
    assert run(hook_module, monkeypatch, tmp_path, {"id": "PS-12", "addLabels": ["bob"]}, issue()) is None


def test_payload_without_event_name_dispatches_on_tool_response(hook_module, monkeypatch, tmp_path):
    response = [{"type": "text", "text": json.dumps(issue())}]
    got = run(hook_module, monkeypatch, tmp_path, {"id": "PS-12", "state": "In Progress"}, response, event=None)
    assert got and got["ticket"] == "PS-12"


# --- Both events through one script: the circuit breaker ---

def run_script(tmp_path, event, payload):
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(tmp_path / "config"), "CLAUDE_PLUGIN_ROOT": PLUGIN_ROOT}
    env.pop("LINEAR_API_KEY", None)
    stdin = json.dumps({"session_id": "s1", "hook_event_name": event, **payload})
    return subprocess.run([sys.executable, os.path.join(HOOK_DIR, "linear-save-issue.py")], input=stdin,
                          capture_output=True, text=True, env=env, timeout=30)


def test_deterministic_failure_opens_the_circuit_for_the_next_call(tmp_path):
    pre = {"tool_name": "mcp__claude_ai_Linear__save_issue",
           "tool_input": {"title": "x", "team": "PS", "assignee": "me", "labels": ["life", "admin", "by-hand"]}}
    first = run_script(tmp_path, "PreToolUse", pre)
    assert first.returncode == 0 and first.stdout == ""
    post = run_script(tmp_path, "PostToolUse", {**pre, "tool_response": [{"type": "text", "text": "Error: exceeded free issue limit"}]})
    assert post.returncode == 0 and post.stdout == ""
    again = run_script(tmp_path, "PreToolUse", pre)
    out = json.loads(again.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny" and "exceeded free issue limit" in out["permissionDecisionReason"]


def test_pre_tool_use_denies_unknown_label_via_main(tmp_path):
    r = run_script(tmp_path, "PreToolUse", {"tool_input": {"title": "x", "labels": ["notreal"]}})
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse" and "notreal" in out["permissionDecisionReason"]


def test_post_tool_use_never_blocks_or_prints(tmp_path):
    r = run_script(tmp_path, "PostToolUse", {"tool_input": {"title": "x", "labels": ["notreal"]}, "tool_response": {}})
    assert r.returncode == 0 and r.stdout == ""


# --- PreToolUse: a new ticket must be complete ---

@pytest.fixture(scope="session")
def taxonomy():
    with open(os.path.join(PLUGIN_ROOT, "config", "linear-labels.json")) as f:
        return json.load(f)


def create(**over):
    base = {"title": "Fix the thing", "team": "PS", "assignee": "me", "state": "Todo",
            "labels": ["build", "bob", "Bug", "mac"]}
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


def test_complete_build_create_allowed(hook_module, taxonomy):
    assert hook_module.create_gaps(create(), taxonomy) is None


def test_complete_life_create_allowed(hook_module, taxonomy):
    assert hook_module.create_gaps(create(labels=["life", "money", "by-hand"]), taxonomy) is None


def test_create_without_track_blocked(hook_module, taxonomy):
    reason = hook_module.create_gaps(create(labels=["bob", "Bug"]), taxonomy)
    assert reason and "Track" in reason and "build or life" in reason


def test_create_without_labels_blocked(hook_module, taxonomy):
    reason = hook_module.create_gaps(create(labels=None), taxonomy)
    assert reason and "Track" in reason


def test_build_without_system_blocked(hook_module, taxonomy):
    reason = hook_module.create_gaps(create(labels=["build", "Bug"]), taxonomy)
    assert reason and "System" in reason and "Kind" not in reason


def test_build_without_kind_blocked(hook_module, taxonomy):
    reason = hook_module.create_gaps(create(labels=["build", "bob"]), taxonomy)
    assert reason and "Kind" in reason


def test_build_without_system_or_kind_names_both(hook_module, taxonomy):
    reason = hook_module.create_gaps(create(labels=["build"]), taxonomy)
    assert "System" in reason and "Kind" in reason


def test_life_without_area_blocked(hook_module, taxonomy):
    reason = hook_module.create_gaps(create(labels=["life"]), taxonomy)
    assert reason and "Area" in reason


def test_labels_checked_case_insensitively_and_via_add_labels(hook_module, taxonomy):
    assert hook_module.create_gaps(create(labels=None, addLabels=["Build", "BOB", "chore", "Cloud"]), taxonomy) is None


def test_labels_as_json_string(hook_module, taxonomy):
    assert hook_module.create_gaps(create(labels='["life", "health", "mac"]'), taxonomy) is None


def test_create_without_assignee_blocked(hook_module, taxonomy):
    reason = hook_module.create_gaps(create(assignee=None), taxonomy)
    assert reason and 'assignee: "me"' in reason


def test_backlog_with_due_date_blocked(hook_module, taxonomy):
    reason = hook_module.create_gaps(create(state="Backlog", dueDate="2027-01-05"), taxonomy)
    assert reason and "Todo" in reason


def test_todo_with_due_date_and_backlog_without_allowed(hook_module, taxonomy):
    assert hook_module.create_gaps(create(state="Todo", dueDate="2027-01-05"), taxonomy) is None
    assert hook_module.create_gaps(create(state="backlog"), taxonomy) is None


def test_several_gaps_reported_together(hook_module, taxonomy):
    reason = hook_module.create_gaps(create(labels=["life"], assignee=None), taxonomy)
    assert "Area" in reason and "assignee" in reason


def test_template_create_skips_label_completeness(hook_module, taxonomy):
    # A template's own labels merge in server-side, so the call alone can't show them.
    assert hook_module.create_gaps(create(labels=None, template="Check-in"), taxonomy) is None


def test_update_is_not_a_create(hook_module):
    assert hook_module.is_create({"id": "PS-1", "labels": ["bob"]}) is False
    assert hook_module.is_create({"title": "x", "team": "PS"}) is True


def test_pre_tool_use_denies_incomplete_create_via_main(tmp_path):
    r = run_script(tmp_path, "PreToolUse", {"tool_name": "mcp__Linear__save_issue",
                                            "tool_input": {"title": "x", "team": "PS", "assignee": "me"}})
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny" and "Track" in out["permissionDecisionReason"]


def test_pre_tool_use_allows_complete_create_via_main(tmp_path):
    r = run_script(tmp_path, "PreToolUse", {"tool_input": create()})
    assert r.returncode == 0 and r.stdout == ""


def test_update_keeps_name_check_only_via_main(tmp_path):
    r = run_script(tmp_path, "PreToolUse", {"tool_input": {"id": "PS-1", "removeLabels": ["bob"], "dueDate": "2027-01-01",
                                                           "state": "Backlog"}})
    assert r.returncode == 0 and r.stdout == ""


def test_warn_only_flag_turns_block_into_context(hook_module, monkeypatch, capsys):
    monkeypatch.setattr(hook_module, "_load_config", lambda: {"valid_labels": ["build"], "valid_states": ["Todo"],
                                                              "hygiene_warn_only": True})
    monkeypatch.setattr(hook_module, "_circuit_reason", lambda s: None)
    hook_module.pre_tool_use({"tool_input": {"title": "x", "team": "PS", "labels": ["build"], "assignee": "me"}})
    out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert "permissionDecision" not in out and "System" in out["additionalContext"]


# --- PostToolUse: duplicate and thin-description warnings ---

OPEN = [
    {"id": "PS-21", "title": "Show saved trips on the first page", "labels": ["build", "trip-app", "Feature"],
     "project": "trip-app"},
    {"id": "PS-22", "title": "Book the Moab cabin",
     "labels": ["life", "travel"], "project": "Long weekend"},
]


def post_create(hook_module, monkeypatch, tmp_path, tool_input, created, open_issues=OPEN):
    monkeypatch.setattr(hook_module, "_open_issues", lambda: open_issues)
    monkeypatch.setattr(hook_module, "CIRCUIT_DIR", str(tmp_path / "circuit"))
    monkeypatch.setattr(hook_module, "TITLE_DIR", str(tmp_path / "title"))
    payload = {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_input": tool_input,
               "tool_response": [{"type": "text", "text": json.dumps(created)}]}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook_module.main()


LONG = "From the third session, see vault/projects/trip-app/overview.md for the context."


def test_duplicate_title_warns(hook_module, monkeypatch, tmp_path, capsys):
    ti = create(title="Show saved trips on the first page", description=LONG)
    post_create(hook_module, monkeypatch, tmp_path, ti, {"id": "PS-30", "title": ti["title"], "status": "Todo"})
    ctx = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "PS-21" in ctx and "isDuplicateOf" in ctx and "isRelatedTo" in ctx


def test_similar_but_distinct_title_does_not_warn(hook_module, monkeypatch, tmp_path, capsys):
    ti = create(title="Book the Aspen cabin", labels=["life", "travel"],
                project="Long weekend", description=LONG)
    post_create(hook_module, monkeypatch, tmp_path, ti, {"id": "PS-31", "title": ti["title"], "status": "Todo"})
    assert capsys.readouterr().out == ""


def test_new_issue_never_matches_itself(hook_module, monkeypatch, tmp_path, capsys):
    ti = create(title="Show saved trips on the first page", description=LONG)
    post_create(hook_module, monkeypatch, tmp_path, ti, {"id": "PS-21", "title": ti["title"], "status": "Todo"})
    assert capsys.readouterr().out == ""


def test_thin_description_warns(hook_module, monkeypatch, tmp_path, capsys):
    ti = create(title="Something new entirely", description="short")
    post_create(hook_module, monkeypatch, tmp_path, ti, {"id": "PS-32", "title": ti["title"], "status": "Todo"})
    ctx = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "Link where this came from" in ctx and "PS-32" in ctx


def test_template_create_skips_thin_description_warning(hook_module, monkeypatch, tmp_path, capsys):
    ti = create(title="Something new entirely", template="Weekly review")
    ti.pop("description", None)
    post_create(hook_module, monkeypatch, tmp_path, ti, {"id": "PS-32", "title": ti["title"], "status": "Todo"})
    assert capsys.readouterr().out == ""


def test_network_failure_skips_duplicate_check(hook_module, monkeypatch, tmp_path, capsys):
    ti = create(title="Show saved trips on the first page", description=LONG)
    post_create(hook_module, monkeypatch, tmp_path, ti, {"id": "PS-30", "title": ti["title"], "status": "Todo"},
                open_issues=None)
    assert capsys.readouterr().out == ""


def test_open_issues_fails_open_without_key(hook_module, monkeypatch, tmp_path):
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    monkeypatch.setattr(hook_module, "OPEN_CACHE", str(tmp_path / "linear-open.json"))
    assert hook_module._open_issues() is None


def test_update_gets_no_warnings(hook_module, monkeypatch, tmp_path, capsys):
    post_create(hook_module, monkeypatch, tmp_path, {"id": "PS-21", "description": "x"},
                {"id": "PS-21", "title": "Show saved trips on the first page", "status": "Todo"})
    assert capsys.readouterr().out == ""


def test_failed_create_gets_no_warnings(hook_module, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(hook_module, "_open_issues", lambda: OPEN)
    monkeypatch.setattr(hook_module, "CIRCUIT_DIR", str(tmp_path / "circuit"))
    payload = {"session_id": "s1", "hook_event_name": "PostToolUse", "tool_input": create(description="x"),
               "tool_response": [{"type": "text", "text": "Error: exceeded free issue limit"}]}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook_module.main()
    assert capsys.readouterr().out == ""


# --- Close gate ---

def _task(tmp_path, ticket, body):
    (tmp_path / "tasks").mkdir(exist_ok=True)
    (tmp_path / "tasks" / f"{ticket}.md").write_text(body)


def _pre(hook_module, monkeypatch, tmp_path, tool_input, capsys):
    monkeypatch.setattr(hook_module, "VAULT_DIR", str(tmp_path))
    hook_module.pre_tool_use({"tool_input": tool_input})
    out = capsys.readouterr().out
    return json.loads(out)["hookSpecificOutput"] if out else None


def test_close_with_open_pending_denied(hook_module, monkeypatch, tmp_path, capsys):
    _task(tmp_path, "PS-1", "## Pending\n- [ ] ship the thing\n")
    out = _pre(hook_module, monkeypatch, tmp_path, {"id": "PS-1", "state": "Done"}, capsys)
    assert out["permissionDecision"] == "deny"
    reason = out["permissionDecisionReason"]
    assert "ship the thing" in reason
    assert "give each a verdict in vault/tasks/PS-1.md (tick, strike with a reason, or its own ticket), then close." in reason


def test_canceled_case_insensitive_denied(hook_module, monkeypatch, tmp_path, capsys):
    _task(tmp_path, "PS-1", "## Pending\n- [ ] a\n")
    out = _pre(hook_module, monkeypatch, tmp_path, {"id": "PS-1", "state": "canceled"}, capsys)
    assert out["permissionDecision"] == "deny"


def test_close_allowed_when_all_ticked(hook_module, monkeypatch, tmp_path, capsys):
    _task(tmp_path, "PS-1", "## Pending\n- [x] a\n~~- [ ] b~~ - dropped: c\n")
    assert _pre(hook_module, monkeypatch, tmp_path, {"id": "PS-1", "state": "Done"}, capsys) is None


def test_close_allowed_without_task_file(hook_module, monkeypatch, tmp_path, capsys):
    assert _pre(hook_module, monkeypatch, tmp_path, {"id": "PS-1", "state": "Done"}, capsys) is None


def test_close_allowed_without_pending_section(hook_module, monkeypatch, tmp_path, capsys):
    _task(tmp_path, "PS-1", "# PS-1\nno pending here\n")
    assert _pre(hook_module, monkeypatch, tmp_path, {"id": "PS-1", "state": "Done"}, capsys) is None


def test_non_closing_state_ignores_pending(hook_module, monkeypatch, tmp_path, capsys):
    _task(tmp_path, "PS-1", "## Pending\n- [ ] a\n")
    assert _pre(hook_module, monkeypatch, tmp_path, {"id": "PS-1", "state": "In Progress"}, capsys) is None


def test_uuid_id_skips_gate_with_a_note(hook_module, monkeypatch, tmp_path, capsys):
    _task(tmp_path, "PS-1", "## Pending\n- [ ] a\n")
    out = _pre(hook_module, monkeypatch, tmp_path, {"id": UUID_1, "state": "Done"}, capsys)
    assert "permissionDecision" not in out and "close_gate.py" in out["additionalContext"]


def test_unreadable_task_file_lets_call_through(hook_module, tmp_path):
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks" / "PS-1.md").write_bytes(b"\xff\xfe## Pending\n- [ ] a\n")
    assert hook_module.pending_block({"id": "PS-1", "state": "Done"}, tmp_path, {"done", "canceled"}) is None


def test_duplicate_of_gated_like_a_close(hook_module, monkeypatch, tmp_path, capsys):
    _task(tmp_path, "PS-1", "## Pending\n- plain open item\n")
    out = _pre(hook_module, monkeypatch, tmp_path, {"id": "PS-1", "duplicateOf": "PS-2"}, capsys)
    assert out["permissionDecision"] == "deny"
    assert "plain open item" in out["permissionDecisionReason"]


def test_duplicate_of_allowed_when_nothing_open(hook_module, monkeypatch, tmp_path, capsys):
    _task(tmp_path, "PS-1", "## Pending\n- none\n")
    assert _pre(hook_module, monkeypatch, tmp_path, {"id": "PS-1", "duplicateOf": "PS-2"}, capsys) is None


def test_hook_default_vault_resolves_through_close_gate(hook_module, monkeypatch, tmp_path, capsys):
    _task(tmp_path, "PS-1", "## Pending\n- [ ] a\n")
    monkeypatch.setattr(hook_module, "VAULT_DIR", None)
    sys.path.insert(0, os.path.join(PLUGIN_ROOT, "scripts"))
    import close_gate
    monkeypatch.setattr(close_gate, "default_vault", lambda *a: str(tmp_path))
    hook_module.pre_tool_use({"tool_input": {"id": "PS-1", "state": "Done"}})
    assert "deny" in capsys.readouterr().out


def test_non_closing_save_never_resolves_the_vault(hook_module, monkeypatch, tmp_path, capsys):
    sys.path.insert(0, os.path.join(PLUGIN_ROOT, "scripts"))
    import close_gate

    calls = []
    monkeypatch.setattr(close_gate, "default_vault", lambda *a: calls.append(a) or str(tmp_path))
    monkeypatch.setattr(hook_module, "VAULT_DIR", None)
    hook_module.pre_tool_use({"tool_input": {"id": "PS-1", "state": "In Progress"}})
    capsys.readouterr()
    assert calls == []


# --- Where label: one of cloud, mac, by-hand on every create ---

def test_create_without_where_blocked(hook_module, taxonomy):
    reason = hook_module.create_gaps(create(labels=["build", "bob", "Bug"]), taxonomy)
    assert reason == "Add one Where label (cloud, mac, by-hand)."


def test_create_without_track_or_where_names_track_first(hook_module, taxonomy):
    reason = hook_module.create_gaps(create(labels=["bob", "Bug"]), taxonomy)
    assert reason.startswith("Add one Track label") and "Where label" in reason


def test_where_values_are_valid_labels(hook_module, config):
    assert hook_module.validate({"title": "x", "labels": ["cloud", "mac", "by-hand"]}, config) is None


# --- CreateIssue, UpdateIssue and BulkUpdateIssue, which take ids ---

UUID_1, ZERO = ("-".join(digit * n for n in (8, 4, 4, 4, 12)) for digit in "10")  # made up, and the placeholder


def _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, tool, tool_input):
    monkeypatch.setattr(hook_module, "_load_config", lambda: config)
    monkeypatch.setattr(hook_module, "VAULT_DIR", str(tmp_path))
    monkeypatch.setattr(hook_module, "CIRCUIT_DIR", str(tmp_path / "circuit"))
    monkeypatch.setattr(hook_module, "_identifier", lambda uuid: "PS-1" if uuid == UUID_1 else None)
    hook_module.pre_tool_use({"tool_name": f"mcp__claude_ai_Linear__{tool}", "tool_input": tool_input})
    out = capsys.readouterr().out
    return json.loads(out)["hookSpecificOutput"] if out else None


def new_create(config, labels=("build", "bob", "Bug", "mac"), **over):
    base = {"title": "Fix the thing", "team": {"key": "PS"}, "assignee": {"id": config["assignee_id"]},
            "state": {"name": "Todo"}, "labels": [{"id": config["label_ids"][name]} for name in labels]}
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


def test_config_names_every_label_and_state(config, taxonomy):
    assert set(config["label_ids"]) == set(config["valid_labels"])
    assert set(config["state_ids"]) == set(config["valid_states"])
    grouped = {value for group in taxonomy["groups"].values() for value in group["values"]}
    assert set(config["valid_labels"]) == grouped | set(taxonomy["flags"])


def test_placeholder_ids_name_nothing(hook_module, monkeypatch, tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "linear-config.json").write_text(json.dumps({
        "valid_labels": ["bob", "Bug"], "assignee_id": ZERO, "label_ids": {"bob": ZERO, "Bug": UUID_1},
        "state_ids": {"Done": ZERO}}))
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(tmp_path))
    config = hook_module._load_config()
    assert config["label_ids"] == {"Bug": UUID_1} and config["state_ids"] == {} and config["assignee_id"] is None
    call = {"title": "x", "labels": [{"id": ZERO}, {"id": UUID_1}], "state": {"id": ZERO}}
    assert hook_module.normalize("x__CreateIssue", call, config) == [
        {"title": "x", "labels": ["Bug"], "unnamed_labels": True, "unnamed_state": True}]


def test_missing_assignee_without_a_filled_in_id_says_so(hook_module, monkeypatch, tmp_path, capsys, config):
    call = new_create(config, assignee=None)
    unfilled = {**config, "assignee_id": None}
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, unfilled, "CreateIssue", call)
    assert "None" not in out["permissionDecisionReason"] and "not filled in" in out["permissionDecisionReason"]


def test_create_issue_with_label_ids_allowed(hook_module, monkeypatch, tmp_path, capsys, config):
    assert _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "CreateIssue", new_create(config)) is None


def test_create_issue_missing_kind_and_assignee_denied(hook_module, monkeypatch, tmp_path, capsys, config):
    call = new_create(config, labels=("build", "bob", "mac"), assignee=None)
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "CreateIssue", call)
    assert out["permissionDecision"] == "deny" and "Kind" in out["permissionDecisionReason"]
    assert config["assignee_id"] in out["permissionDecisionReason"]


def test_label_id_newer_than_the_config_never_blocks_a_create(hook_module, monkeypatch, tmp_path, capsys, config):
    call = new_create(config, labels=("build", "bob", "mac"))
    call["labels"].append({"id": UUID_1})
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "CreateIssue", call)
    assert "permissionDecision" not in out and "`label_ids`" in out["additionalContext"]
    del call["assignee"]
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "CreateIssue", call)
    assert out["permissionDecision"] == "deny" and "Kind" not in out["permissionDecisionReason"]


def test_create_issue_backlog_by_state_id_with_date_denied(hook_module, monkeypatch, tmp_path, capsys, config):
    call = new_create(config, state={"id": config["state_ids"]["Backlog"]}, dueDate={"date": "2027-01-05"})
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "CreateIssue", call)
    assert out["permissionDecision"] == "deny" and "Todo" in out["permissionDecisionReason"]


@pytest.mark.parametrize("state", [{"name": "Done"}, {"type": "completed"}, "id"])
def test_update_issue_close_gate(hook_module, monkeypatch, tmp_path, capsys, config, state):
    state = {"id": config["state_ids"]["Done"]} if state == "id" else state
    _task(tmp_path, "PS-1", "## Pending\n- [ ] ship the thing\n")
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "UpdateIssue", {"issue": {"id": UUID_1}, "state": state})
    assert out["permissionDecision"] == "deny" and "PS-1" in out["permissionDecisionReason"]


def test_bulk_close_checks_every_issue(hook_module, monkeypatch, tmp_path, capsys, config):
    _task(tmp_path, "PS-1", "## Pending\n- [ ] ship the thing\n")
    call = {"issues": [{"id": UUID_1.replace("1", "2")}, {"id": UUID_1}], "state": {"name": "Done"}}
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "BulkUpdateIssue", call)
    assert out["permissionDecision"] == "deny"


@pytest.mark.parametrize("change", [{"state": {"name": "Done"}}, {"issueRelations": [{"isDuplicateOf": "x"}]}])
def test_unresolvable_issue_closes_with_a_note(hook_module, monkeypatch, tmp_path, capsys, config, change):
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    call = {"issue": {"id": UUID_1.replace("1", "2")}, **change}
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "UpdateIssue", call)
    assert "permissionDecision" not in out
    note = out["additionalContext"]
    assert "close_gate.py" in note and "LINEAR_API_KEY is not set" in note and "\n" not in note


def test_unresolvable_issue_that_stays_open_gets_no_note(hook_module, monkeypatch, tmp_path, capsys, config):
    call = {"issue": {"id": UUID_1.replace("1", "2")}, "state": {"name": "In Progress"}}
    assert _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "UpdateIssue", call) is None


@pytest.mark.parametrize("tool", ["CreateIssueLabel", "ListIssues", "UpdateProject"])
@pytest.mark.parametrize("event", ["PreToolUse", "PostToolUse"])
def test_other_linear_tools_are_ignored(tmp_path, event, tool):
    payload = {"tool_name": f"mcp__claude_ai_Linear__{tool}", "tool_input": {"name": "trip-app", "state": {"name": "nope"}}}
    if event == "PostToolUse":
        payload["tool_response"] = {"issue": {"identifier": "PS-9", "title": "New"}}
    r = run_script(tmp_path, event, payload)
    assert r.returncode == 0 and r.stdout == ""


@pytest.mark.parametrize("field, value", [
    ("assignee", {"id": ZERO}), ("labels", [{"name": "build"}, {"id": ZERO}]), ("state", {"id": ZERO}),
    ("project", {"id": ZERO}), ("template", {"id": ZERO})])
def test_create_with_a_placeholder_id_denied(hook_module, monkeypatch, tmp_path, capsys, config, field, value):
    call = {**new_create(config), field: value}
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "CreateIssue", call)
    assert out["permissionDecision"] == "deny"
    assert f"in: {field}." in out["permissionDecisionReason"] and "linear-config.json" in out["permissionDecisionReason"]


def test_create_with_a_placeholder_id_denied_for_save_issue(tmp_path):
    r = run_script(tmp_path, "PreToolUse", {"tool_name": "mcp__Linear__save_issue", "tool_input": create(assignee=ZERO)})
    assert "in: assignee." in json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"]


def test_unknown_state_id_names_the_field(hook_module, monkeypatch, tmp_path, capsys, config):
    call = {"issue": {"id": UUID_1}, "state": {"id": UUID_1.replace("1", "3")}}
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "UpdateIssue", call)
    assert "permissionDecision" not in out and "`state_ids`" in out["additionalContext"]
    assert "placeholder" not in out["additionalContext"]


def test_unknown_state_id_says_the_close_check_was_skipped_too(hook_module, monkeypatch, tmp_path, capsys, config):
    call = {"issue": {"id": UUID_1}, "state": {"id": UUID_1.replace("1", "3")}}
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "UpdateIssue", call)
    assert "open items" in out["additionalContext"] and "close_gate.py" in out["additionalContext"]


@pytest.mark.parametrize("name", ["Completed", "Cancelled"])
def test_renamed_closing_states_keep_the_close_check(hook_module, monkeypatch, tmp_path, capsys, config, name):
    monkeypatch.setattr(hook_module, "CLOSING_STATES", ("Completed", "Cancelled"))
    config = {**config, "valid_states": ["Backlog", "Completed", "Cancelled"]}
    _task(tmp_path, "PS-1", "## Pending\n- [ ] ship the thing\n")
    call = {"issue": {"id": UUID_1}, "state": {"name": name}}
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, config, "UpdateIssue", call)
    assert out["permissionDecision"] == "deny" and "ship the thing" in out["permissionDecisionReason"]


# Another server may name its tools differently. Nobody has checked what input those take, so the hook doesn't guess.
@pytest.mark.parametrize("tool", ["create_issue", "update_issue"])
@pytest.mark.parametrize("event", ["PreToolUse", "PostToolUse"])
def test_tools_with_other_names_are_ignored(tmp_path, event, tool):
    payload = {"tool_name": f"mcp__linear-server__{tool}", "tool_input": {"title": "x", "labels": ["nope"]}}
    if event == "PostToolUse":
        payload["tool_response"] = {"id": "PS-9", "title": "x"}
    r = run_script(tmp_path, event, payload)
    assert r.returncode == 0 and r.stdout == ""


def test_unfilled_ids_are_named_as_such(hook_module, monkeypatch, tmp_path, capsys):
    unfilled = hook_module._load_config()  # the published file, all zeros
    call = new_create({**unfilled, "assignee_id": "x", "label_ids": dict.fromkeys(unfilled["valid_labels"], UUID_1)})
    out = _new_pre(hook_module, monkeypatch, tmp_path, capsys, unfilled, "CreateIssue", call)
    assert "permissionDecision" not in out
    assert "`label_ids`" in out["additionalContext"] and "placeholder" in out["additionalContext"]


def test_plain_edit_and_label_removal_look_nothing_up(hook_module, config):
    def boom(uuid):
        raise AssertionError("looked up")
    hook_module._identifier, saved = boom, hook_module._identifier
    try:
        call = {"issue": {"id": UUID_1}, "labels": [{"type": "remove", "ids": [config["label_ids"]["bob"]]}]}
        assert hook_module.normalize("x__UpdateIssue", call, config) == [{"id": UUID_1}]
    finally:
        hook_module._identifier = saved


def test_identifier_from_cache(hook_module, monkeypatch, tmp_path):
    cache = tmp_path / "linear-open.json"
    cache.write_text(json.dumps({"ts": 0, "issues": [{"id": "PS-7", "uuid": UUID_1}]}))
    monkeypatch.setattr(hook_module, "OPEN_CACHE", str(cache))
    assert hook_module._identifier(UUID_1) == "PS-7"


def test_update_issue_result_records_started_ticket(hook_module, monkeypatch, config):
    monkeypatch.setattr(hook_module, "_identifier", lambda uuid: "PS-12")
    answer = {"issue": {"id": UUID_1, "title": "Plan a weekend trip", "identifier": "PS-12"}}
    call = {"issue": {"id": UUID_1}, "state": {"name": "In Progress"}}
    normal = hook_module.normalize("x__UpdateIssue", call, config)[0]
    got = hook_module.started_issue(normal, [{"type": "text", "text": json.dumps(answer)}])
    assert (got["ticket"], got["title"]) == ("PS-12", "Plan a weekend trip")


def test_created_issue_reads_the_identifier(hook_module):
    answer = {"issue": {"id": UUID_1, "title": "New", "identifier": "PS-9"}}
    assert hook_module.created_issue([{"type": "text", "text": json.dumps(answer)}]) == {"id": "PS-9", "title": "New"}


def test_unknown_label_says_where_to_add_it(hook_module, config):
    reason = hook_module.validate({"title": "x", "labels": ["nope"]}, config)
    for words in ("config/linear-config.json", "valid_labels", "label_ids", "linear-labels.json"):
        assert words in reason, words
