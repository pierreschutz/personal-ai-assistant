import importlib.util
import subprocess
import sys
import threading
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import vault_sync as vs  # noqa: E402
from conftest import JOURNAL_DAY, git_out  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "vault_freshness",
    Path(__file__).resolve().parents[1] / "plugins/personal-life-management/scripts/vault_freshness.py")
vf = importlib.util.module_from_spec(_spec)
sys.modules["vault_freshness"] = vf  # its dataclass looks the module up here
_spec.loader.exec_module(vf)


def no_sleep(_):
    pass


def write(repo, rel, text):
    f = repo / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    return f


def origin_files(repo):
    git_out(repo, "fetch", "-q")
    # -z: NUL-terminated, unquoted output. Plain --name-only respects core.quotepath (default
    # true) and octal-escapes non-ASCII bytes, which mangles names with accents on this git.
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-tree", "-rz", "--name-only", "origin/main"],
        check=True, capture_output=True, text=True,
    ).stdout
    return set(p for p in out.split("\0") if p)


# --- core -------------------------------------------------------

def test_commits_only_named_paths(clone):
    a = clone()
    write(a, "notes/a.md", "a\n")
    write(a, "notes/b.md", "b\n")
    git_out(a, "add", "notes/b.md")  # another writer's staged file
    res = vs.commit(a, "add a", ["notes/a.md"], sleep=no_sleep)
    assert res["status"] == "pushed"
    assert git_out(a, "show", "--name-only", "--format=", "HEAD") == "notes/a.md"
    assert "notes/b.md" in git_out(a, "status", "--porcelain")  # still there, still uncommitted
    assert "notes/a.md" in origin_files(a) and "notes/b.md" not in origin_files(a)


@pytest.mark.parametrize("paths", [[], ["../outside.md"], ["."], ["vault/"]])
def test_refuses_bad_paths(clone, paths):
    a = clone()
    with pytest.raises(vs.Refused):
        vs.commit(a, "m", paths, sleep=no_sleep)


def test_refuses_empty_message(clone):
    a = clone()
    write(a, "notes/a.md", "a\n")
    with pytest.raises(vs.Refused):
        vs.commit(a, "  ", ["notes/a.md"], sleep=no_sleep)


def test_refuses_missing_file(clone):
    a = clone()
    with pytest.raises(vs.Refused):
        vs.commit(a, "m", ["notes/ghost.md"], sleep=no_sleep)


def test_accepts_vault_prefix_and_absolute(clone):
    a = clone()
    write(a, "notes/p.md", "p\n")
    f = write(a, "notes/q.md", "q\n")
    assert vs.commit(a, "prefixed", ["vault/notes/p.md"], sleep=no_sleep)["status"] == "pushed"
    assert vs.commit(a, "absolute", [str(f)], sleep=no_sleep)["status"] == "pushed"
    assert {"notes/p.md", "notes/q.md"} <= origin_files(a)


def test_path_with_spaces_and_accents(clone):
    a = clone()
    write(a, "places/Cañon City.md", "x\n")
    assert vs.commit(a, "add a place", ["places/Cañon City.md"], sleep=no_sleep)["status"] == "pushed"
    assert "places/Cañon City.md" in origin_files(a)


def test_commits_deletion(clone):
    a = clone()
    (a / "projects" / "trip-app.md").unlink()
    assert vs.commit(a, "delete", ["projects/trip-app.md"], sleep=no_sleep)["status"] == "pushed"
    assert "projects/trip-app.md" not in origin_files(a)


def test_commits_staged_move_with_both_paths(clone):
    a = clone()
    git_out(a, "mv", "projects/trip-app.md", "projects/moved-state.md")  # old path: staged-deleted, absent
    res = vs.commit(a, "move", ["projects/trip-app.md", "projects/moved-state.md"], sleep=no_sleep)
    assert res["status"] == "pushed"
    files = origin_files(a)
    assert "projects/moved-state.md" in files and "projects/trip-app.md" not in files
    assert git_out(a, "status", "--porcelain") == ""


def test_nothing_when_unchanged(clone):
    a = clone()
    assert vs.commit(a, "m", ["projects/trip-app.md"], sleep=no_sleep) == {"status": "nothing"}


def test_plain_folder_in_another_repo_is_refused(clone):
    # git would commit to the repo around it, and pull and push that one
    repo = clone()
    plain = repo / "vault"
    (plain / "notes").mkdir(parents=True)
    (plain / "notes" / "a.md").write_text("x\n")
    before = git_out(repo, "rev-parse", "HEAD")
    with pytest.raises(vs.Refused, match="not a git repo of its own"):
        vs.commit(plain, "docs: a", ["notes/a.md"])
    with pytest.raises(vs.Refused, match="not a git repo of its own"):
        vs.pull(plain)
    assert git_out(repo, "rev-parse", "HEAD") == before


def test_vault_named_in_other_case_is_accepted(clone):
    repo = clone("notes-repo")
    other = repo.with_name("NOTES-REPO")
    if not other.exists():
        pytest.skip("this disk tells upper and lower case apart")
    assert vs.pull(other)["status"] == "pulled"


def test_refuses_during_rebase(clone):
    a = clone()
    write(a, "notes/a.md", "a\n")
    (Path(git_out(a, "rev-parse", "--absolute-git-dir")) / "rebase-merge").mkdir()
    with pytest.raises(vs.Refused, match="in progress"):
        vs.commit(a, "m", ["notes/a.md"], sleep=no_sleep)


def test_two_writers_both_land_linear(clone):
    a, b = clone(), clone()
    write(a, "notes/x.md", "x\n")
    write(b, "notes/y.md", "y\n")
    assert vs.commit(a, "x", ["notes/x.md"], sleep=no_sleep)["status"] == "pushed"
    assert vs.commit(b, "y", ["notes/y.md"], sleep=no_sleep)["status"] == "pushed"
    assert {"notes/x.md", "notes/y.md"} <= origin_files(b)
    assert git_out(b, "log", "--merges", "--oneline", "origin/main") == ""


