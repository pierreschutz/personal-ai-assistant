import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "runner_jobs"))
import bob_runner as br  # noqa: E402
import handoff  # noqa: E402
import session_summary  # noqa: E402
from test_handoff_record import COMPLETE, assistant_text, tool_result, tool_use, user, write_transcript  # noqa: E402

# uv's standalone CPython builds for macOS lack time.tzset; macOS libc re-reads TZ on each
# localtime call anyway, so setting the env var is enough there.
tzset = getattr(time, "tzset", lambda: None)

MAC = {"env": {}, "platform": "darwin"}


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    s = tmp_path / "runner"
    monkeypatch.setattr(br, "STATE", s)
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setattr(handoff, "VAULT", vault)
    return s


def pick(tmp_path, entries, **kw):
    return handoff.pick_tier(str(write_transcript(tmp_path, entries)), **{**MAC, **kw})


def edit(path):
    return tool_use("Edit", {"file_path": str(path), "old_string": "a", "new_string": "b"})


# --- skip rows -------------------------------------------------------------------

def test_runner_child_skips(tmp_path):
    assert pick(tmp_path, [user("do the thing")], env={"BOB_RUNNER": "1"}) == ("skip", "runner-child")


def test_not_darwin_skips(tmp_path):
    assert pick(tmp_path, [user("do the thing")], platform="linux") == ("skip", "not-darwin")


def test_sdk_cli_entrypoint_skips(tmp_path):
    assert pick(tmp_path, [user("do the thing", entrypoint="sdk-cli")]) == ("skip", "not-cli")


def test_entrypoint_missing_is_judged_like_cli(tmp_path):
    assert pick(tmp_path, [user("do the thing"), assistant_text("done")]) == ("skip", "no-writes")


def test_cli_entrypoint_is_judged(tmp_path):
    entries = [user("do the thing", entrypoint="cli"), assistant_text("done"), user("and another")]
    assert pick(tmp_path, entries) == ("line", "q-and-a")


def test_no_message_skips(tmp_path):
    assert pick(tmp_path, [assistant_text("hello")]) == ("skip", "no-message")


def test_runner_turn_is_not_a_message(tmp_path):
    cmd, args = handoff.INJECTED.split(" ", 1)
    turn = f"<command-message>handoff</command-message>\n<command-name>{cmd}</command-name>\n<command-args>{args}</command-args>"
    assert pick(tmp_path, [user(turn)]) == ("skip", "no-message")


def test_thanks_after_record_skips(tmp_path):
    entries = [user("do it"), edit(ROOT / "a.py"), assistant_text(COMPLETE), user("thanks"), assistant_text("np")]
    assert pick(tmp_path, entries) == ("skip", "after-record-no-tools")


# --- full rows -------------------------------------------------------------

def test_edit_after_record_is_full(tmp_path):
    entries = [user("do it"), assistant_text(COMPLETE), user("one more"), edit(ROOT / "a.py"), tool_result()]
    assert pick(tmp_path, entries) == ("full", "durable-change")


def test_edit_before_record_only_is_q_and_a(tmp_path):
    entries = [user("do it"), edit(ROOT / "a.py"), assistant_text(COMPLETE), user("what's in a.py?"),
               tool_use("Read", {"file_path": str(ROOT / "a.py")})]
    assert pick(tmp_path, entries) == ("line", "q-and-a")


def test_scratchpad_and_local_writes_are_not_durable(tmp_path):
    entries = [user("draft it"),
               tool_use("Write", {"file_path": "/private/tmp/claude-501/x/scratchpad/a.md", "content": ""}),
               tool_use("Write", {"file_path": str(ROOT / ".local" / "runner" / "x"), "content": ""})]
    assert pick(tmp_path, entries) == ("line", "q-and-a")


def test_write_outside_repo_is_not_durable(tmp_path):
    entries = [user("draft it"), tool_use("Write", {"file_path": "/opt/elsewhere/a.md", "content": ""})]
    assert pick(tmp_path, entries) == ("line", "q-and-a")


@pytest.mark.parametrize("verb,durable", [("get_issue", False), ("list_comments", False),
                                          ("save_comment", True), ("save_issue", True),
                                          ("RetrieveEntities", False), ("QueryIssueActivity", False),
                                          ("ListIssues", False), ("PostComment", True), ("UpdateIssue", True)])
def test_linear_get_is_not_durable_save_is(tmp_path, verb, durable):
    entries = [user("check PS-1"), tool_use(f"mcp__claude_ai_Linear__{verb}", {})]
    assert pick(tmp_path, entries)[1] == ("durable-change" if durable else "q-and-a")


