import importlib.util
from datetime import date
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("open_items", Path(__file__).with_name("open_items.py"))
oi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oi)
TODAY = date(2026, 11, 24)


SKILL = Path(__file__).parents[1] / "skills" / "handoff"


def handoff(vault, name, body):
    p = vault / "session-handoffs" / f"{name}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body)
    return p


def texts(items):
    return [i.text for i in items]


def test_only_candidate_tickets_are_listed(tmp_path):
    # Handoffs don't hold tasks: old Next Steps and stray boxes are ignored
    handoff(tmp_path, "20261123-1000-a", "## Work Completed\n- did a thing\n- [ ] boxed elsewhere\n"
            "## Next Steps\n- [ ] call the bank\n- plain open\n"
            "## Candidate tickets\n- [ ] Print a saved trip on one page (trip-app)\n- plain candidate\n"
            "- [x] finished\n  - nested detail\n## Context & Notes\n- note\n")
    assert texts(oi.scan(tmp_path, TODAY, 14)) == ["Print a saved trip on one page (trip-app)", "plain candidate"]


def test_struck_and_empty_candidates_are_not_listed(tmp_path):
    handoff(tmp_path, "20261123-1000-a", "### Candidate tickets\n- ~~old~~ created PS-1\n- [ ] ~~old box~~ Done 11-20\n"
            "- None\n- [ ] Pay it (~~once landed~~ landed)\n")
    assert texts(oi.scan(tmp_path, TODAY, 14)) == ["Pay it (~~once landed~~ landed)"]


def test_window_and_order_come_from_the_filename(tmp_path):
    body = "## Candidate tickets\n- [ ] {}\n"
    old = handoff(tmp_path, "20261101-1000-old", body.format("too old"))
    handoff(tmp_path, "20261120-1000-mid", body.format("mid"))
    handoff(tmp_path, "20261123-1000-new", body.format("new"))
    old.touch()  # an edit must not move a file up
    handoff(tmp_path, "prompts/20261123-1000-p", body.format("a prompt"))
    assert texts(oi.scan(tmp_path, TODAY, 14)) == ["new", "mid"]


def test_tickets_exclude_project_ids():
    assert oi.tickets("[PS-12](https://tickets.example.com/PS-12) for P-PS-3, ps-1") == ["PS-12"]


def test_repeats_merge_into_the_newest(tmp_path):
    handoff(tmp_path, "20261120-1000-a", "## Candidate tickets\n- [ ] Show when each place was last suggested on the first page\n")
    handoff(tmp_path, "20261123-1000-b", "## Candidate tickets\n- [ ] Show when each place was last suggested on the start page\n")
    (item,) = oi.merge(oi.scan(tmp_path, TODAY, 14))
    assert item.ref.startswith("20261123-1000-b:") and [r.split(":")[0] for r in item.also] == ["20261120-1000-a"]


def test_close_strikes_candidates(tmp_path):
    p = handoff(tmp_path, "20261123-1000-a", "## Candidate tickets\n- [ ] call the bank\n- plain\n- [ ] other\n")
    changed = oi.close(tmp_path, ["20261123-1000-a:2", "20261123-1000-a:3"], "created PS-9", TODAY)
    assert p.read_text() == ("## Candidate tickets\n- [x] ~~call the bank~~ Done 2026-11-24: created PS-9\n"
                             "- ~~plain~~ Done 2026-11-24: created PS-9\n- [ ] other\n")
    assert changed == ["session-handoffs/20261123-1000-a.md"]


def test_close_still_strikes_old_open_items(tmp_path):
    # Older handoffs keep their Next Steps, and close still takes those lines
    p = handoff(tmp_path, "20261123-1000-a", "## Next Steps\n- [ ] call the bank\n- plain\n## Work\n- [ ] box\n")
    oi.close(tmp_path, ["20261123-1000-a:2", "20261123-1000-a:3", "20261123-1000-a:5"], "sorted", TODAY)
    assert p.read_text().count("~~") == 6 and oi.scan(tmp_path, TODAY, 14) == []


@pytest.mark.parametrize("ref", ["20261123-1000-a:1", "20261123-1000-a:99", "../../etc:1", "nope:1", "20261123-1000-a"])
def test_close_refuses_what_is_not_an_open_item_and_writes_nothing(tmp_path, ref):
    p = handoff(tmp_path, "20261123-1000-a", "## Candidate tickets\n- [ ] call the bank\n")
    with pytest.raises(oi.Refused):
        oi.close(tmp_path, ["20261123-1000-a:2", ref], "x", TODAY)
    assert "~~" not in p.read_text()


def test_render_caps_counts_and_says_what_to_do(tmp_path):
    handoff(tmp_path, "20261123-1000-a", "## Candidate tickets\n" + "".join(
        f"- [ ] thing number {i} {'abcdefgh'[i] * 12}\n" for i in range(5)))
    out = oi.render(oi.scan(tmp_path, TODAY, 14), days=14, show=3)
    assert out.count("\n- ") == 3 and "2 more" in out and "open_items.py close" in out
    assert "no answer" in out
    assert oi.render([], days=14, show=3) == "No candidate tickets in handoffs of the last 14 days."


def prompt(vault, path, head, body="body\n"):
    p = vault / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\n{head}\n---\n\n{body}")
    return p