def test_push_race_is_retried(clone, monkeypatch):
    b, c = clone(), clone()
    write(b, "notes/b.md", "b\n")
    real, raced, sleeps = vs.git, [], []

    def racing(vault, *args, check=True):
        if args[:1] == ("push",) and not raced and Path(vault) == b:
            raced.append(1)
            write(c, "notes/c.md", "c\n")
            git_out(c, "add", "-A")
            git_out(c, "commit", "-q", "-m", "c")
            git_out(c, "push", "-q", "origin", "main")
        return real(vault, *args, check=check)

    monkeypatch.setattr(vs, "git", racing)
    res = vs.commit(b, "b", ["notes/b.md"], sleep=sleeps.append)
    assert res["status"] == "pushed" and len(sleeps) == 1
    assert {"notes/b.md", "notes/c.md"} <= origin_files(b)


def test_index_lock_is_retried(clone, monkeypatch):
    a = clone()
    write(a, "notes/a.md", "a\n")
    real, sleeps = vs.git, []

    def locked_once(vault, *args, check=True):
        if args[:1] == ("pull",) and not sleeps:
            import subprocess
            return subprocess.CompletedProcess(args, 128, "", "fatal: Unable to create '.git/index.lock': File exists.")
        return real(vault, *args, check=check)

    monkeypatch.setattr(vs, "git", locked_once)
    assert vs.commit(a, "a", ["notes/a.md"], sleep=sleeps.append)["status"] == "pushed"
    assert len(sleeps) == 1


def lock_error(args):
    return subprocess.CompletedProcess(args, 128, "", "fatal: Unable to create '.git/index.lock': File exists.")


@pytest.mark.parametrize("step", ["add", "commit"])
def test_index_lock_on_add_or_commit_is_retried(clone, monkeypatch, step):
    a = clone()
    write(a, "notes/a.md", "a\n")
    real, sleeps = vs.git, []

    def locked_once(vault, *args, check=True):
        if args[:1] == (step,) and not sleeps:
            return lock_error(args)
        return real(vault, *args, check=check)

    monkeypatch.setattr(vs, "git", locked_once)
    assert vs.commit(a, "a", ["notes/a.md"], sleep=sleeps.append)["status"] == "pushed"
    assert len(sleeps) == 1
    assert "notes/a.md" in origin_files(a)


def test_pull_retries_lock_before_offline(clone, monkeypatch):
    a = clone()
    real, sleeps = vs.git, []

    def locked_twice(vault, *args, check=True):
        if args[:1] == ("pull",) and len(sleeps) < 2:
            return lock_error(args)
        return real(vault, *args, check=check)

    monkeypatch.setattr(vs, "git", locked_twice)
    assert vs.pull(a, sleep=sleeps.append)["status"] == "pulled"
    assert len(sleeps) == 2


def test_pull_reports_offline_when_lock_persists(clone, monkeypatch):
    a = clone()
    real, sleeps = vs.git, []
    monkeypatch.setattr(vs, "git", lambda v, *args, check=True: lock_error(args) if args[:1] == ("pull",) else real(v, *args, check=check))
    res = vs.pull(a, sleep=sleeps.append)
    assert res["status"] == "offline" and "lock" in res["detail"]
    assert len(sleeps) == 2


def set_places(repo, value):
    f = repo / "projects" / "trip-app.md"
    f.write_text(f.read_text().replace("places: 25", f"places: {value}"))


def test_conflict_aborts_cleanly_and_keeps_commit(clone):
    a, b = clone(), clone()
    set_places(a, 26)
    set_places(b, 27)
    assert vs.commit(a, "a", ["projects/trip-app.md"], sleep=no_sleep)["status"] == "pushed"
    res = vs.commit(b, "b", ["projects/trip-app.md"], sleep=no_sleep)
    assert res["status"] == "conflict"
    assert res["files"] == ["projects/trip-app.md"]
    assert not vs.in_progress(b)
    assert git_out(b, "status", "--porcelain") == ""
    assert git_out(b, "log", "-1", "--format=%s") == "b"


def test_conflict_files_reports_non_ascii_path(clone):
    a = clone()
    rel = "places/Cañon City.md"
    write(a, rel, "line one\n")
    assert vs.commit(a, "seed a place", [rel], sleep=no_sleep)["status"] == "pushed"
    b = clone()  # clones after the seed, so it already has the file
    (a / rel).write_text("line one from a\n")
    (b / rel).write_text("line one from b\n")
    assert vs.commit(a, "a edits", [rel], sleep=no_sleep)["status"] == "pushed"
    res = vs.commit(b, "b edits", [rel], sleep=no_sleep)
    assert res["status"] == "conflict"
    assert res["files"] == [rel]
    assert not vs.in_progress(b)
    assert git_out(b, "status", "--porcelain") == ""


def test_conflict_names_the_stuck_earlier_commit(clone):
    a, b = clone(), clone()
    set_places(a, 26)
    set_places(b, 27)
    assert vs.commit(a, "a", ["projects/trip-app.md"], sleep=no_sleep)["status"] == "pushed"
    assert vs.commit(b, "earlier writer", ["projects/trip-app.md"], sleep=no_sleep)["status"] == "conflict"
    write(b, "notes/unrelated.md", "u\n")
    res = vs.commit(b, "later writer", ["notes/unrelated.md"], sleep=no_sleep)
    assert res["status"] == "conflict"
    assert res["files"] == ["projects/trip-app.md"]
    assert res["stuck"] == ["earlier writer"]  # not the caller's own commit