@pytest.mark.parametrize("name,durable", [("mcp__linear-server__get_issue", False),
                                          ("mcp__linear-server__create_issue", True),
                                          ("mcp__Linear__UpdateIssue", True),
                                          ("mcp__claude_ai_Gmail__search_threads", False),
                                          ("mcp__claude_ai_Gmail__send_message", True),
                                          ("mcp__claude_ai_Google_Calendar__list_events", False),
                                          ("mcp__claude_ai_Google_Calendar__create_event", True)])
def test_connector_writes_are_durable(tmp_path, name, durable):
    assert pick(tmp_path, [user("go"), tool_use(name, {})])[1] == ("durable-change" if durable else "q-and-a")


@pytest.mark.parametrize("inp,durable", [({"action": "read", "url": "u"}, False), ({"action": "list"}, False),
                                         ({"file_path": "a.html"}, True), ({"action": "publish"}, True)])
def test_artifact_read_is_not_durable_publish_is(tmp_path, inp, durable):
    assert pick(tmp_path, [user("go"), tool_use("Artifact", inp)])[1] == ("durable-change" if durable else "q-and-a")


@pytest.mark.parametrize("cmd,durable", [("git -C x commit -m y", True), ("git push origin main", True),
                                         ("gh pr merge 9 --squash", True), ("git log --oneline", False),
                                         ("cat a | grep commit", False)])
def test_bash_commits_and_pushes_are_durable(tmp_path, cmd, durable):
    assert pick(tmp_path, [user("go"), tool_use("Bash", {"command": cmd})])[1] == ("durable-change" if durable else "q-and-a")


def test_interrupted_manual_handoff_is_full(tmp_path):
    entries = [user("talk to me"), assistant_text("sure"),
               user("<command-name>/handoff</command-name>"), tool_use("Skill", {"skill": "handoff"})]
    assert pick(tmp_path, entries) == ("full", "interrupted-handoff")


# --- sensitive -------------------------------------------------------------------

def sensitive_vault(state):
    (handoff.VAULT / "life").mkdir(parents=True, exist_ok=True)
    (handoff.VAULT / "life" / "x.md").write_text("---\nsensitive: true\n---\nprivate\n")
    (handoff.VAULT / "life" / "y.md").write_text("---\ntitle: y\n---\n")


def test_sensitive_read_anywhere_is_full(tmp_path, state):
    sensitive_vault(state)
    entries = [user("look"), tool_use("Read", {"file_path": str(ROOT / "vault" / "life" / "x.md")}),
               assistant_text(COMPLETE), user("one more"), tool_use("Read", {"file_path": "/etc/hosts"})]
    assert pick(tmp_path, entries) == ("full", "sensitive")


def test_sensitive_in_bash_is_full(tmp_path, state):
    sensitive_vault(state)
    assert pick(tmp_path, [user("look"), tool_use("Bash", {"command": "cat vault/life/x.md"})]) == ("full", "sensitive")


def test_non_sensitive_read_is_not_full(tmp_path, state):
    sensitive_vault(state)
    entries = [user("look"), tool_use("Read", {"file_path": str(ROOT / "vault" / "life" / "y.md")})]
    assert pick(tmp_path, entries) == ("skip", "no-writes")


def test_sensitive_cache_rebuilt_when_stale(state):
    sensitive_vault(state)
    cache = state / "sensitive-paths.txt"
    state.mkdir(parents=True, exist_ok=True)
    cache.write_text("old/path.md\n")
    old = time.time() - 2 * 86400
    os.utime(cache, (old, old))
    assert handoff.sensitive_paths(handoff.VAULT) == {"life/x.md"}
    assert cache.read_text().split() == ["life/x.md"]


def test_sensitive_cache_reused_when_fresh(state):
    sensitive_vault(state)
    state.mkdir(parents=True, exist_ok=True)
    (state / "sensitive-paths.txt").write_text("cached/only.md\n")
    assert handoff.sensitive_paths(handoff.VAULT) == {"cached/only.md"}


def test_sensitive_path_with_a_space_survives_the_cache(tmp_path, state):
    (handoff.VAULT / "my notes.md").write_text("---\nsensitive: true\n---\nprivate\n")
    assert handoff.sensitive_paths(handoff.VAULT) == {"my notes.md"}  # writes the cache
    entries = [user("look"), tool_use("Read", {"file_path": str(ROOT / "vault" / "my notes.md")})]
    assert pick(tmp_path, entries) == ("full", "sensitive")  # reads it


# --- job interface -----------------------------------------------------------------

def test_tier_hint_wins(tmp_path):
    t = str(write_transcript(tmp_path, [user("hello there")]))
    assert handoff.tier({"transcript": t}, "full") == "full"


def test_tier_without_hint_picks(tmp_path, monkeypatch):
    t = str(write_transcript(tmp_path, [user("hello there"), edit(ROOT / "a.py")]))
    monkeypatch.setattr(handoff.sys, "platform", "darwin")
    monkeypatch.delenv("BOB_RUNNER", raising=False)
    monkeypatch.delenv("BOB_TEST_SESSION", raising=False)
    assert handoff.tier({"transcript": t}, None) == "full"


