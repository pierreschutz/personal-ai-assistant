import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import handoff_record as hr  # noqa: E402

BLOCK = '```handoff-record\n{"mode": "manual", "tier": "full", "commit": "abc1234"}\n```'
COMPLETE = "## Handoff Complete\n\n- Journal: notes/journal/2027-01-04.md\n\n" + BLOCK


def user(text, **kw):
    return {"type": "user", "message": {"role": "user", "content": text}, **kw}


def assistant_text(text, **kw):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}, **kw}


def tool_use(name, tool_input):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "t1", "name": name, "input": tool_input}]}}


def tool_result():
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}}


def write_transcript(tmp_path, entries):
    p = tmp_path / "t.jsonl"
    p.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return p


def test_no_record(tmp_path):
    t = write_transcript(tmp_path, [user("hello there"), assistant_text("hi")])
    assert hr.last_record(t) is None
    assert hr.work_after(t).messages == ["hello there"]


def test_last_valid_record_wins_and_malformed_is_skipped(tmp_path):
    t = write_transcript(tmp_path, [user("do it"), assistant_text(COMPLETE),
                                    user("more"), assistant_text("```handoff-record\n{not json\n```")])
    r = hr.last_record(t)
    assert r.data["commit"] == "abc1234" and r.index == 1


def test_non_object_block_is_skipped(tmp_path):
    t = write_transcript(tmp_path, [assistant_text("```handoff-record\n[1, 2]\n```")])
    assert hr.last_record(t) is None


@pytest.mark.parametrize("text", ["/handoff [bob-runner] unattended run", "/personal-life-management:handoff [bob-runner] x"])
def test_runner_turn_stored_as_plain_text_is_not_typed(text):
    assert hr.typed_text(user(text)) is None  # how Claude Code stores it when the session lacks the skill


@pytest.mark.parametrize("text", ["/handoff", "/handoff with a prompt", "what does /handoff [bob-runner] do?"])
def test_a_typed_handoff_still_counts(text):
    assert hr.typed_text(user(text)) == text


def test_work_after_record(tmp_path):
    t = write_transcript(tmp_path, [user("first ask"), assistant_text(COMPLETE), user("thanks!"),
                                    tool_use("Edit", {"file_path": "/x"}), tool_result()])
    w = hr.work_after(t, hr.last_record(t))
    assert w.messages == ["thanks!"]
    assert w.tool_uses == [hr.ToolUse("Edit", {"file_path": "/x"})]


def test_block_outside_main_thread_does_not_count(tmp_path):
    t = write_transcript(tmp_path, [
        {"type": "api-request-blob", "message": {"role": "assistant", "content": [{"type": "text", "text": COMPLETE}]}},
        assistant_text(COMPLETE, isSidechain=True),
        user("look at this: " + COMPLETE)])
    assert hr.last_record(t) is None


@pytest.mark.parametrize("text", [
    "[bob-runner] /handoff — unattended run at session end",
    "<command-message>handoff</command-message>\n<command-name>/handoff</command-name>\n"
    "<command-args>[bob-runner] unattended</command-args>"])
def test_runner_turns_are_not_the_users(tmp_path, text):
    t = write_transcript(tmp_path, [user(text)])
    assert hr.work_after(t).messages == []


def test_meta_tool_result_and_interrupt_are_not_the_users(tmp_path):
    slash = "<command-name>/handoff</command-name>\n<command-args></command-args>"
    t = write_transcript(tmp_path, [user("skill body", isMeta=True), tool_result(),
                                    user("[Request interrupted by user]"), user(slash)])
    assert hr.work_after(t).messages == [slash]


def test_text_block_content_counts(tmp_path):
    t = write_transcript(tmp_path, [{"type": "user", "message": {"role": "user", "content": [
        {"type": "text", "text": "pasted with an image"}, {"type": "image"}]}}])
    assert hr.work_after(t).messages == ["pasted with an image"]


def test_missing_file_and_garbage_lines(tmp_path):
    assert hr.last_record(tmp_path / "nope.jsonl") is None
    assert hr.work_after(tmp_path / "nope.jsonl") == hr.Work([], [])
    p = tmp_path / "g.jsonl"
    p.write_text('not json\n{"type": "user", "message": {"role": "user", "content": "hi there"}}\n{"trunc')
    assert hr.work_after(p).messages == ["hi there"]


@pytest.mark.parametrize("text", [
    "<command-name>/clear</command-name>\n            <command-message>clear</command-message>\n            <command-args></command-args>",
    "<command-name>/model</command-name>\n<command-args>opus</command-args>",
    "<task-notification>\n<task-id>abc</task-id>\n</task-notification>",
    "<local-command-stdout>Set model to opus</local-command-stdout>",
    "<local-command-caveat>Caveat: the messages below</local-command-caveat>",
    "<bash-stdout>ok</bash-stdout><bash-stderr></bash-stderr>"])
def test_system_and_builtin_entries_are_not_the_users(tmp_path, text):
    t = write_transcript(tmp_path, [user(text)])
    assert hr.work_after(t).messages == []


@pytest.mark.parametrize("text", [
    "<bash-input>git status</bash-input>",
    "<command-message>personal-life-management:handoff</command-message>\n"
    "<command-name>/personal-life-management:handoff</command-name>\n<command-args></command-args>"])