def test_documented_conflict_recovery(clone):
    """docs/memory.md, When a commit conflicts: pull --rebase, resolve, add, rebase --continue, commit again."""
    a, b = clone(), clone()
    set_places(a, 26)
    set_places(b, 27)
    vs.commit(a, "a", ["projects/trip-app.md"], sleep=no_sleep)
    assert vs.commit(b, "b", ["projects/trip-app.md"], sleep=no_sleep)["status"] == "conflict"
    subprocess.run(["git", "-C", str(b), "pull", "--rebase"], capture_output=True)
    (b / "projects" / "trip-app.md").write_text("---\nas_of: 2026-09-01\n---\n\n# Trip app\n\nplaces: 27\n")
    git_out(b, "add", "projects/trip-app.md")
    subprocess.run(["git", "-C", str(b), "rebase", "--continue"], check=True, capture_output=True,
                   env={**__import__("os").environ, "GIT_EDITOR": "true"})
    write(b, "notes/later.md", "l\n")
    assert vs.commit(b, "later", ["notes/later.md"], sleep=no_sleep)["status"] == "pushed"
    assert "places: 27" in git_out(b, "show", "origin/main:projects/trip-app.md")


def test_conflict_stuck_is_own_commit(clone):
    a, b = clone(), clone()
    set_places(a, 26)
    set_places(b, 27)
    vs.commit(a, "a", ["projects/trip-app.md"], sleep=no_sleep)
    assert vs.commit(b, "b", ["projects/trip-app.md"], sleep=no_sleep)["stuck"] == ["b"]


def test_union_merges_journal_appends(clone):
    a, b = clone(), clone()
    j = f"notes/journal/{JOURNAL_DAY}.md"
    (a / j).write_text((a / j).read_text() + "- from a\n")
    (b / j).write_text((b / j).read_text() + "- from b\n")
    assert vs.commit(a, "a", [j], sleep=no_sleep)["status"] == "pushed"
    assert vs.commit(b, "b", [j], sleep=no_sleep)["status"] == "pushed"
    text = git_out(b, "show", f"origin/main:{j}")
    assert "- from a" in text and "- from b" in text


def test_offline_then_next_commit_pushes(clone, tmp_path):
    a = clone()
    url = git_out(a, "remote", "get-url", "origin")
    git_out(a, "remote", "set-url", "origin", str(tmp_path / "nowhere.git"))
    write(a, "notes/a.md", "a\n")
    res = vs.commit(a, "a", ["notes/a.md"], sleep=no_sleep)
    assert res["status"] == "offline"
    git_out(a, "remote", "set-url", "origin", url)
    assert vs.commit(a, "again", ["notes/a.md"], sleep=no_sleep)["status"] == "pushed"
    assert "notes/a.md" in origin_files(a)


def test_stash_conflict_keeps_stash(clone):
    a, b = clone(), clone()
    set_places(a, 26)  # uncommitted edit by another writer on a
    set_places(b, 27)
    assert vs.commit(b, "b", ["projects/trip-app.md"], sleep=no_sleep)["status"] == "pushed"
    write(a, "notes/a.md", "a\n")
    res = vs.commit(a, "a", ["notes/a.md"], sleep=no_sleep)
    assert res["status"] == "stash-conflict"
    assert res["files"] == ["projects/trip-app.md"]
    assert "\x1b" not in res["detail"] and "\r" not in res["detail"]
    assert git_out(a, "stash", "list") != ""
    # the next writer is told plainly why it cannot commit, instead of a vague git error
    write(a, "notes/c.md", "c\n")
    with pytest.raises(vs.Refused, match="projects/trip-app.md") as e:
        vs.commit(a, "c", ["notes/c.md"], sleep=no_sleep)
    assert "stash" in str(e.value)
    with pytest.raises(vs.Refused, match="projects/trip-app.md"):
        vs.pull(a)
    # documented recovery: resolve the markers, clear the conflict state, drop the stash
    (a / "projects" / "trip-app.md").write_text("---\nas_of: 2026-09-01\n---\n\n# Trip app\n\nplaces: 26\n")
    git_out(a, "reset", "-q", "--", "projects/trip-app.md")
    git_out(a, "stash", "drop")
    assert vs.commit(a, "c", ["notes/c.md"], sleep=no_sleep)["status"] == "pushed"


def test_same_edit_on_both_sides_never_conflicts(clone):
    """Git merges two identical changes itself, so a stash pop cannot leave two equal sides."""
    a, b = clone(), clone()
    set_places(a, 26)  # uncommitted, the same text b commits
    set_places(b, 26)
    assert vs.commit(b, "b", ["projects/trip-app.md"], sleep=no_sleep)["status"] == "pushed"
    write(a, "notes/a.md", "a\n")
    assert vs.commit(a, "a", ["notes/a.md"], sleep=no_sleep)["status"] == "pushed"
    assert vs.unmerged(a) == []


def index_text(as_of):
    return f"---\nas_of: {as_of}\nrefresh: monthly\n---\n\n{vf.BEGIN}\nold table\n{vf.END}\n"


def test_freshness_refresh_leaves_a_stash_conflict_alone(clone):
    """The session-start refresh rewrote every `as_of:` line, both sides of the conflict
    included, so the next sessions saw two identical sides."""
    seed = clone()
    rel = "planning/current-state.md"
    write(seed, rel, index_text("2026-03-01"))
    assert vs.commit(seed, "seed index", [rel], sleep=no_sleep)["status"] == "pushed"
    a, b = clone(), clone()
    write(a, rel, index_text("2026-03-10"))  # uncommitted refresh on a
    write(b, rel, index_text("2026-03-11"))
    assert vs.commit(b, "b", [rel], sleep=no_sleep)["status"] == "pushed"
    assert vs.pull(a)["status"] == "stash-conflict"
    before = (a / rel).read_text()
    assert vf.refresh(a, date(2026, 3, 11)) is False
    assert (a / rel).read_text() == before


def test_lock_blocks_second_writer(clone, monkeypatch):
    a = clone()
    write(a, "notes/a.md", "a\n")
    monkeypatch.setattr(vs, "LOCK_TIMEOUT", 0.3)
    with vs.locked(a):
        with pytest.raises(vs.Refused, match="another vault-sync"):
            vs.commit(a, "a", ["notes/a.md"], sleep=no_sleep)