def test_tier_hint_line_is_recomputed(tmp_path, monkeypatch):
    monkeypatch.setattr(handoff, "pick_tier", lambda t, **kw: ("skip", "no-writes"))
    assert handoff.tier({"transcript": "x"}, "line") == "skip"
    monkeypatch.setattr(handoff, "pick_tier", lambda t, **kw: ("line", "q-and-a"))
    assert handoff.tier({"transcript": "x"}, "line") == "line"


def test_tier_without_hint_keeps_skip(monkeypatch):
    monkeypatch.setattr(handoff, "pick_tier", lambda t, **kw: ("skip", "no-message"))
    assert handoff.tier({"transcript": "x"}, None) == "skip"


# --- journal fallback entry -----------------------------------------------------------------------

from datetime import datetime  # noqa: E402

SID = "a1b2c3d4-full-session-id"


def light_payload(tmp_path):
    t = write_transcript(tmp_path, [user("summarise the plan please"), assistant_text("Here it is.")])
    return {"transcript": str(t), "session_id": SID, "cwd": str(tmp_path),
            "start": "2027-01-04T14:33:00-07:00", "date": "2027-01-04"}


def write_entry(payload):
    return handoff.write_fallback_entry(payload, "Planned the trip page. Wrote the plan.")


def test_parse_summary_plain_json():
    assert handoff.parse_summary('{"summary": "Did X."}') == "Did X."


def test_parse_summary_fenced_json():
    text = 'Here you go:\n```json\n{"summary": "Did X. Then Y."}\n```\nHope that helps'
    assert handoff.parse_summary(text) == "Did X. Then Y."


def test_parse_summary_garbage_is_the_summary():
    assert handoff.parse_summary("  Alex planned a page. {not json}  ") == "Alex planned a page. {not json}"


def test_journal_entry_format_matches_today():
    start = datetime.fromisoformat("2027-01-04T14:33:00-07:00")
    summary = "Planned the trip page. Wrote the plan."
    assert handoff.journal_entry(summary, SID, start) == (
        f"\n### 14:33 — Planned the trip page\n**Session:** `{SID}`\n{summary}\n")


def test_journal_entry_long_first_sentence_is_cut():
    start = datetime.fromisoformat("2027-01-04T09:05:00-07:00")
    heading = handoff.journal_entry("x" * 100, SID, start).split("\n")[1]
    assert heading == "### 09:05 — " + "x" * 77 + "..."


@pytest.fixture
def light_calls(monkeypatch):
    calls = {}

    def upsert(vault, day, session_id, entry, hhmm):
        calls["upsert"] = (day, session_id, entry)
        calls["hhmm"] = hhmm
        return Path(vault) / f"notes/journal/{day}/{hhmm.replace(':', '')}-{session_id[:8]}.md"

    def commit(vault, message, paths):
        calls["commit"] = (message, paths)
        return {"status": "pushed", "sha": "abc1234"}

    monkeypatch.setattr(handoff.vault_sync, "write_journal_entry", upsert)
    monkeypatch.setattr(handoff.vault_sync, "commit", commit)
    monkeypatch.setattr(handoff, "fallback_summary", lambda text: "Planned the trip page. Wrote the plan.")
    return calls


def test_fallback_entry_writes_and_commits(tmp_path, light_calls):
    out = write_entry(light_payload(tmp_path))
    day, sid, entry = light_calls["upsert"]
    assert (day, sid) == ("2027-01-04", SID) and f"**Session:** `{SID}`" in entry
    rel = "notes/journal/2027-01-04/1433-a1b2c3d4.md"
    assert light_calls["commit"] == ("docs: journal session entry 2027-01-04", [rel])
    assert out.status == "ok"
    assert {k: out.record[k] for k in ("mode", "tier", "journal", "commit")} == {
        "mode": "auto", "tier": "fallback", "journal": rel, "commit": "abc1234"}
    assert out.record["at"]


def _summary_fails(text):
    raise handoff.SummaryError("Not logged in")


def test_fallback_entry_commit_error_is_partial(tmp_path, light_calls, monkeypatch):
    def boom(*a, **k):
        raise handoff.vault_sync.GitError("conflict")
    monkeypatch.setattr(handoff.vault_sync, "commit", boom)
    out = write_entry(light_payload(tmp_path))
    assert out.status == "partial" and out.record["commit"] is None and "conflict" in out.detail


def test_fallback_entry_commit_not_pushed_is_partial(tmp_path, light_calls, monkeypatch):
    monkeypatch.setattr(handoff.vault_sync, "commit", lambda *a: {"status": "rejected", "sha": "def5678"})
    out = write_entry(light_payload(tmp_path))
    assert out.status == "partial" and out.record["commit"] == "def5678"