def test_typed_shell_and_skill_commands_are_the_users(tmp_path, text):
    t = write_transcript(tmp_path, [user(text)])
    assert hr.work_after(t).messages == [text]


def test_example_block_quoted_mid_message_does_not_count(tmp_path):
    t = write_transcript(tmp_path, [assistant_text("Handoff Complete ends with a block like:\n\n" + BLOCK
                                                   + "\n\nThe hook parses it.")])
    assert hr.last_record(t) is None


def test_block_outside_a_handoff_complete_message_does_not_count(tmp_path):
    t = write_transcript(tmp_path, [assistant_text("Here is the format:\n\n" + BLOCK)])
    assert hr.last_record(t) is None


def test_trailing_whitespace_after_block_still_counts(tmp_path):
    t = write_transcript(tmp_path, [assistant_text(COMPLETE + "\n\n")])
    assert hr.last_record(t).data["commit"] == "abc1234"


def test_yaml_block_counts_and_keeps_scalars_as_strings(tmp_path):
    pytest.importorskip("yaml")
    yaml_block = ("```handoff-record\nsession: a1b2c3d4\ntime: 2027-01-04 15:47\ntask_files: []\n"
                  "linear:\n  PS-12: c1d2e3f4\ncommit: 1234567\n```")
    t = write_transcript(tmp_path, [assistant_text("## Handoff Complete\n\n" + yaml_block)])
    assert hr.last_record(t).data == {"session": "a1b2c3d4", "time": "2027-01-04 15:47", "task_files": [],
                                      "linear": {"PS-12": "c1d2e3f4"}, "commit": "1234567", "files": []}


def test_yaml_null_commit_is_none():
    pytest.importorskip("yaml")
    entry = assistant_text("## Handoff Complete\n\n```handoff-record\nmode: auto\ncommit: null\n```")
    assert hr.record_in(entry) == {"mode": "auto", "commit": None}


def test_lowercase_handoff_complete_counts(tmp_path):
    t = write_transcript(tmp_path, [assistant_text("## Handoff complete\n\n" + BLOCK)])
    assert hr.last_record(t).data["commit"] == "abc1234"


def test_record_in_matches_last_record(tmp_path):
    entries = [user("go"), assistant_text(COMPLETE)]
    t = write_transcript(tmp_path, entries)
    assert hr.record_in(entries[1]) == hr.last_record(t).data == {"mode": "manual", "tier": "full", "commit": "abc1234"}
    assert hr.record_in(entries[0]) is None


def test_record_in_ignores_quoted_block_in_normal_reply():
    assert hr.record_in(assistant_text("Here is an example:\n" + BLOCK + "\nThat's the format.")) is None
    assert hr.record_in(assistant_text("Example only:\n" + BLOCK)) is None  # ends with a block, but no "Handoff Complete"


SKILL_DIR = Path(__file__).resolve().parents[1] / "plugins/personal-life-management/skills/handoff"


def test_skill_example_block_parses(tmp_path):
    # In SKILL.md itself: unattended runs made up their own keys while it sat in templates.md
    example = hr.BLOCK_RE.search((SKILL_DIR / "SKILL.md").read_text())
    assert example, "SKILL.md carries a handoff-record example"
    t = write_transcript(tmp_path, [user("go"), assistant_text("## Handoff Complete\n\n" + example.group(0))])
    data = hr.last_record(t).data
    assert set(data) == {"mode", "tier", "tickets", "journal", "linear", "files", "commit"}
    assert "```handoff-record" not in (SKILL_DIR / "references" / "templates.md").read_text()


@pytest.mark.parametrize("data", [
    {"handoff": "session-handoffs/a.md", "task_files": ["tasks/PS-1.md"], "prompts": ["tasks/PS-1.prompt.md"]},
    {"handoff": "vault/session-handoffs/a.md", "tasks": ["vault/tasks/PS-1.md"], "prompts": "vault/tasks/PS-1.prompt.md"},
    {"files": ["vault/session-handoffs/a.md", "tasks/PS-1.md"], "task_files": ["tasks/PS-1.md"],
     "prompts": ["tasks/PS-1.prompt.md"]},
])
def test_other_shapes_are_read_as_files(data):
    entry = assistant_text("## Handoff Complete\n\n```handoff-record\n" + json.dumps(data) + "\n```")
    assert hr.record_in(entry)["files"] == ["session-handoffs/a.md", "tasks/PS-1.md", "tasks/PS-1.prompt.md"]


def test_empty_handoff_gives_no_files():
    entry = assistant_text('## Handoff Complete\n\n```handoff-record\n{"handoff": null, "task_files": null}\n```')
    assert hr.record_in(entry)["files"] == []


def test_json_fence_with_wrapper_key_counts():
    block = '```json\n{"handoff_record": {"journal": "notes/journal/2027-01-04.md", "commit": "abc1234"}}\n```'
    assert hr.record_in(assistant_text("## Handoff Complete\n\n" + block))["commit"] == "abc1234"
    assert hr.record_in(assistant_text('## Handoff Complete\n\n```json\n{"commit": "abc1234"}\n```')) is None
    assert hr.record_in(assistant_text("Example only:\n" + block)) is None


def test_skill_names_the_runner_mark_and_drops_manual_only():
    text = (SKILL_DIR / "SKILL.md").read_text()
    assert hr.RUNNER_MARK in text and "handoff-record" in text
    assert "Manual only" not in text and "Manual invocation only" not in text
