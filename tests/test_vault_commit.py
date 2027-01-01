"""bin/vault-commit against a temp root."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import git_out

REPO = Path(__file__).resolve().parents[1]


def make_root(r, remote):
    (r / "scripts").mkdir(parents=True)
    (r / "bin").mkdir()
    for name in ("vault_sync.py", "sensitive_patterns.py"):
        shutil.copy(REPO / "scripts" / name, r / "scripts" / name)
    shutil.copy(REPO / "bin" / "vault-commit", r / "bin" / "vault-commit")
    subprocess.run(["git", "clone", "-q", str(remote), str(r / "vault")], check=True, capture_output=True)
    git_out(r / "vault", "config", "user.name", "T")
    git_out(r / "vault", "config", "user.email", "t@example.com")
    git_out(r / "vault", "config", "pull.rebase", "true")
    return r


@pytest.fixture
def root(tmp_path, vault_remote):
    return make_root(tmp_path / "root", vault_remote)


def run(root, *args, cwd="/"):
    r = subprocess.run([str(root / "bin" / "vault-commit"), *args], capture_output=True, text=True, timeout=60, cwd=cwd)
    return r.returncode, (json.loads(r.stdout) if r.stdout.strip() else None), r.stderr


def test_commits_only_the_named_paths_and_pushes(root):
    (root / "vault" / "notes" / "a.md").write_text("a\n")
    (root / "vault" / "notes" / "other.md").write_text("o\n")
    code, res, _ = run(root, "-m", "a", "notes/a.md")
    assert code == 0 and res["status"] == "pushed"
    assert git_out(root / "vault", "status", "--porcelain") == "?? notes/other.md"


def test_works_from_any_folder(root, tmp_path):
    (root / "vault" / "notes" / "a.md").write_text("a\n")
    code, res, _ = run(root, "-m", "a", "notes/a.md", cwd=tmp_path)
    assert code == 0 and res["status"] == "pushed"


def test_no_paths_is_a_usage_error(root):
    code, res, err = run(root, "-m", "a")
    assert code == 2 and res is None and "paths" in err


def test_path_outside_the_vault_is_refused(root, tmp_path):
    (tmp_path / "x.md").write_text("x\n")
    code, res, _ = run(root, "-m", "a", "../x.md")
    assert code == 2 and res["status"] == "refused"


def test_message_starting_with_dash(root):
    (root / "vault" / "notes" / "a.md").write_text("a\n")
    code, res, _ = run(root, "--message=-fixed-bug", "notes/a.md")
    assert code == 0 and res["status"] == "pushed"
    assert git_out(root / "vault", "log", "-1", "--format=%s") == "-fixed-bug"


def test_conflict_exits_nonzero(root, tmp_path, vault_remote):
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(vault_remote), str(other)], check=True, capture_output=True)
    git_out(other, "config", "user.name", "O")
    git_out(other, "config", "user.email", "o@example.com")
    f = other / "projects" / "trip-app.md"
    f.write_text(f.read_text().replace("places: 25", "places: 26"))
    git_out(other, "commit", "-qam", "other")
    git_out(other, "push", "-q", "origin", "main")
    g = root / "vault" / "projects" / "trip-app.md"
    g.write_text(g.read_text().replace("places: 25", "places: 27"))
    code, res, _ = run(root, "-m", "mine", "projects/trip-app.md")
    assert code == 1 and res["status"] == "conflict"


def test_no_option_points_it_at_another_repo():
    text = (REPO / "bin" / "vault-commit").read_text()
    assert "--vault" not in text.split('"""')[2]