class StubRun:
    """subprocess.run for claude_print: records the call, returns a `claude -p --output-format json` reply."""
    def __init__(self, result="", returncode=0, stdout=None, stderr="", raises=None, **extra):
        self.calls, self.raises, self.returncode, self.stderr = [], raises, returncode, stderr
        self.stdout = stdout if stdout is not None else json.dumps({"result": result, "is_error": False, **extra})

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if self.raises:
            raise self.raises
        return type("P", (), {"stdout": self.stdout, "stderr": self.stderr, "returncode": self.returncode})()


def test_fallback_summary_asks_sonnet_for_json():
    run = StubRun('{"summary": "Did X."}')
    assert handoff.fallback_summary("User: hi", run=run) == "Did X."
    argv, kw = run.calls[0]
    assert argv[:2] == ["claude", "-p"] and argv[argv.index("--model") + 1] == "claude-sonnet-5-5"
    assert '"summary"' in kw["input"] and "<transcript>\nUser: hi\n</transcript>" in kw["input"]


def test_claude_print_runs_without_tools_settings_or_session():
    run = StubRun("ok")
    assert handoff.claude_print("hi", "m", run=run) == "ok"
    argv, kw = run.calls[0]
    for flag in ("--no-session-persistence", "--tools", "--setting-sources"):
        assert flag in argv
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--setting-sources") + 1] == ""
    assert kw["env"]["BOB_RUNNER"] == "1"  # so its SessionEnd hook does nothing
    assert "ANTHROPIC_API_KEY" not in argv


@pytest.mark.parametrize("run, reason", [
    (StubRun("  "), "empty reply"),
    (StubRun("Not logged in · Please run /login", is_error=True), "Not logged in · Please run /login"),
    (StubRun(stdout="", stderr="command not found", returncode=127), "exit 127: command not found"),
    (StubRun(raises=FileNotFoundError("claude")), "FileNotFoundError: claude"),
])
def test_claude_print_failure_names_the_reason(run, reason):
    with pytest.raises(handoff.SummaryError, match="^" + re.escape(reason)):
        handoff.claude_print("hi", "m", run=run)


def test_extract_transcript_text_limits(tmp_path):
    t = write_transcript(tmp_path, [user("a" * 600)] + [user("b" * 400)] * 100)
    text = handoff.extract_transcript_text(t)
    assert text.startswith("User: " + "a" * 500 + "...")
    assert len(text) <= 30000 + 2 * 100


# --- full tier -----------------------------------------------------------------------

def runner_turn():
    cmd, args = handoff.INJECTED.split(" ", 1)
    return user(f"<command-message>handoff</command-message>\n<command-name>{cmd}</command-name>\n"
                f"<command-args>{args}</command-args>")


def full_result(transcript, stream=br.Stream(False, 0, {}), timed_out=False):
    entry = {"job": "handoff", "key": SID, "payload": {"transcript": str(transcript), "session_id": SID}}
    return br.Result(entry, "full", 0, timed_out, None, stream)


def complete(data):
    return assistant_text("## Handoff Complete\n\n```handoff-record\n" + json.dumps(data) + "\n```")


def test_full_command_argv_and_cwd(tmp_path):
    wt = tmp_path / "worktree"
    wt.mkdir()
    cmd = handoff.command({"session_id": SID, "cwd": str(wt), "transcript": "t"}, "full")
    assert cmd.argv == ["claude", "-p", "--resume", SID, handoff.INJECTED, "--add-dir", str(handoff.VAULT), "--model", "opus",
                        "--permission-mode", "auto", "--permission-prompts", "none",
                        "--output-format", "stream-json", "--verbose", "--max-turns", "80"]
    assert (cmd.cwd, cmd.timeout, cmd.pull_vault) == (wt, 1200, True)


def test_seen_is_the_last_typed_message(tmp_path):
    typed = [user("first", uuid="u1"), assistant_text("ok"), user("second", uuid="u2")]
    # What the end of a session, a compaction and the runner's own turn add doesn't count
    noise = [user("<command-name>/exit</command-name>", uuid="u3"), user("recap", uuid="u4", isCompactSummary=True),
             {**runner_turn(), "uuid": "u5"}, user(handoff.INJECTED, uuid="u8"), user("skill text", uuid="u6", isMeta=True), tool_result()]
    seen = lambda entries: handoff.seen({"transcript": str(write_transcript(tmp_path, entries))})
    assert seen(typed) == seen(typed + noise) == "u2"
    assert seen(typed + [user("third", uuid="u7")]) == "u7"
    assert handoff.seen({"transcript": str(tmp_path / "gone.jsonl")}) is None and handoff.seen({}) is None