def test_stress_three_writers_sixty_commits(clone):
    clones = [clone() for _ in range(3)]
    errors = []

    def writer(i, repo):
        for n in range(20):
            rel = f"notes/w{i}-{n}.md"
            write(repo, rel, f"{i}-{n}\n")
            res = vs.commit(repo, rel, [rel], retries=50, sleep=lambda s: None)
            if res["status"] != "pushed":
                errors.append(res)

    threads = [threading.Thread(target=writer, args=(i, r)) for i, r in enumerate(clones)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    files = origin_files(clones[0])
    assert all(f"notes/w{i}-{n}.md" in files for i in range(3) for n in range(20))
    assert git_out(clones[0], "log", "--merges", "--oneline", "origin/main") == ""


# --- agent, park, pull, journal ----------------------------------
import re  # noqa: E402


def test_append_journal_creates_with_header(clone):
    a = clone()
    rel = vs.append_journal(a, "2026-10-01", "- hello")
    text = (a / rel).read_text()
    assert rel == "notes/journal/2026-10-01.md"
    assert text.startswith("---\ntitle: \"Journal — 2026-10-01\"")
    assert "## Session Log\n" in text and text.endswith("- hello\n")


def test_append_journal_bumps_updated(clone):
    a = clone()
    vs.append_journal(a, "2026-10-01", "- one")
    f = a / "notes/journal/2026-10-01.md"
    f.write_text(f.read_text().replace("updated: 2026-10-01", "updated: 2026-01-01"))
    vs.append_journal(a, "2026-10-01", "- two")
    assert "updated: 2026-10-01" in f.read_text()


def test_both_sites_create_same_journal(clone):
    a, b = clone(), clone()
    ra = vs.append_journal(a, "2026-10-02", "- entry from laptop")
    rb = vs.append_journal(b, "2026-10-02", "- entry from cloud")
    assert vs.commit(a, "a", [ra], sleep=no_sleep)["status"] == "pushed"
    assert vs.commit(b, "b", [rb], sleep=no_sleep)["status"] == "pushed"
    text = git_out(b, "show", "origin/main:notes/journal/2026-10-02.md")
    assert "- entry from laptop" in text and "- entry from cloud" in text


def test_agent_refuses_sensitive_and_directories(clone):
    a = clone()
    write(a, "life/secret.md", "---\nsensitive: true\n---\nx\n")
    with pytest.raises(vs.Refused, match="sensitive"):
        vs.commit(a, "m", ["life/secret.md"], agent=True, sleep=no_sleep)
    with pytest.raises(vs.Refused, match="directories"):
        vs.commit(a, "m", ["life"], agent=True, sleep=no_sleep)
    # interactive sessions may still commit it
    assert vs.commit(a, "m", ["life/secret.md"], sleep=no_sleep)["status"] == "pushed"


@pytest.mark.parametrize("agent", [True, False])
def test_glob_path_commits_nothing_else(clone, agent):
    a = clone()
    write(a, "life/secret.md", "---\nsensitive: true\n---\nx\n")
    write(a, "notes/other-writer.md", "o\n")
    before = git_out(a, "rev-parse", "HEAD")
    for pattern in (["*"], ["notes/*.md"], ["life/*"]):
        with pytest.raises(vs.Refused, match="did not match"):
            vs.commit(a, "glob", pattern, agent=agent, sleep=no_sleep)
    assert git_out(a, "rev-parse", "HEAD") == before
    assert git_out(a, "diff", "--cached", "--name-only") == ""
    assert {"life/secret.md", "notes/other-writer.md"}.isdisjoint(origin_files(a))


def test_file_named_with_glob_chars_commits_alone(clone):
    a = clone()
    write(a, "notes/a*.md", "star\n")
    write(a, "notes/[b].md", "bracket\n")
    write(a, "notes/ab.md", "other writer\n")
    write(a, "notes/b.md", "other writer\n")
    assert vs.commit(a, "star", ["notes/a*.md"], sleep=no_sleep)["status"] == "pushed"
    assert git_out(a, "show", "--name-only", "--format=", "HEAD") == "notes/a*.md"
    assert vs.commit(a, "bracket", ["notes/[b].md"], sleep=no_sleep)["status"] == "pushed"
    files = origin_files(a)
    assert {"notes/a*.md", "notes/[b].md"} <= files
    assert "notes/ab.md" not in files and "notes/b.md" not in files


def test_agent_commit_author(clone):
    a = clone()
    write(a, "notes/digest.md", "d\n")
    vs.commit(a, "digest", ["notes/digest.md"], agent=True, sleep=no_sleep)
    assert git_out(a, "log", "-1", "--format=%an") == "Bob (cloud agent)"


def test_pull_updates_and_lists_parked(clone):
    a, b = clone(), clone()
    write(b, "notes/new.md", "n\n")
    vs.commit(b, "new", ["notes/new.md"], sleep=no_sleep)
    git_out(b, "push", "-q", "origin", "HEAD:refs/heads/bob/r0-deadbee")
    res = vs.pull(a)
    assert res["status"] == "pulled" and (a / "notes/new.md").exists()
    assert vs.parked(a) == ["bob/r0-deadbee"]


def refresh_places(wt, value):
    """The fake agent's unit: rewrite the places line against whatever the file says now."""
    f = wt / "projects" / "trip-app.md"
    f.write_text(re.sub(r"places: \d+", f"places: {value}", f.read_text()))


def agent_worktree(host, tmp_path, run_id):
    wt = tmp_path / "vault-runs" / run_id
    git_out(host, "fetch", "-q")
    git_out(host, "worktree", "add", "-q", "-b", f"bob/{run_id}", str(wt), "origin/main")
    return wt


def test_fake_agent_redo_succeeds(clone, tmp_path):
    human, host = clone("laptop"), clone("cloud")
    wt = agent_worktree(host, tmp_path, "r1")
    set_places(human, 26)
    vs.commit(human, "human", ["projects/trip-app.md"], sleep=no_sleep)
    refresh_places(wt, 30)
    assert vs.commit(wt, "refresh", ["projects/trip-app.md"], agent=True, sleep=no_sleep)["status"] == "conflict"
    git_out(wt, "reset", "-q", "--hard", "origin/main")  # redo against fresh content
    refresh_places(wt, 31)
    assert vs.commit(wt, "refresh", ["projects/trip-app.md"], agent=True, sleep=no_sleep)["status"] == "pushed"
    git_out(human, "fetch", "-q")  # human's own local origin/main only updates on its own fetch/push
    assert "places: 31" in git_out(human, "show", "origin/main:projects/trip-app.md")


def test_fake_agent_second_conflict_parks(clone, tmp_path):
    human, host = clone("laptop"), clone("cloud")
    wt = agent_worktree(host, tmp_path, "r2")
    set_places(human, 26)
    vs.commit(human, "human 1", ["projects/trip-app.md"], sleep=no_sleep)
    refresh_places(wt, 30)
    assert vs.commit(wt, "refresh", ["projects/trip-app.md"], agent=True, sleep=no_sleep)["status"] == "conflict"
    git_out(wt, "reset", "-q", "--hard", "origin/main")
    refresh_places(wt, 31)
    f = human / "projects" / "trip-app.md"
    f.write_text(f.read_text().replace("places: 26", "places: 27"))
    vs.commit(human, "human 2", ["projects/trip-app.md"], sleep=no_sleep)
    res = vs.commit(wt, "refresh", ["projects/trip-app.md"], agent=True, sleep=no_sleep)
    assert res["status"] == "conflict"
    parked = vs.park(wt, "r2", "refresh trip-app", res["files"], today=JOURNAL_DAY)
    assert parked["status"] == "parked" and parked["branch"].startswith("bob/r2-")
    assert parked["journal"]["status"] == "pushed"
    git_out(human, "fetch", "-q")
    assert "places: 31" in git_out(human, "show", f"origin/{parked['branch']}:projects/trip-app.md")
    main_state = git_out(human, "show", "origin/main:projects/trip-app.md")
    assert "places: 27" in main_state  # the human wins on main
    journal = git_out(human, "show", f"origin/main:notes/journal/{JOURNAL_DAY}.md")
    assert f"on `{parked['branch']}`" in journal and "projects/trip-app.md" in journal


def test_park_refuses_dirty_tree_and_multiple_commits(clone, tmp_path):
    host = clone("cloud")
    wt = agent_worktree(host, tmp_path, "r3")
    write(wt, "notes/dirty.md", "d\n")
    with pytest.raises(vs.Refused, match="clean"):
        vs.park(wt, "r3", "m", [])
    (wt / "notes/dirty.md").unlink()
    for n in (1, 2):
        write(wt, f"notes/u{n}.md", "u\n")
        git_out(wt, "add", "-A")
        git_out(wt, "commit", "-q", "-m", f"u{n}")
    with pytest.raises(vs.Refused, match="exactly one"):
        vs.park(wt, "r3", "m", [])


def test_park_rejects_bad_run_id(clone):
    a = clone()
    with pytest.raises(vs.Refused, match="run id"):
        vs.park(a, "../evil", "m", [])


# --- CLI -----------------------------------------------------------
import json  # noqa: E402
import subprocess  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "vault_sync.py"


def run_cli(*args):
    r = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
    return r.returncode, json.loads(r.stdout)


def test_cli_commit_and_refusal(clone):
    a = clone()
    write(a, "notes/cli.md", "c\n")
    code, res = run_cli("--vault", str(a), "commit", "-m", "cli", "--", "notes/cli.md")
    assert code == 0 and res["status"] == "pushed"
    code, res = run_cli("--vault", str(a), "commit", "-m", "cli")
    assert code == 2 and res["status"] == "refused"


def test_cli_pull(clone):
    a = clone()
    code, res = run_cli("--vault", str(a), "pull")
    assert code == 0 and res["status"] == "pulled"


def test_cli_message_starting_with_dash(clone):
    a = clone()
    write(a, "notes/x.md", "x\n")
    code, res = run_cli("--vault", str(a), "commit", "--message=-fixed-bug", "--", "notes/x.md")
    assert code == 0 and res["status"] == "pushed"
    assert git_out(a, "log", "-1", "--format=%s") == "-fixed-bug"


# --- upsert_journal --------------------------------------------------

UPSERT_DAY = "2026-10-25"
FULL = "f1f2f3f4-full-session-id"


def journal(a, body):
    return write(a, f"notes/journal/{UPSERT_DAY}.md",
                 f"---\nupdated: 2026-10-01\n---\n\n# {UPSERT_DAY}\n\n## Session Log\n{body}")


def test_upsert_appends_when_absent(clone):
    a = clone()
    rel = vs.upsert_journal(a, UPSERT_DAY, FULL, f"\n### 10:00 — New\n**Session:** `{FULL}`\nbody\n")
    text = (a / rel).read_text()
    assert rel == f"notes/journal/{UPSERT_DAY}.md"
    assert text.endswith(f"### 10:00 — New\n**Session:** `{FULL}`\nbody\n")


def test_upsert_replaces_8char_entry_with_full_id(clone):
    a = clone()
    f = journal(a, f"\n### 09:00 — Old\n**Session:** `{FULL[:8]}`\nold line\n\n"
                   f"### 11:00 — Other\n**Session:** `aaaaaaaa`\nkeep\n")
    vs.upsert_journal(a, UPSERT_DAY, FULL, f"### 09:00 — New\n**Session:** `{FULL}`\nnew line\n")
    text = f.read_text()
    assert "old line" not in text
    assert f"**Session:** `{FULL}`\nnew line\n\n### 11:00 — Other" in text
    assert text.count("### 09:00") == 1 and "updated: 2026-10-25" in text


def test_upsert_span_includes_subheadings_and_keeps_neighbours(clone):
    a = clone()
    before = "\n### 08:00 — First\n**Session:** `bbbbbbbb`\nfirst\n"
    after = "\n### 12:00 — Last\n**Session:** `cccccccc`\nlast\n"
    f = journal(a, before + f"\n### 09:00 — Mid\n**Session:** `{FULL}`\nx\n#### Detail\ny\n" + after)
    vs.upsert_journal(a, UPSERT_DAY, FULL, f"### 09:00 — Mid v2\n**Session:** `{FULL}`\nz\n")
    text = f.read_text()
    assert "#### Detail" not in text and "\ny\n" not in text
    assert text.endswith(f"### 09:00 — Mid v2\n**Session:** `{FULL}`\nz\n" + after)
    assert before in text


def test_upsert_last_entry_in_file(clone):
    a = clone()
    f = journal(a, f"\n### 09:00 — Old\n**Session:** `{FULL}`\nold\n")
    vs.upsert_journal(a, UPSERT_DAY, FULL, f"### 09:00 — New\n**Session:** `{FULL}`\nnew\n")
    assert f.read_text().endswith(f"## Session Log\n\n### 09:00 — New\n**Session:** `{FULL}`\nnew\n")


def test_upsert_ignores_hash_lines_inside_code_fences(clone):
    a = clone()
    after = "\n### 12:00 — Last\n**Session:** `cccccccc`\nlast\n"
    f = journal(a, f"\n### 09:00 — Old\n**Session:** `{FULL}`\n```bash\n# a comment\necho hi\n```\ntail\n" + after)
    vs.upsert_journal(a, UPSERT_DAY, FULL, f"### 09:00 — New\n**Session:** `{FULL}`\nnew\n")
    text = f.read_text()
    assert "echo hi" not in text and "tail" not in text and text.endswith("new\n" + after)


def test_upsert_never_replaces_a_day_level_section(clone):
    a = clone()
    f = journal(a, f"**Session:** `{FULL}`\nloose line under the log\n")
    vs.upsert_journal(a, UPSERT_DAY, FULL, f"### 09:00 — New\n**Session:** `{FULL}`\nnew\n")
    text = f.read_text()
    assert "## Session Log\n" in text and "loose line under the log" in text
    assert text.endswith(f"### 09:00 — New\n**Session:** `{FULL}`\nnew\n")


def test_concurrent_upserts_keep_every_entry(clone):
    a = clone()
    ids = [f"{n:08d}-0000-0000-0000-000000000000" for n in range(12)]
    gate = threading.Barrier(len(ids))

    def write_one(sid):
        gate.wait()
        for _ in range(5):
            vs.upsert_journal(a, UPSERT_DAY, sid, f"### 10:00 — {sid[:8]}\n**Session:** `{sid}`\n" + "x" * 2000 + "\n")

    threads = [threading.Thread(target=write_one, args=(sid,)) for sid in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    text = (a / f"notes/journal/{UPSERT_DAY}.md").read_text()
    assert all(text.count(f"`{sid}`") == 1 for sid in ids)


# --- dedupe after a union merge -------------------------------------------

def test_has_journal_entry_matches_8_chars(clone):
    a = clone()
    journal(a, f"\n### 09:00 — Old\n**Session:** `{FULL[:8]}`\nold\n")
    assert vs.has_journal_entry(a, UPSERT_DAY, FULL)
    assert not vs.has_journal_entry(a, UPSERT_DAY, "aaaaaaaa-0000")
    assert not vs.has_journal_entry(a, "2026-01-01", FULL)


def test_dedupe_keeps_the_last_copy_and_neighbours(clone):
    a = clone()
    other = "\n### 11:00 — Other\n**Session:** `aaaaaaaa`\nkeep\n"
    f = journal(a, f"\n### 09:00 — Old\n**Session:** `{FULL[:8]}`\nold\n#### Detail\nx\n" + other
                + f"\n### 09:00 — New\n**Session:** `{FULL}`\nnew\n")
    assert vs.dedupe_journal(a, UPSERT_DAY) == f"notes/journal/{UPSERT_DAY}.md"
    text = f.read_text()
    assert "old" not in text and "#### Detail" not in text
    assert text.endswith("## Session Log\n" + other + f"\n### 09:00 — New\n**Session:** `{FULL}`\nnew\n")


def test_dedupe_without_duplicates_changes_nothing(clone):
    a = clone()
    body = f"\n### 09:00 — One\n**Session:** `{FULL}`\none\n\n### 10:00 — Two\n**Session:** `aaaaaaaa`\ntwo\n"
    f = journal(a, body)
    before = f.read_text()
    assert vs.dedupe_journal(a, UPSERT_DAY) is None and f.read_text() == before
    assert vs.dedupe_journal(a, "2026-01-01") is None


def test_dedupe_keeps_a_sessions_separate_entries(clone):
    # One session may write two entries at different times; both are real
    a = clone()
    body = (f"\n### 16:05 — First fix\n**Session:** `{FULL}`\none\n"
            f"\n### 17:05 — Second fix\n**Session:** `{FULL}`\ntwo\n")
    f = journal(a, body)
    assert vs.dedupe_journal(a, UPSERT_DAY) is None and f.read_text().endswith(body)


def test_dedupe_drops_a_bare_heading_stacked_by_union(clone):
    a = clone()
    f = journal(a, f"\n### 09:00 — Old title\n### 09:00 — New title\n**Session:** `{FULL}`\nbody\n")
    assert vs.dedupe_journal(a, UPSERT_DAY)
    assert f.read_text().endswith(f"## Session Log\n\n### 09:00 — New title\n**Session:** `{FULL}`\nbody\n")


def test_union_merge_then_repair_restores_one_entry(clone):
    # Two whole copies with the same time: dedupe keeps the last, the upsert replaces it with ours
    a = clone()
    f = journal(a, f"\n### 09:00 — Theirs\n**Session:** `{FULL}`\ntheirs\n"
                   f"\n### 09:00 — Ours stale\n**Session:** `{FULL}`\nstale\n")
    vs.dedupe_journal(a, UPSERT_DAY)
    vs.upsert_journal(a, UPSERT_DAY, FULL, f"\n### 09:00 — Ours\n**Session:** `{FULL}`\nours\n")
    text = f.read_text()
    assert text.count(f"`{FULL}`") == 1 and text.endswith("### 09:00 — Ours\n**Session:** `" + FULL + "`\nours\n")


# --- one journal entry file per session -------------------------------------

import multiprocessing  # noqa: E402

SID_A = "aaaaaaaa-full-session-id"
SID_B = "bbbbbbbb-full-session-id"


def entry_text(sid, hhmm, title="Did a thing"):
    return f"\n### {hhmm} — {title}\n**Session:** `{sid}`\nBody for {sid[:8]}.\n"


def _write_proc(vault, sid, hhmm):
    vs.write_journal_entry(Path(vault), "2026-12-08", sid, entry_text(sid, hhmm), hhmm)


def test_two_concurrent_writes_lose_nothing(tmp_path):
    procs = [multiprocessing.Process(target=_write_proc, args=(str(tmp_path), sid, hhmm))
             for sid, hhmm in ((SID_A, "09:00"), (SID_B, "09:00"))]
    for p in procs:
        p.start()
    for p in procs:
        p.join()
    assert all(p.exitcode == 0 for p in procs)
    files = sorted((tmp_path / "notes/journal/2026-12-08").glob("*.md"))
    assert [f.name for f in files] == ["0900-aaaaaaaa.md", "0900-bbbbbbbb.md"]
    assert {e.session8 for e in vs.day_entries(tmp_path, "2026-12-08")} == {"aaaaaaaa", "bbbbbbbb"}


def test_entry_file_layout(tmp_path):
    p = vs.write_journal_entry(tmp_path, "2026-12-08", SID_A, entry_text(SID_A, "09:00"), "09:00")
    assert p == vs.journal_entry_path(tmp_path, "2026-12-08", SID_A, "09:00")
    assert p == tmp_path / "notes/journal/2026-12-08/0900-aaaaaaaa.md"
    text = p.read_text()
    assert text.startswith("---\n") and "date: 2026-12-08" in text and "session: aaaaaaaa" in text
    assert "tags: [journal]" in text and "title:" in text
    assert f"**Session:** `{SID_A}`" in text
    assert not list(p.parent.glob("*.tmp"))


def test_same_session_rewrite_keeps_the_first_name(tmp_path):
    vs.write_journal_entry(tmp_path, "2026-12-08", SID_A, entry_text(SID_A, "09:00", "first"), "09:00")
    p = vs.write_journal_entry(tmp_path, "2026-12-08", SID_A, entry_text(SID_A, "10:30", "second"), "10:30")
    files = sorted((tmp_path / "notes/journal/2026-12-08").glob("*.md"))
    assert [f.name for f in files] == ["0900-aaaaaaaa.md"] and p == files[0]
    assert "second" in files[0].read_text() and "first" not in files[0].read_text()


def test_rewrite_commit_leaves_no_duplicate_in_head(clone):
    a = clone()
    p = vs.write_journal_entry(a, "2026-12-08", SID_A, entry_text(SID_A, "09:00", "first"), "09:00")
    vs.commit(a, "one", [str(p.relative_to(a))], sleep=no_sleep)
    p = vs.write_journal_entry(a, "2026-12-08", SID_A, entry_text(SID_A, "10:30", "second"), "10:30")
    vs.commit(a, "two", [str(p.relative_to(a))], sleep=no_sleep)
    assert git_out(a, "ls-tree", "-r", "--name-only", "HEAD", "notes/journal/2026-12-08") == \
        "notes/journal/2026-12-08/0900-aaaaaaaa.md"


LEGACY = """---
title: "Journal"
---

# 2026-12-08

## Session Log

### 08:15 — Early thing
**Session:** `cccccccc-full-session-id`
Legacy early.

### 9:05 — Shared session
**Session:** `aaaaaaaa-full-session-id`
Legacy copy of A.
"""


def test_legacy_day_file_merges(tmp_path):
    j = tmp_path / "notes/journal"
    j.mkdir(parents=True)
    (j / "2026-12-08.md").write_text(LEGACY)
    vs.write_journal_entry(tmp_path, "2026-12-08", SID_A, entry_text(SID_A, "09:05", "New A"), "09:05")
    vs.write_journal_entry(tmp_path, "2026-12-08", SID_B, entry_text(SID_B, "07:00", "New B"), "07:00")
    got = vs.day_entries(tmp_path, "2026-12-08")
    assert [(e.time, e.session8) for e in got] == [("07:00", "bbbbbbbb"), ("08:15", "cccccccc"), ("09:05", "aaaaaaaa")]
    a = got[2]
    assert "New A" in a.text and "Legacy copy" not in a.text and a.path.parent.name == "2026-12-08"
    assert "Legacy early." in got[1].text and got[1].path == j / "2026-12-08.md"


def test_render_day_last_and_max_chars(tmp_path):
    for i, sid in enumerate((SID_A, SID_B)):
        vs.write_journal_entry(tmp_path, "2026-12-08", sid, entry_text(sid, f"0{i + 8}:00"), f"0{i + 8}:00")
    full = vs.render_day(tmp_path, "2026-12-08")
    assert "bbbbbbbb" in full and "aaaaaaaa" in full
    last = vs.render_day(tmp_path, "2026-12-08", last=1)
    assert "bbbbbbbb" in last and "aaaaaaaa" not in last
    assert len(vs.render_day(tmp_path, "2026-12-08", max_chars=80)) <= 80
    assert vs.render_day(tmp_path, "2026-01-01") == ""


def test_has_journal_entry_sees_entry_files(tmp_path):
    assert not vs.has_journal_entry(tmp_path, "2026-12-08", SID_A)
    vs.write_journal_entry(tmp_path, "2026-12-08", SID_A, entry_text(SID_A, "09:00"), "09:00")
    assert vs.has_journal_entry(tmp_path, "2026-12-08", SID_A)
    assert vs.has_journal_entry(tmp_path, "2026-12-08", SID_A[:8])
    assert not vs.has_journal_entry(tmp_path, "2026-12-08", SID_B)
    assert vs.has_journal_entry(tmp_path, "2026-12-09", SID_A)  # crossed midnight: the start day's file
    assert not vs.has_journal_entry(tmp_path, "2026-12-10", SID_A)


# --- legacy day files, notes, sensitive entries ---------------------------------------------------------

DAY_SUMMARY = """---
title: "Journal"
---

# 2026-12-08

## Day Summary
Alex planned a trip and tested the app.

## Session Log

### 08:15 — Early thing
**Session:** `cccccccc-full-session-id`
Legacy early.
"""


def test_legacy_remainder_is_one_entry_rendered_last(tmp_path):
    j = tmp_path / "notes/journal"
    j.mkdir(parents=True)
    (j / "2026-12-08.md").write_text(DAY_SUMMARY)
    vs.write_journal_entry(tmp_path, "2026-12-08", SID_A, entry_text(SID_A, "23:00"), "23:00")
    got = vs.day_entries(tmp_path, "2026-12-08")
    assert [(e.time, e.session8) for e in got] == [("08:15", "cccccccc"), ("23:00", "aaaaaaaa"), ("", "")]
    rest = got[-1]
    assert rest.path == j / "2026-12-08.md"
    assert "Alex planned a trip" in rest.text and "## Day Summary" in rest.text
    assert "title:" not in rest.text and "# 2026-12-08" not in rest.text and "Legacy early." not in rest.text
    assert vs.render_day(tmp_path, "2026-12-08").endswith("Alex planned a trip and tested the app.\n\n## Session Log")


def test_park_only_day_is_shown(tmp_path):
    vs.append_journal(tmp_path, "2026-12-08", "- Bob parked abc1234 on bob/run-abc1234")
    got = vs.day_entries(tmp_path, "2026-12-08")
    assert len(got) == 1 and "Bob parked abc1234" in got[0].text
    assert "Bob parked abc1234" in vs.render_day(tmp_path, "2026-12-08")


def test_empty_header_only_legacy_file_adds_nothing(tmp_path):
    j = tmp_path / "notes/journal"
    j.mkdir(parents=True)
    (j / "2026-12-08.md").write_text(vs.JOURNAL_HEADER.format(d="2026-12-08")
                                     + f"\n### 09:00 — X\n**Session:** `{SID_A}`\nbody\n")
    assert [e.session8 for e in vs.day_entries(tmp_path, "2026-12-08")] == ["aaaaaaaa"]


def test_note_file_layout_collisions_and_listing(tmp_path):
    p1 = vs.write_journal_note(tmp_path, "2026-12-08", "14:05", "library-call", "## Library — book on hold\nReady Friday.\n")
    p2 = vs.write_journal_note(tmp_path, "2026-12-08", "14:05", "library-call", "second\n")
    p3 = vs.write_journal_note(tmp_path, "2026-12-08", "1405", "library-call", "third\n")
    folder = tmp_path / "notes/journal/2026-12-08"
    assert [p1.name, p2.name, p3.name] == ["1405-note-library-call.md", "1405-note-library-call-2.md",
                                           "1405-note-library-call-3.md"]
    assert p1.read_text().startswith("---\n") and "tags: [journal]" in p1.read_text()
    got = vs.day_entries(tmp_path, "2026-12-08")
    assert [(e.time, e.session8) for e in got] == [("14:05", "")] * 3
    assert "Ready Friday." in vs.render_day(tmp_path, "2026-12-08")
    # a session rewrite never touches a note, even one whose slug looks like a session id
    vs.write_journal_note(tmp_path, "2026-12-08", "08:00", "aaaaaaaa", "note body\n")
    assert not vs.has_journal_entry(tmp_path, "2026-12-08", SID_A)
    p = vs.write_journal_entry(tmp_path, "2026-12-08", SID_A, entry_text(SID_A, "09:00"), "09:00")
    assert p.name == "0900-aaaaaaaa.md" and (folder / "0800-note-aaaaaaaa.md").read_text().endswith("note body\n")
    with pytest.raises(ValueError):
        vs.write_journal_note(tmp_path, "2026-12-08", "08:00", "Not Kebab", "x")


def test_sensitive_flag_and_frontmatter(tmp_path):
    p = vs.write_journal_entry(tmp_path, "2026-12-08", SID_A, entry_text(SID_A, "09:00"), "09:00", sensitive=True)
    assert vs.is_sensitive(p)
    q = vs.write_journal_entry(tmp_path, "2026-12-08", SID_B,
                               "---\nsensitive: true\n---\n" + entry_text(SID_B, "10:00"), "10:00")
    assert vs.is_sensitive(q) and q.read_text().count("---\n") == 2
    n = vs.write_journal_note(tmp_path, "2026-12-08", "11:00", "private", "x\n", sensitive=True)
    assert vs.is_sensitive(n)
    assert not vs.is_sensitive(vs.write_journal_note(tmp_path, "2026-12-08", "11:00", "plain", "x\n"))


def test_session_crossing_midnight_rewrites_previous_day(tmp_path):
    first = vs.write_journal_entry(tmp_path, "2026-12-07", SID_A, entry_text(SID_A, "23:30", "first"), "23:30")
    assert vs.has_journal_entry(tmp_path, "2026-12-08", SID_A)
    p = vs.write_journal_entry(tmp_path, "2026-12-08", SID_A, entry_text(SID_A, "23:30", "second"), "23:30")
    assert p == first and "second" in first.read_text()
    assert not (tmp_path / "notes/journal/2026-12-08").exists() or \
        not list((tmp_path / "notes/journal/2026-12-08").glob("*.md"))
    assert not vs.has_journal_entry(tmp_path, "2026-12-09", SID_A)
