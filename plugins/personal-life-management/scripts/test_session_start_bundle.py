import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).with_name("session_start_bundle.py")
DAY = "2026-12-08"


def make_vault(tmp_path):
    vault = tmp_path / "vault"
    (vault / "life").mkdir(parents=True)
    (vault / "life" / "alex-brief.md").write_text("brief\n")
    (vault / "planning").mkdir()
    (vault / "planning" / "current-state.md").write_text("state\n")
    (vault / "session-handoffs").mkdir()
    (vault / "tasks").mkdir()
    return vault


def section4(vault):
    out = subprocess.run([sys.executable, str(SCRIPT), "--vault", str(vault), "--date", DAY],
                         capture_output=True, text=True, check=True).stdout
    return out[out.index("4. today's journal"):]


def body(text):
    """The part of section 4 after its banner."""
    return text.split("=" * 78 + "\n", 1)[1]


def test_bundle_journal_capped_on_a_12_session_day(tmp_path):
    vault = make_vault(tmp_path)
    folder = vault / "notes" / "journal" / DAY
    folder.mkdir(parents=True)
    for i in range(12):
        entry = f"### {9 + i:02d}:00 — Entry {i}\n**Session:** `{i:08d}-0000`\n" + "x" * 540
        (folder / f"{9 + i:02d}00-{i:08d}.md").write_text(f"---\ntitle: t\n---\n\n{entry}\n")
    text = body(section4(vault))
    assert len(text) <= 6000
    assert "Entry 11" in text and "Entry 0" not in text
    assert "6 earlier entries: python3 scripts/journal.py show --day 2026-12-08" in text


def test_bundle_reads_a_legacy_day_file(tmp_path):
    vault = make_vault(tmp_path)
    journal = vault / "notes" / "journal"
    journal.mkdir(parents=True)
    (journal / f"{DAY}.md").write_text(
        "# Journal\n\n## Session Log\n\n### 09:00 — Legacy one\n**Session:** `aaaaaaaa-1`\nold text\n")
    text = section4(vault)
    assert "Legacy one" in text and "old text" in text


def test_bundle_without_entries_says_so(tmp_path):
    assert "not written yet" in section4(make_vault(tmp_path))
