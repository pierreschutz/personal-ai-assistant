import importlib.util
import subprocess
import sys
from datetime import date
from pathlib import Path

SCRIPT = Path(__file__).with_name("vault_freshness.py")
spec = importlib.util.spec_from_file_location("vault_freshness", SCRIPT)
vf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vf)

TODAY = date(2026, 9, 26)
INDEX = """---
title: Current State Index
as_of: 2026-05-23
refresh: monthly
---

# Current State

Hand-written intro.

<!-- BEGIN GENERATED: freshness -->
old table
<!-- END GENERATED: freshness -->

Hand-written footer.
"""


def write(vault: Path, rel: str, as_of=None, refresh=None, body="body\n"):
    fm = ["---", "title: x"]
    if as_of is not None:
        fm.append(f"as_of: {as_of}")
    if refresh is not None:
        fm.append(f"refresh: {refresh}")
    fm.append("---")
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(fm) + "\n" + body)
    return path


def make_vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    write(vault, "travel/travel-state.md", "2026-09-02", "monthly")
    write(vault, "work/work-state.md", "2026-07-26", "monthly")
    write(vault, "travel/packing-list.md", "2026-09-20", "quarterly")
    write(vault, "travel/ski-sizes.md", "2026-09-12", "on-change")
    write(vault, "travel/ski-pass.md", "2026-04-20", "2026-09-15")
    write(vault, "projects/x/design.md", "2026-08-31")  # as_of alone: not live
    write(vault, "archive/old-state.md", "2025-01-01", "monthly")
    write(vault, "projects/_template/overview.md", "YYYY-MM-DD HH:MM TZ", "monthly")
    (vault / "planning").mkdir(parents=True)
    (vault / "planning" / "current-state.md").write_text(INDEX)
    return vault


def by_path(entries):
    return {e.path: e for e in entries}


def test_stale_after_windows():
    d = date(2026, 1, 1)
    assert vf.stale_after("weekly", d) == date(2026, 1, 15)
    assert vf.stale_after("monthly", d) == date(2026, 2, 12)
    assert vf.stale_after("quarterly", d) == date(2026, 5, 1)
    assert vf.stale_after(" Monthly ", d) == date(2026, 2, 12)
    assert vf.stale_after("2026-09-15", d) == date(2026, 9, 15)
    assert vf.stale_after("on-change", d) is None
    assert vf.stale_after("event", d) is None
    assert vf.stale_after("event", d, "2026-03-01") == date(2026, 3, 1)
    assert vf.stale_after(" Event ", d, "2026-03-01") == date(2026, 3, 1)


def test_scan_reads_review_by(tmp_path):
    vault = tmp_path / "vault"
    write(vault, "travel/plan.md", as_of="2026-01-01", refresh="event", body="body\n")
    p = vault / "travel" / "plan.md"
    p.write_text(p.read_text().replace("refresh: event\n", "refresh: event\nreview_by: 2026-03-01\n"))
    write(vault, "life/home.md", as_of="2026-01-01", refresh="event")
    entries = by_path(vf.scan(vault, date(2026, 3, 2)))
    assert entries["travel/plan.md"].due == date(2026, 3, 1) and entries["travel/plan.md"].stale
    assert entries["life/home.md"].due is None and not entries["life/home.md"].stale


def test_quarterly_clamps_month_end():
    assert vf.stale_after("quarterly", date(2026, 10, 31)) == date(2027, 2, 28)


def test_scan_finds_live_files_only(tmp_path):
    entries = by_path(vf.scan(make_vault(tmp_path), TODAY))
    assert set(entries) == {
        "travel/travel-state.md",
        "work/work-state.md",
        "travel/packing-list.md",
        "travel/ski-sizes.md",
        "travel/ski-pass.md",
    }


def test_scan_status(tmp_path):
    entries = by_path(vf.scan(make_vault(tmp_path), TODAY))
    assert entries["travel/travel-state.md"].stale is False
    assert entries["work/work-state.md"].stale is True  # due 2026-09-06
    assert entries["travel/ski-pass.md"].stale is True
    assert entries["travel/ski-sizes.md"].stale is False
    assert entries["travel/ski-sizes.md"].due is None
    assert entries["work/work-state.md"].domain == "work"


def test_scan_reads_quoted_and_timestamped_as_of(tmp_path):
    vault = tmp_path / "vault"
    write(vault, "a/q.md", '"2026-09-20"', "'monthly'")
    write(vault, "a/t.md", "2026-09-20 10:00 MT", "monthly")
    entries = by_path(vf.scan(vault, TODAY))
    assert entries["a/q.md"].as_of == date(2026, 9, 20)
    assert entries["a/t.md"].as_of == date(2026, 9, 20)