def test_every_summary_prompt_keeps_private_things_out():
    run = StubRun("Did X.")
    session_summary.generate_summary("User: hi", run=run)
    for prompt in (handoff.LINE_PROMPT, handoff.FALLBACK_PROMPT, run.calls[0][1]["input"]):
        assert session_summary.PRIVACY in prompt


def test_command_may_write_a_vault_outside_its_folder(tmp_path):
    cwd = tmp_path / "worktree"
    cwd.mkdir()
    argv = handoff.command({"session_id": SID, "cwd": str(cwd), "transcript": "t"}, "full").argv
    assert argv[argv.index("--add-dir") + 1] == str(handoff.VAULT)
    assert "--add-dir" not in handoff.command({"session_id": SID, "cwd": str(tmp_path), "transcript": "t"}, "full").argv


def test_edit_in_a_linked_worktree_is_durable(tmp_path, monkeypatch):
    main, tree = tmp_path / "main", tmp_path / "tree"
    monkeypatch.setattr(handoff, "ROOT", main)
    monkeypatch.setattr(handoff, "project_root", lambda folder: main if Path(folder) == tree else Path(folder))
    assert pick(tmp_path, [user("fix it", cwd=str(tree)), edit(tree / "a.py")]) == ("full", "durable-change")
    other = tmp_path / "other"
    assert pick(tmp_path, [user("fix it", cwd=str(other)), edit(other / "a.py")]) == ("line", "q-and-a")


def test_session_in_a_subfolder_counts_edits_in_its_whole_worktree(tmp_path, monkeypatch):
    main, tree = tmp_path.resolve() / "main", tmp_path.resolve() / "tree"
    (main / "vault").mkdir(parents=True)
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "start"], ["worktree", "add", "-q", str(tree)]):
        subprocess.run(["git", "-c", "user.name=Alex", "-c", "user.email=alex@example.com", "-C", str(main), *args], check=True)
    (tree / "app").mkdir()
    monkeypatch.setattr(handoff, "ROOT", main)
    assert pick(tmp_path, [user("fix it", cwd=str(tree / "app")), edit(tree / "docs" / "a.md")]) == ("full", "durable-change")


def test_full_command_missing_cwd_falls_back_to_root(tmp_path):
    cmd = handoff.command({"session_id": SID, "cwd": str(tmp_path / "gone"), "transcript": "t"}, "full")
    assert cmd.cwd == handoff.ROOT


def test_full_after_ok_needs_new_record(tmp_path):
    t = write_transcript(tmp_path, [user("go"), complete({"mode": "manual", "commit": "a1"}), runner_turn(),
                                    complete({"mode": "auto", "commit": "b2"})])
    out = handoff.after(full_result(t))
    assert out.status == "ok" and out.record == {"mode": "auto", "commit": "b2"}


def test_full_after_old_record_only_fails(tmp_path):
    t = write_transcript(tmp_path, [user("go"), complete({"mode": "manual", "commit": "a1"}), runner_turn(),
                                    assistant_text("I could not finish.")])
    out = handoff.after(full_result(t))
    assert (out.status, out.detail) == ("failed", "no new handoff-record block")


def test_full_after_commit_null_is_partial(tmp_path):
    t = write_transcript(tmp_path, [user("go"), runner_turn(), complete({"mode": "auto", "commit": None})])
    out = handoff.after(full_result(t))
    assert (out.status, out.detail, out.record["commit"]) == ("partial", "commit failed", None)


def test_full_after_denials_partial(tmp_path):
    t = write_transcript(tmp_path, [user("go"), runner_turn(), complete({"mode": "auto", "commit": "b2"})])
    out = handoff.after(full_result(t, br.Stream(False, 2, {})))
    assert out.status == "partial" and out.record["commit"] == "b2"


def test_full_after_is_error_failed(tmp_path):
    t = write_transcript(tmp_path, [user("go"), runner_turn(), complete({"mode": "auto", "commit": "b2"})])
    assert handoff.after(full_result(t, br.Stream(True, 0, {}))).status == "failed"


def test_vault_override(monkeypatch, tmp_path):
    monkeypatch.setenv("BOB_RUNNER_VAULT", str(tmp_path))
    import importlib
    assert importlib.reload(handoff).VAULT == tmp_path
    monkeypatch.delenv("BOB_RUNNER_VAULT")
    assert importlib.reload(handoff).VAULT == handoff.ROOT / "vault"


def test_full_command_uses_the_folder_the_session_started_in(tmp_path):
    # Claude Code files a transcript under the folder the session started in; --resume must run from there,
    # even when the session moved into a worktree before it closed.
    start, later = tmp_path / "root", tmp_path / "root" / "code" / "worktrees" / "wt"
    later.mkdir(parents=True)
    t = write_transcript(tmp_path, [user("go", cwd=str(start)), user("next", cwd=str(later))])
    cmd = handoff.command({"session_id": SID, "cwd": str(later), "transcript": str(t)}, "full")
    assert cmd.cwd == start