def test_open_prompts_skip_finished_and_read_the_ticket(tmp_path):
    prompt(tmp_path, "tasks/PS-1.prompt.md", "created: 2026-11-20\nstatus: open")
    prompt(tmp_path, "tasks/PS-2.prompt.md", "created: 2026-11-01\nstatus: used")
    prompt(tmp_path, "tasks/PS-3-compare.prompt.md", "created: 2026-11-10")
    prompt(tmp_path, "session-handoffs/prompts/20261001-1000-x.md", "created: 2026-10-01\nstatus: open", "status: used\n")
    prompt(tmp_path, "session-handoffs/prompts/20261122-1000-y.md", "ticket: PS-9\nstatus: open")
    (tmp_path / "tasks" / "PS-4.md").write_text("---\nstatus: todo\n---\n")
    assert [(p.path, p.age, p.ticket) for p in oi.open_prompts(tmp_path, TODAY)] == [
        ("session-handoffs/prompts/20261122-1000-y.md", None, "PS-9"),
        ("session-handoffs/prompts/20261001-1000-x.md", 54, None),
        ("tasks/PS-3-compare.prompt.md", 14, "PS-3"),
        ("tasks/PS-1.prompt.md", 4, "PS-1"),
    ]


def test_stale_means_closed_ticket_or_old(tmp_path, monkeypatch):
    prompt(tmp_path, "tasks/PS-1.prompt.md", "created: 2026-11-24\nstatus: open")
    prompt(tmp_path, "tasks/PS-2.prompt.md", "created: 2026-11-10\nstatus: open")
    prompt(tmp_path, "tasks/PS-3.prompt.md", "created: 2026-11-09\nstatus: open")
    monkeypatch.setattr(oi, "linear_states", lambda ids: {"PS-1": "completed", "PS-2": "started"})
    prompts, checked = oi.gather_prompts(tmp_path, TODAY)
    assert checked and {p.ticket for p in prompts if oi.stale(p, 14)} == {"PS-1", "PS-3"}
    out = oi.render_prompts(prompts, 14, False, checked)
    assert "2 stale of 3" in out and "tasks/PS-1.prompt.md (0d, PS-1 closed)" in out and "PS-2" not in out
    assert "PS-2" in oi.render_prompts(prompts, 14, True, checked)
    monkeypatch.setattr(oi, "linear_states", lambda ids: None)
    prompts, checked = oi.gather_prompts(tmp_path, TODAY)
    assert not checked and {p.ticket for p in prompts if oi.stale(p, 14)} == {"PS-3"}


def test_close_prompt_sets_used_and_keeps_the_rest(tmp_path):
    p = prompt(tmp_path, "tasks/PS-1.prompt.md", 'title: "x"\ncreated: 2026-11-20\nstatus: open', "---\nstatus: open\n")
    q = prompt(tmp_path, "tasks/PS-2.prompt.md", "created: 2026-11-20")
    assert oi.close_prompts(tmp_path, ["tasks/PS-1.prompt.md", "tasks/PS-2.prompt.md"], 'ticket "done"', TODAY) == [
        "tasks/PS-1.prompt.md", "tasks/PS-2.prompt.md"]
    assert p.read_text() == ('---\ntitle: "x"\ncreated: 2026-11-20\nstatus: used\n'
                             'closed_why: "2026-11-24: ticket \\"done\\""\n---\n\n---\nstatus: open\n')
    assert "\nstatus: used\n" in q.read_text()
    assert oi.open_prompts(tmp_path, TODAY) == []


def test_close_prompt_refuses_all_when_one_is_not_open(tmp_path):
    p = prompt(tmp_path, "tasks/PS-1.prompt.md", "status: open")
    prompt(tmp_path, "tasks/PS-2.prompt.md", "status: used")
    for bad in ("tasks/PS-2.prompt.md", "tasks/PS-3.prompt.md", "../x.md"):
        with pytest.raises(oi.Refused):
            oi.close_prompts(tmp_path, ["tasks/PS-1.prompt.md", bad], "x", TODAY)
    assert "status: open" in p.read_text()


def test_close_prompt_takes_repo_relative_and_absolute_paths(tmp_path):
    # `close-prompt vault/session-handoffs/prompts/…` used to be refused as "not an open starter prompt"
    a = prompt(tmp_path, "tasks/PS-1.prompt.md", "status: open")
    b = prompt(tmp_path, "tasks/PS-2.prompt.md", "status: open")
    assert oi.close_prompts(tmp_path, ["vault/tasks/PS-1.prompt.md", str(b)], "x", TODAY) == [
        "tasks/PS-1.prompt.md", "tasks/PS-2.prompt.md"]
    assert "status: used" in a.read_text() and "status: used" in b.read_text()


def test_handoff_template_writes_the_section_this_script_reads():
    # The skill (manual and [bob-runner]) writes candidates under this heading; nothing else is listed
    templates = (SKILL / "references" / "templates.md").read_text()
    assert "## Candidate tickets" in templates and "## Next Steps" not in templates
    assert "Candidate tickets" in (SKILL / "SKILL.md").read_text()
    assert oi.CANDIDATE_HEADING.match("Candidate tickets")


def test_prompt_status_words_match_the_hooks():
    hooks = Path(oi.__file__).parents[1] / "hooks"
    words = "used|done|closed|complete|superseded"
    assert words in oi.FINISHED.pattern
    for name in ("session-preflight.py", "task-file-pointer.py"):
        assert words in (hooks / name).read_text()