def test_scan_ignores_keys_outside_frontmatter(tmp_path):
    vault = tmp_path / "vault"
    write(vault, "a/body.md", body="as_of: 2020-01-01\nrefresh: monthly\n")
    assert vf.scan(vault, TODAY) == []


def test_render_lists_stale_first(tmp_path):
    table = vf.render(vf.scan(make_vault(tmp_path), TODAY))
    lines = [l for l in table.splitlines() if l.startswith("| [[")]
    assert len(lines) == 5
    assert "STALE" in lines[0] and "STALE" in lines[1]
    assert "[[work/work-state]]" in table
    assert "event-driven" in table


def test_render_does_not_depend_on_today_beyond_status(tmp_path):
    vault = make_vault(tmp_path)
    a = vf.render(vf.scan(vault, date(2026, 9, 26)))
    b = vf.render(vf.scan(vault, date(2026, 9, 27)))
    assert a == b


def test_replace_block_keeps_surrounding_text():
    out = vf.replace_block(INDEX, "NEW")
    assert "Hand-written intro." in out and "Hand-written footer." in out
    assert "old table" not in out
    assert "<!-- BEGIN GENERATED: freshness -->\nNEW\n<!-- END GENERATED: freshness -->" in out


def test_replace_block_requires_markers():
    try:
        vf.replace_block("no markers here", "NEW")
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_index_is_excluded_from_its_own_table(tmp_path):
    entries = by_path(vf.scan(make_vault(tmp_path), TODAY))
    assert "planning/current-state.md" not in entries


def run(vault, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--vault", str(vault), "--date", "2026-09-26", *args],
        capture_output=True,
        text=True,
    )


def test_cli_write_then_check(tmp_path):
    vault = make_vault(tmp_path)
    index = vault / "planning" / "current-state.md"

    first = run(vault, "--check")
    assert first.returncode == 1
    assert "out of date" in first.stdout

    assert run(vault).returncode == 0
    text = index.read_text()
    assert "old table" not in text
    assert "as_of: 2026-09-26" in text  # the index is live; writing verifies it

    second = run(vault, "--check")
    assert second.returncode == 1  # still stale files, block now current
    assert "out of date" not in second.stdout
    assert "work/work-state.md" in second.stdout


def test_cli_check_passes_when_nothing_stale(tmp_path):
    vault = tmp_path / "vault"
    write(vault, "travel/travel-state.md", "2026-09-20", "monthly")
    (vault / "planning").mkdir(parents=True)
    (vault / "planning" / "current-state.md").write_text(INDEX)
    assert run(vault).returncode == 0
    result = run(vault, "--check")
    assert result.returncode == 0, result.stdout


def test_cli_write_is_idempotent(tmp_path):
    vault = make_vault(tmp_path)
    index = vault / "planning" / "current-state.md"
    run(vault)
    once = index.read_text()
    run(vault)
    assert index.read_text() == once


def test_refresh_rewrites_only_when_out_of_date(tmp_path):
    vault = make_vault(tmp_path)
    index = vault / "planning" / "current-state.md"
    assert vf.refresh(vault, TODAY) is True
    text = index.read_text()
    assert "old table" not in text and "as_of: 2026-09-26" in text
    assert vf.current_block(text) == vf.render(vf.scan(vault, TODAY))
    assert vf.refresh(vault, TODAY) is False
    assert index.read_text() == text


def test_refresh_without_markers_or_index_writes_nothing(tmp_path):
    vault = make_vault(tmp_path)
    index = vault / "planning" / "current-state.md"
    index.write_text("---\nas_of: 2026-05-23\n---\nno markers\n")
    assert vf.refresh(vault, TODAY) is False
    assert index.read_text() == "---\nas_of: 2026-05-23\n---\nno markers\n"
    index.unlink()
    assert vf.refresh(vault, TODAY) is False


def test_cli_refuses_a_conflicted_index(tmp_path):
    vault = make_vault(tmp_path)
    index = vault / "planning" / "current-state.md"
    index.parent.mkdir(parents=True, exist_ok=True)
    conflicted = INDEX.replace(
        "as_of: 2026-05-23\n",
        "<<<<<<< Updated upstream\nas_of: 2026-09-01\n=======\nas_of: 2026-09-02\n>>>>>>> Stashed changes\n")
    index.write_text(conflicted)
    r = subprocess.run([sys.executable, str(SCRIPT), "--vault", str(vault), "--date", "2026-09-26"],
                       capture_output=True, text=True)
    assert r.returncode == 2 and "conflict markers" in r.stderr
    assert index.read_text() == conflicted