@pytest.mark.parametrize("name", ["/handoff", "/personal-life-management:handoff"])
def test_typed_handoff_cut_off_is_full(tmp_path, name):
    # Claude Code records a typed plugin skill under its qualified name, with no Skill tool use
    entries = [user("talk to me"), assistant_text("sure"),
               user(f"<command-message>handoff</command-message>\n<command-name>{name}</command-name>"),
               tool_use("Read", {"file_path": "/etc/hosts"})]
    assert pick(tmp_path, entries) == ("full", "interrupted-handoff")


def test_other_plugin_command_is_not_a_handoff(tmp_path):
    entries = [user("<command-name>/personal-life-management:handoff-review</command-name>"),
               tool_use("Read", {"file_path": "/etc/hosts"})]
    assert pick(tmp_path, entries) == ("skip", "no-writes")


def subagent(transcript, entries):
    d = Path(transcript).with_suffix("") / "subagents"
    d.mkdir(parents=True, exist_ok=True)
    (d / "agent-x.jsonl").write_text("".join(json.dumps({**e, "isSidechain": True}) + "\n" for e in entries))


def stamped(entry, ts):
    return {**entry, "timestamp": ts}


def test_subagent_edit_is_durable(tmp_path):
    t = write_transcript(tmp_path, [user("build it"), tool_use("Agent", {"prompt": "implement"})])
    subagent(t, [stamped(edit(ROOT / "a.py"), "2027-01-04T21:00:00Z")])
    assert handoff.pick_tier(str(t), **MAC) == ("full", "durable-change")


def test_subagent_reads_only_are_q_and_a(tmp_path):
    t = write_transcript(tmp_path, [user("look into it"), tool_use("Agent", {"prompt": "explore"})])
    subagent(t, [stamped(tool_use("Read", {"file_path": str(ROOT / "a.py")}), "2027-01-04T21:00:00Z")])
    assert handoff.pick_tier(str(t), **MAC) == ("line", "q-and-a")


def test_subagent_edit_before_record_does_not_count(tmp_path):
    t = write_transcript(tmp_path, [user("build it"), tool_use("Agent", {"prompt": "implement"}),
                                    stamped(assistant_text(COMPLETE), "2027-01-04T21:30:00Z"),
                                    user("what changed?"), tool_use("Read", {"file_path": "/etc/hosts"})])
    subagent(t, [stamped(edit(ROOT / "a.py"), "2027-01-04T21:00:00Z")])
    assert handoff.pick_tier(str(t), **MAC) == ("line", "q-and-a")


def test_subagent_edit_after_record_counts(tmp_path):
    t = write_transcript(tmp_path, [user("build it"), stamped(assistant_text(COMPLETE), "2027-01-04T21:30:00Z"),
                                    user("one more"), tool_use("Agent", {"prompt": "implement"})])
    subagent(t, [stamped(edit(ROOT / "a.py"), "2027-01-04T21:45:00Z")])
    assert handoff.pick_tier(str(t), **MAC) == ("full", "durable-change")


def test_subagent_sensitive_read_is_full(tmp_path, state):
    sensitive_vault(state)
    t = write_transcript(tmp_path, [user("look"), tool_use("Agent", {"prompt": "read my notes"})])
    subagent(t, [stamped(tool_use("Read", {"file_path": str(ROOT / "vault" / "life" / "x.md")}), "2027-01-04T21:00:00Z")])
    assert handoff.pick_tier(str(t), **MAC) == ("full", "sensitive")


# --- journal fallback -------------------------------------------

@pytest.fixture
def journal_calls(light_calls, monkeypatch):
    light_calls["has"] = False
    light_calls["commits"] = []
    monkeypatch.setattr(handoff.vault_sync, "has_journal_entry", lambda vault, day, sid: light_calls["has"])

    def commit(vault, message, paths):
        light_calls["commits"].append(message)
        return {"status": "pushed", "sha": "abc1234"}
    monkeypatch.setattr(handoff.vault_sync, "commit", commit)
    monkeypatch.setattr(handoff, "extract_transcript_text", lambda path: "User: hi")
    return light_calls


def failed_full(tmp_path, attempts, **payload):
    t = write_transcript(tmp_path, [user("go", timestamp="2027-01-04T21:33:00Z"), runner_turn(),
                                    assistant_text("I could not finish.")])
    result = full_result(t)
    result.entry.update(attempts=attempts)
    result.entry["payload"].update(payload)
    return result


def test_fallback_entry_commits_once(tmp_path, journal_calls):
    out = write_entry(light_payload(tmp_path))
    assert out.status == "ok"
    assert journal_calls["commits"] == ["docs: journal session entry 2027-01-04"]
    assert journal_calls["hhmm"] == "14:33"


