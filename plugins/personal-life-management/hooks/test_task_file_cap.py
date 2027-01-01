import importlib.util
import json
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).with_name("task-file-cap.py")
spec = importlib.util.spec_from_file_location("task_file_cap", HOOK)
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)


def words(n, w="w"):
    return " ".join([w] * n)


def test_write_over_cap_denied():
    reason = hook.decide("Write", {"file_path": "/x/vault/tasks/PS-7.md", "content": words(401)})
    assert "401 words" in reason and "Trim first" in reason


def test_write_at_cap_allowed():
    assert hook.decide("Write", {"file_path": "/x/vault/tasks/PS-7.md", "content": words(400)}) is None


def make_file(tmp_path, n, name="PS-7.md"):
    d = tmp_path / "vault" / "tasks"
    d.mkdir(parents=True, exist_ok=True)
    f = d / name
    f.write_text(words(n, "a") + "\n")
    return str(f)


def test_edit_counts_resulting_file(tmp_path):
    f = make_file(tmp_path, 390)
    edit = {"file_path": f, "old_string": "a a", "new_string": "a a " + words(20, "b")}
    assert "410 words" in hook.decide("Edit", edit)


def test_edit_replace_all_counts_every_occurrence(tmp_path):
    f2 = tmp_path / "vault" / "tasks" / "PS-8.md"
    f2.parent.mkdir(parents=True)
    f2.write_text("a a x a a\n")
    both = {"file_path": str(f2), "old_string": "a a", "new_string": "a a " + words(2, "b"), "replace_all": True}
    assert hook.words_after("Edit", both) == 9
    assert hook.words_after("Edit", dict(both, replace_all=False)) == 7


def test_multiedit_applies_in_order(tmp_path):
    f = make_file(tmp_path, 399)
    edits = [{"old_string": "a a", "new_string": "a a b"}, {"old_string": " b", "new_string": " b c"}]
    assert hook.words_after("MultiEdit", {"file_path": f, "edits": edits}) == 401


def test_edit_old_string_missing_is_none(tmp_path):
    f = make_file(tmp_path, 10)
    assert hook.words_after("Edit", {"file_path": f, "old_string": "zzz", "new_string": "y"}) is None


def test_edit_that_shrinks_over_cap_file_allowed(tmp_path):
    f = make_file(tmp_path, 520)
    edit = {"file_path": f, "old_string": words(60, "a"), "new_string": ""}
    assert hook.decide("Edit", edit) is None


def test_edit_that_grows_over_cap_file_denied(tmp_path):
    f = make_file(tmp_path, 520)
    edit = {"file_path": f, "old_string": "a", "new_string": "a b"}
    assert "521 words" in hook.decide("Edit", edit)


def test_prompt_file_and_non_vault_ignored():
    big = words(900)
    assert hook.decide("Write", {"file_path": "/x/vault/tasks/PS-7.prompt.md", "content": big}) is None
    assert hook.decide("Write", {"file_path": "/x/tasks/PS-7.md", "content": big}) is None


def run_script(raw):
    return subprocess.run([sys.executable, str(HOOK)], input=raw, capture_output=True, text=True)


def test_hook_output_shape():
    payload = {"tool_name": "Write", "tool_input": {"file_path": "/x/vault/tasks/PS-7.md", "content": words(450)}}
    r = run_script(json.dumps(payload))
    assert r.returncode == 0
    out = json.loads(r.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse" and out["permissionDecision"] == "deny"
    assert "450 words" in out["permissionDecisionReason"]
    payload["tool_input"]["content"] = words(5)
    ok = run_script(json.dumps(payload))
    assert ok.returncode == 0 and ok.stdout == ""
    bad = run_script("not json")
    assert bad.returncode == 0 and bad.stdout == ""


def test_edit_keeping_over_cap_count_allowed(tmp_path):
    f = make_file(tmp_path, 560)
    edit = {"file_path": f, "old_string": "a a", "new_string": "b b"}
    assert hook.words_after("Edit", edit) == 560
    assert hook.decide("Edit", edit) is None


def test_multiedit_that_shrinks_over_cap_file_allowed(tmp_path):
    f = make_file(tmp_path, 520)
    edits = [{"old_string": words(30, "a"), "new_string": ""}, {"old_string": words(10, "a"), "new_string": ""}]
    assert hook.decide("MultiEdit", {"file_path": f, "edits": edits}) is None
