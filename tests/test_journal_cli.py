import subprocess
import sys
from datetime import date, timedelta

import pytest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "journal.py"
SID = "aaaaaaaa-full-session-id"


def run(vault, *args, check=True):
    r = subprocess.run([sys.executable, str(SCRIPT), "--vault", str(vault), *args], capture_output=True, text=True)
    if check:
        assert r.returncode == 0, r.stderr
        return r.stdout
    return r


@pytest.fixture
def vault(tmp_path):
    (tmp_path / "notes/journal").mkdir(parents=True)
    return tmp_path


def test_write_then_show(vault):
    tmp_path = vault
    f = tmp_path / "entry.txt"
    f.write_text(f"### 09:00 — Did it\n**Session:** `{SID}`\nSome body.\n")
    out = run(tmp_path, "write", "--day", "2026-12-08", "--time", "09:00", "--session", SID, "--file", str(f))
    assert "notes/journal/2026-12-08/0900-aaaaaaaa.md" in out
    shown = run(tmp_path, "show", "--day", "2026-12-08")
    assert "Did it" in shown and "Some body." in shown
    assert "Some body." in run(tmp_path, "show", "--day", "2026-12-08", "--last", "1")


def test_show_days_lists_most_recent_days(vault):
    tmp_path = vault
    for n, day in enumerate(("2026-12-06", "2026-12-07", "2026-12-08")):
        sid = f"{n}" * 8 + SID[8:]  # one session per day: a session's next-day write rewrites its start day
        f = tmp_path / "e.txt"
        f.write_text(f"### 09:00 — Entry {day}\n**Session:** `{sid}`\n")
        run(tmp_path, "write", "--day", day, "--time", "09:00", "--session", sid, "--file", str(f))
    shown = run(tmp_path, "show", "--days", "2")
    assert "Entry 2026-12-08" in shown and "Entry 2026-12-07" in shown and "2026-12-06" not in shown


def test_write_and_note_refuse_a_missing_vault(tmp_path):
    f = tmp_path / "e.txt"
    f.write_text("x\n")
    missing = tmp_path / "worktree" / "vault"
    for args in (("write", "--day", "2026-12-08", "--time", "09:00", "--session", SID, "--file", str(f)),
                 ("note", "--day", "2026-12-08", "--time", "09:00", "--slug", "x", "--file", str(f))):
        r = run(missing, *args, check=False)
        assert r.returncode == 2 and f"no vault at {missing}: pass --vault <repo>/vault" in r.stderr
    assert not missing.exists()


def test_note_and_sensitive(vault):
    f = vault / "n.txt"
    f.write_text("## Library — book on hold\nReady Friday.\n")
    out = run(vault, "note", "--day", "2026-12-08", "--time", "14:05", "--slug", "library", "--file", str(f))
    assert out.strip() == "notes/journal/2026-12-08/1405-note-library.md"
    out2 = run(vault, "note", "--day", "2026-12-08", "--time", "14:05", "--slug", "library", "--file", str(f),
               "--sensitive")
    assert out2.strip().endswith("1405-note-library-2.md")
    assert "sensitive: true" in (vault / out2.strip()).read_text()
    e = vault / "e.txt"
    e.write_text(f"### 09:00 — X\n**Session:** `{SID}`\nbody\n")
    rel = run(vault, "write", "--day", "2026-12-08", "--time", "09:00", "--session", SID, "--file", str(e),
              "--sensitive").strip()
    assert "sensitive: true" in (vault / rel).read_text()
    assert "Ready Friday." in run(vault, "show", "--day", "2026-12-08")
    assert run(vault, "note", "--day", "2026-12-08", "--time", "14:05", "--slug", "Bad Slug", "--file", str(f),
               check=False).returncode == 2


def test_show_since_is_calendar_days_through_today(vault):
    today = date.today()
    e = vault / "e.txt"
    for back in (20, 9, 3, 0):
        d = (today - timedelta(days=back)).isoformat()
        e.write_text(f"### 09:00 — Entry {back}\n**Session:** `{SID}`\n")
        run(vault, "write", "--day", d, "--time", "09:00", "--session", SID, "--file", str(e))
    (vault / "notes/journal" / f"{(today + timedelta(days=2)).isoformat()}.md").write_text("### 09:00 — Future\n")
    shown = run(vault, "show", "--since", (today - timedelta(days=9)).isoformat())
    assert "Entry 9" in shown and "Entry 3" in shown and "Entry 0" in shown
    assert "Entry 20" not in shown and "Future" not in shown
    assert shown.index("Entry 9") < shown.index("Entry 0")
    assert run(vault, "show", "--since", "2026-13-01", check=False).returncode == 2
