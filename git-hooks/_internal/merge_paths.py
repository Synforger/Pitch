"""Which staged paths a merge under way put in the index itself: git-hooks/_internal/staged_places.py asks it
before it stops a commit for a path of another tab's folder.

A merge that met a conflict is closed by a commit, and that commit can name no path: git takes no part of a
merge. Most of what it holds is the other side's work, committed there already, so a path counts as the merge's
own where the index holds just what the merge writes for it, worked out anew by `git merge-tree`. In a file the
two sides changed against each other, that is the other side's version taken whole. Any other content was put there
by someone, and is judged as in every commit.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

#: Seconds a call of git may take.
CALL_TIMEOUT = 20
#: What `git merge-tree` ends with: every file merged, or some left in conflict. Any other end tells nothing.
MERGED, CONFLICTED = 0, 1


def put_by_merge(top: Path) -> set[str]:
    """The staged paths, as git names them from the top of the worktree, that hold what the merge under way gives
    them. Empty where no merge is under way, one of several heads is, or git cannot tell."""
    place = _git(top, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD")
    if place is None or not (head_file := Path(os.fsdecode(place.stdout).rstrip("\n"))).is_file():
        return set()
    heads = head_file.read_text().split()
    if len(heads) != 1:
        return set()
    merged = _git(top, "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", "HEAD", heads[0])
    if merged is None:
        return set()
    tree, *conflicted = [os.fsdecode(field) for field in merged.stdout.split(b"\0") if field]
    staged, by_hand, beside_theirs = _differing(top, "HEAD"), _differing(top, tree), _differing(top, heads[0])
    if staged is None or by_hand is None or beside_theirs is None:
        return set()
    return (staged - by_hand - set(conflicted)) | (staged & set(conflicted)) - beside_theirs


def _differing(top: Path, tree: str) -> set[str] | None:
    """The paths whose staged version is not the one `tree` holds, a path only one of them has among them."""
    told = _git(top, "diff-index", "--cached", "--name-only", "--no-renames", "-z", tree)
    return None if told is None else {os.fsdecode(name) for name in told.stdout.split(b"\0") if name}


def _git(top: Path, *words: str) -> subprocess.CompletedProcess[bytes] | None:
    """What git answers in the worktree at `top`, or None where it does not."""
    try:
        done = subprocess.run(["git", "-C", str(top), *words], capture_output=True, timeout=CALL_TIMEOUT,
                              check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    ends = (MERGED, CONFLICTED) if words[0] == "merge-tree" else (0,)
    return done if done.returncode in ends else None
