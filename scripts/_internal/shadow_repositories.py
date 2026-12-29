"""A repository of the machine as the disposable copy of after-notices holds it: its history, remotes and ignore
rules, and no file of its own.

Used by after_notices_replay.py, so that the watch sees a written file in a repository that pushes where the real one
does. The real repository is read only: the copy borrows its objects through `objects/info/alternates`.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from shadow_machine import ShadowMachine

#: What of a repository's own folder is this worktree's, and what all its worktrees share.
OWN_FILES = ("HEAD", "index")
SHARED_FILES = ("config", "packed-refs")


def root_of(folder: Path) -> Path | None:
    """The innermost folder holding `folder` that is a repository's worktree, or None."""
    return next((each for each in (folder, *folder.parents) if (each / ".git").exists()), None)


def mirror(shadow: ShadowMachine, folder: Path) -> None:
    """Give the copy the repository that holds a folder of the machine, once. A folder in none is left as it is."""
    root = root_of(folder)
    if root is None:
        return
    target = shadow.path_of(root) / ".git"
    if target.exists():
        return
    done = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-dir",
                           "--git-common-dir"], capture_output=True, text=True)
    if done.returncode != 0:
        return
    own, shared = map(Path, done.stdout.split("\n")[:2])
    for sub in ("objects/info", "info", "refs"):
        (target / sub).mkdir(parents=True, exist_ok=True)
    for base, names in ((own, OWN_FILES), (shared, SHARED_FILES)):
        for name in names:
            if (base / name).is_file():
                shutil.copyfile(base / name, target / name)
    shutil.copytree(shared / "refs", target / "refs", dirs_exist_ok=True, copy_function=shutil.copyfile)
    (target / "objects/info/alternates").write_text(f"{shared / 'objects'}\n", encoding="utf-8")
    # The root's ignore rules go into the repository's own folder, so no file of the worktree is made.
    rules = [path.read_text(encoding="utf-8", errors="replace")
             for path in (shared / "info/exclude", root / ".gitignore") if path.is_file()]
    (target / "info/exclude").write_text("\n".join(rules), encoding="utf-8")
