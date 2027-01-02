"""Which object stores hold the private side of a push: the repositories of the checked areas.

Asked by same_files.py, which compares a push with what they hold, and by push_memory.py, which only has to know
that none of them took anything; so nothing heavy is imported here (importing same_files.py costs some 30 ms of
CPU, most of it concurrent.futures and what its check on trial records with).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import ModuleType

#: Up to this many folders are asked one after another: asking them side by side pays only for more, since
#: concurrent.futures has to be imported for it (some 20 ms).
FOLDERS_ASKED_ALONE = 2000
#: Questions put at once: the private side is tens of repositories and tens of thousands of folders, and each
#: question waits on the machine far longer than it works. Past some 4 nothing more was gained on 8 processors.
ASKED_AT_ONCE = 8


def object_store(folder: Path) -> Path | None:
    """The git folder that holds the objects of the repository at `folder`, the one its worktrees
    share; None when what lies there is no repository (a worktree whose clone is gone)."""
    store = folder / ".git"
    if store.is_file():
        line = store.read_text(errors="replace").strip()
        if not line.startswith("gitdir:"):
            return None
        store = folder / line.removeprefix("gitdir:").strip()
    if (store / "commondir").is_file():
        store = store / (store / "commondir").read_text().strip()
    return store.resolve() if (store / "objects").is_dir() else None


def private_repositories(corpus: ModuleType, areas: dict, checked: set[str], index: dict) -> dict[Path, list[Path]]:
    """object store -> its work trees, for the repositories that hold files of the checked areas:
    the folders the last walk saw, and those of documents listed since."""
    folders = set(json.loads(corpus.FOLDERS.read_text()))
    found = {Path(folder) for folder in holding_git(list(folders))}
    repos = corpus.Repos()
    newer = {os.path.dirname(key) for key, entry in index.items() if entry[2] in checked} - folders
    found |= {repo for folder in newer if (repo := repos.of(Path(folder)))}
    roots = [root for name in checked for root in areas[name]]
    stores: dict[Path, list[Path]] = {}
    for repo in sorted(found):
        place = corpus.area_root(areas, corpus.composed(repo))
        if ((place and place[0] in checked) or any(corpus.holds_below(repo, root) for root in roots)) \
                and (store := object_store(repo)):
            stores.setdefault(store, []).append(repo)
    return stores


def holding_git(folders: list[str]) -> list[str]:
    """Those of the folders that hold a `.git`, asked now: a repository made in a folder since the walk counts."""
    def of(share: list[str]) -> list[str]:
        return [folder for folder in share if os.path.lexists(os.path.join(folder, ".git"))]

    if len(folders) <= FOLDERS_ASKED_ALONE:
        return of(folders)
    from concurrent.futures import ThreadPoolExecutor   # only for many folders: see FOLDERS_ASKED_ALONE
    with ThreadPoolExecutor(ASKED_AT_ONCE) as pool:      # a share a thread: a folder each would cost more than it asks
        shares = pool.map(of, (folders[start::ASKED_AT_ONCE] for start in range(ASKED_AT_ONCE)))
        return [folder for share in shares for folder in share]
