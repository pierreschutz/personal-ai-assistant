"""The commands of docs/handoffs.md that copy files and make a vault never touch what was there before."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BLOCKS = re.findall(r"```bash\n(.*?)```", (ROOT / "docs" / "handoffs.md").read_text(), re.S)
SHELLS = [s for s in ("bash", "zsh") if shutil.which(s)]


def block(text):
    (found,) = [b for b in BLOCKS if text in b]
    return found


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture(params=SHELLS)
def borrow(request, tmp_path):
    project = tmp_path / "my project"
    project.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "BOB_", "GIT_"))}
    env |= {"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "T",
            "GIT_COMMITTER_EMAIL": "t@example.com", "HOME": str(tmp_path)}

    def run(text, cwd):
        r = subprocess.run([request.param, "-c", text], cwd=cwd, env=env, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return r.stdout
    run.project, run.env = project, env
    run.copy = lambda: run(block("TARGET=../my-project").replace("TARGET=../my-project", f"TARGET='{project}'"), ROOT)
    run.vault = lambda: run(block("mkdir -p vault/notes/journal"), project)
    return run


def test_into_an_empty_project(borrow):
    assert "Copied" in borrow.copy()
    p = borrow.project
    assert (p / "scripts/runner_jobs/handoff.py").is_file() and (p / ".claude/skills/handoff/SKILL.md").is_file()
    assert os.access(p / "bin/vault-commit", os.X_OK)
    borrow.vault()
    log = subprocess.run(["git", "-C", str(p.parent / "my-vault-remote.git"), "log", "--format=%s"], capture_output=True, text=True)
    assert log.stdout == "first notes\n"


@pytest.mark.parametrize("mine", ["scripts/journal.py", "vault/diary.md", ".claude/skills/handoff/SKILL.md"])
def test_stops_before_copying_over_anything(borrow, mine):
    f = borrow.project / mine
    f.parent.mkdir(parents=True)
    f.write_text("mine")
    out = borrow.copy()
    assert "Nothing was copied" in out and ("vault" if mine.startswith("vault") else mine.removesuffix("/SKILL.md")) in out
    assert snapshot(borrow.project) == {mine: b"mine"}


def test_a_copy_that_fails_says_so(borrow):
    (borrow.project / "docs").write_text("a file where the folder should be")
    out = borrow.copy()
    assert "Copied to" not in out and "docs/handoffs.md" in out and "scripts/journal.py" not in out


def test_without_a_git_name_nothing_is_created(borrow):
    for k in [k for k in borrow.env if k.startswith("GIT_")]:
        del borrow.env[k]
    (borrow.project.parent / ".gitconfig").write_text("[user]\n\tuseConfigOnly = true\n")
    borrow.env["GIT_CONFIG_NOSYSTEM"] = "1"
    assert "user.email" in borrow.vault()
    assert snapshot(borrow.project) == {} and not (borrow.project.parent / "my-vault-remote.git").exists()
    (borrow.project.parent / ".gitconfig").write_text("[user]\n\tname = T\n\temail = t@example.com\n")
    borrow.vault()  # the same block again, once git knows
    assert (borrow.project / "vault" / "README.md").is_file()


@pytest.mark.parametrize("own_repo", [True, False])
def test_an_existing_vault_is_neither_committed_nor_pushed(borrow, own_repo):
    vault = borrow.project / "vault"
    vault.mkdir()
    (vault / "diary.md").write_text("mine")
    if own_repo:
        subprocess.run(["git", "init", "-q", str(vault)], check=True)
    before = snapshot(borrow.project)
    assert "Nothing was changed" in borrow.vault()
    assert snapshot(borrow.project) == before and not (borrow.project.parent / "my-vault-remote.git").exists()


def test_the_copy_lists_every_place_with_the_ticket_prefix(borrow):
    """Someone with another prefix changes the places the guide names, so none may be missing."""
    borrow.copy()
    guide = (ROOT / "docs" / "handoffs.md").read_text().split("### Another ticket prefix")[1].split("\n## ")[0]
    code = re.compile(r"""['"{(]PS-(?!\d)|PS-\(|PS-\{|PS-\\|eq:"PS"|\[3:\]""")
    for f in borrow.project.rglob("*"):
        if f.suffix == ".py" and any(code.search(line.split("  #")[0]) for line in f.read_text().splitlines()):
            assert f.name in guide


def test_skill_names_no_part_the_copy_lacks_without_an_if(borrow):
    borrow.copy()
    for page in (borrow.project / ".claude/skills/handoff").rglob("*.md"):
        for n, line in enumerate(page.read_text().splitlines()):
            for part in ("linear-ops", "task-file-cap", "task-file-pointer", "session_start_bundle"):
                assert f"`{part}" not in line or re.search(rf"\b[Ii]f (?:the )?`{part}`.* is (?:installed|on)", line), \
                    f"{page.name}:{n + 1}"


def test_gitignore_keeps_an_unfinished_last_line(borrow):
    ignore = borrow.project / ".gitignore"
    ignore.write_text("*.log")  # no newline at the end
    borrow(block("/.local/"), borrow.project)
    assert [line for line in ignore.read_text().splitlines() if line] == ["*.log", "/vault/", "/.local/", "__pycache__/"]
