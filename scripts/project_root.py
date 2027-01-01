"""Find the folder that holds vault/, also when a session works in a linked git worktree of it."""
import os
import subprocess
from pathlib import Path


def project_root(folder):
    """`folder`, or the main checkout of its repo when only that one has a vault/.

    vault/ and .local/ are kept out of git, so a linked worktree has neither."""
    folder = Path(folder).resolve()
    if (folder / "vault").is_dir():
        return folder
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # set inside a git hook: another repo's
    try:
        r = subprocess.run(["git", "-C", str(folder), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, timeout=5, env=env)
    except (OSError, subprocess.SubprocessError):
        return folder
    main = Path(r.stdout.strip()).parent
    return main if r.returncode == 0 and (main / "vault").is_dir() else folder