def test_fallback_entry_without_start_dates_from_transcript(tmp_path, journal_calls, monkeypatch):
    monkeypatch.setenv("TZ", "America/Denver")
    tzset()
    try:
        t = write_transcript(tmp_path, [user("summarise please", timestamp="2027-01-05T05:12:00Z")])
        write_entry({"transcript": str(t), "session_id": SID})
        day, _, entry = journal_calls["upsert"]
        assert day == "2027-01-04" and entry.startswith("\n### 22:12 — ")
    finally:
        monkeypatch.undo()
        tzset()


def test_failed_last_attempt_writes_fallback_entry(tmp_path, journal_calls):
    out = handoff.after(failed_full(tmp_path, br.MAX_ATTEMPTS, date="2027-01-04",
                                    start="2027-01-04T14:33:00-07:00"))
    assert out.status == "failed"
    assert out.detail == "no new handoff-record block; journal fallback written"
    day, sid, entry = journal_calls["upsert"]
    assert (day, sid) == ("2027-01-04", SID) and entry.startswith("\n### 14:33 — Planned the trip page\n")


def test_failed_first_attempt_writes_nothing(tmp_path, journal_calls):
    out = handoff.after(failed_full(tmp_path, 1))
    assert out.detail == "no new handoff-record block" and "upsert" not in journal_calls


def test_fallback_never_overwrites_an_entry(tmp_path, journal_calls):
    journal_calls["has"] = True
    out = handoff.after(failed_full(tmp_path, br.MAX_ATTEMPTS))
    assert out.detail.endswith("; journal entry already present") and "upsert" not in journal_calls


def test_fallback_summary_failure_is_noted(tmp_path, journal_calls, monkeypatch):
    monkeypatch.setattr(handoff, "fallback_summary", _summary_fails)
    out = handoff.after(failed_full(tmp_path, br.MAX_ATTEMPTS))
    assert out.status == "failed" and out.detail.endswith("; journal fallback: summary call failed: Not logged in")


def test_vault_commit_is_durable(tmp_path):
    assert pick(tmp_path, [user("go"), tool_use("Bash", {"command": 'vault-commit -m "x" a.md'})])[1] == "durable-change"


# --- test, no-writes and line tiers -----------------------------------------

def test_test_session_env_skips(tmp_path):
    entries = [user("go"), edit(ROOT / "a.py")]
    assert pick(tmp_path, entries, env={"BOB_TEST_SESSION": "1"}) == ("skip", "test-session")


def test_one_message_no_tools_skips(tmp_path):
    assert pick(tmp_path, [user("what is 2+2?"), assistant_text("4")]) == ("skip", "no-writes")


def test_read_only_conversation_is_line(tmp_path):
    two = [user("look"), tool_use("Read", {"file_path": "/etc/hosts"}), user("and again?"), assistant_text("ok")]
    assert pick(tmp_path, two) == ("line", "q-and-a")
    assert pick(tmp_path, [user("what is here?"), tool_use("Bash", {"command": "ls"})]) == ("line", "q-and-a")


def test_two_messages_no_tools_is_line(tmp_path):
    assert pick(tmp_path, [user("hi"), assistant_text("hello"), user("why?"), assistant_text("because")]) == ("line", "q-and-a")


def test_durable_change_stays_full(tmp_path):
    assert pick(tmp_path, [user("fix it"), edit(ROOT / "a.py")]) == ("full", "durable-change")


def test_subagent_write_is_full(tmp_path):
    t = write_transcript(tmp_path, [user("ship it"), tool_use("Agent", {"prompt": "commit the work"})])
    subagent(t, [stamped(tool_use("Bash", {"command": "git commit -m x"}), "2027-01-04T21:00:00Z")])
    assert handoff.pick_tier(str(t), **MAC)[0] == "full"


def test_sensitive_read_stays_full(tmp_path, state):
    sensitive_vault(state)
    entries = [user("what do my notes say?"), tool_use("Read", {"file_path": str(ROOT / "vault" / "life" / "x.md")})]
    assert pick(tmp_path, entries) == ("full", "sensitive")


# --- line tier ---------------------------------------------------------------------

LINE_SENTENCE = "Alex asked how far ahead the forecast goes; Bob said seven days."


def line_result(payload):
    entry = {"job": "handoff", "key": SID, "attempts": 1, "payload": payload}
    return br.Result(entry, "line", None, False, None, None)


@pytest.fixture
def line_calls(light_calls, monkeypatch):
    light_calls["prompts"] = []

    def summary(text, prompt=None):
        light_calls["prompts"].append(prompt)
        return LINE_SENTENCE
    monkeypatch.setattr(handoff, "fallback_summary", summary)
    monkeypatch.setattr(handoff.vault_sync, "has_journal_entry", lambda *a: False)
    return light_calls


