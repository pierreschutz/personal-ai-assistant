"""Shared fixtures: a bare 'origin' seeded like the vault, and clones of it."""
import subprocess
from pathlib import Path

import pytest

GITATTRIBUTES = "notes/journal/*.md merge=union\n"
JOURNAL_DAY = "2026-09-26"


def git_out(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def _identity(repo):
    git_out(repo, "config", "user.name", "Test Writer")
    git_out(repo, "config", "user.email", "writer@example.com")


@pytest.fixture
def vault_remote(tmp_path):
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(bare), str(seed)], check=True, capture_output=True)
    _identity(seed)
    (seed / ".gitattributes").write_text(GITATTRIBUTES)
    (seed / "notes" / "journal").mkdir(parents=True)
    (seed / "notes" / "journal" / f"{JOURNAL_DAY}.md").write_text(f"# {JOURNAL_DAY}\n\n## Session Log\n")
    (seed / "projects").mkdir()
    (seed / "projects" / "trip-app.md").write_text("---\nas_of: 2026-09-01\n---\n\n# Trip app\n\nplaces: 25\n")
    git_out(seed, "add", "-A")
    git_out(seed, "commit", "-q", "-m", "seed")
    git_out(seed, "push", "-q", "origin", "main")
    return bare


@pytest.fixture
def clone(tmp_path, vault_remote):
    counter = iter(range(1000))

    def make(name=None):
        d = tmp_path / (name or f"clone{next(counter)}")
        subprocess.run(["git", "clone", "-q", str(vault_remote), str(d)], check=True, capture_output=True)
        _identity(d)
        git_out(d, "config", "pull.rebase", "true")
        git_out(d, "config", "rebase.autoStash", "true")
        return d

    return make