def test_line_tier_runs_no_subprocess(tmp_path):
    assert handoff.command(light_payload(tmp_path), "line") is None


def test_line_prompt_asks_for_one_sentence_json():
    assert "one sentence" in handoff.LINE_PROMPT and '{"summary":' in handoff.LINE_PROMPT


def test_line_after_writes_one_sentence_entry(tmp_path, line_calls):
    out = handoff.after(line_result(light_payload(tmp_path)))
    assert out.status == "ok"
    assert line_calls["prompts"] == [handoff.LINE_PROMPT]
    day, sid, entry = line_calls["upsert"]
    assert LINE_SENTENCE in entry and f"**Session:** `{SID}`" in entry
    assert out.record["tier"] == "line" and out.record["mode"] == "auto"
    assert out.record["journal"] == "notes/journal/2027-01-04/1433-a1b2c3d4.md"
    assert out.record["commit"] == "abc1234" and out.record["at"]
    assert not any("session-handoffs" in str(p) for p in line_calls["commit"][1])


def test_line_after_keeps_existing_entry(tmp_path, line_calls, monkeypatch):
    monkeypatch.setattr(handoff.vault_sync, "has_journal_entry", lambda *a: True)
    out = handoff.after(line_result(light_payload(tmp_path)))
    assert (out.status, out.detail) == ("ok", "journal entry already present")
    assert "upsert" not in line_calls and "commit" not in line_calls


def test_line_summary_failure_fails_without_writing(tmp_path, line_calls, monkeypatch):
    def boom(text, prompt=None):
        raise handoff.SummaryError("timeout")
    monkeypatch.setattr(handoff, "fallback_summary", boom)
    out = handoff.after(line_result(light_payload(tmp_path)))
    assert out.status == "failed" and "timeout" in out.detail
    assert "upsert" not in line_calls


# --- private sessions, and the second look at a tier -------------------------------------------------------

@pytest.mark.parametrize("skill", ["my-skill", "personal-life-management:my-skill"])
def test_sensitive_skill_is_full(tmp_path, monkeypatch, skill):
    monkeypatch.setattr(handoff, "SENSITIVE_SKILLS", {"my-skill"})
    assert pick(tmp_path, [user("open my notes"), tool_use("Skill", {"skill": skill})]) == ("full", "sensitive")


def test_grep_under_sensitive_folder_is_full(tmp_path, state):
    sensitive_vault(state)
    entries = [user("find it"), tool_use("Grep", {"pattern": "foo", "path": str(ROOT / "vault" / "life")})]
    assert pick(tmp_path, entries) == ("full", "sensitive")


def test_glob_naming_sensitive_file_is_full(tmp_path, state):
    sensitive_vault(state)
    entries = [user("find it"), tool_use("Glob", {"pattern": "vault/life/x.md"})]
    assert pick(tmp_path, entries) == ("full", "sensitive")


def test_grep_of_other_folder_is_not_sensitive(tmp_path, state):
    sensitive_vault(state)
    entries = [user("find it"), tool_use("Grep", {"pattern": "foo", "path": str(ROOT / "scripts")}),
               tool_use("Bash", {"command": "ls"})]
    assert pick(tmp_path, entries) == ("line", "q-and-a")


def test_line_prompt_forbids_private_detail():
    assert "Never quote or detail anything private" in handoff.LINE_PROMPT


def test_tier_recheck_ignores_hook_time_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BOB_TEST_SESSION", "1")
    monkeypatch.setenv("BOB_RUNNER", "1")
    monkeypatch.setattr(handoff.sys, "platform", "darwin")
    t = str(write_transcript(tmp_path, [user("look"), tool_use("Bash", {"command": "ls"})]))
    assert handoff.tier({"transcript": t}, "line") == "line"


def test_one_message_read_only_tools_skips(tmp_path):
    entries = [user("what is in my brief?"), tool_use("Read", {"file_path": str(ROOT / "vault" / "life" / "alex-brief.md")}),
               tool_use("Grep", {"pattern": "x"}), tool_use("ToolSearch", {"query": "x"})]
    assert pick(tmp_path, entries) == ("skip", "no-writes")


def test_two_messages_read_only_is_still_line(tmp_path):
    entries = [user("look"), tool_use("Read", {"file_path": "/etc/hosts"}), user("more"), assistant_text("ok")]
    assert pick(tmp_path, entries) == ("line", "q-and-a")


def test_line_empty_summary_fails_without_writing(tmp_path, line_calls, monkeypatch):
    monkeypatch.setattr(handoff, "fallback_summary", lambda text, prompt=None: "  \n")
    out = handoff.after(line_result(light_payload(tmp_path)))
    assert (out.status, out.detail) == ("failed", "empty summary")
    assert "upsert" not in line_calls and "commit" not in line_calls
