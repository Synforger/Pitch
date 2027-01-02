"""Which files a walk of all below the home folder passes over because only their attributes moved. Called by
hand_after.py for a walk of the home folder, or of one that holds it: a place that wide says nothing of where a call
wrote.

Under home the change time of thousands of files can move at once with nothing written to them, and a look would read
each and tell of the example keys that published packages hold. So a file is passed over where its change time alone
says it changed: what it holds and the file itself are older, and no name was put into its folder or taken from it, so
it was not moved or linked there either. One written over in place with its older time put back is passed over too.
"""

from __future__ import annotations

import os
from pathlib import Path

import left_outside


def moved_alone(path: Path, stat: os.stat_result, since: float) -> bool:
    """Whether only the attributes of the file, with this stat, can have changed since `since`. False where that
    cannot be told, and for a link: what it leads to may be changed by a name in a folder other than the link's."""
    if stat.st_mtime >= since or path.is_symlink():
        return False
    try:
        if path.parent.stat().st_mtime >= since:
            return False
    except OSError:
        return False
    born = left_outside.born(path)
    return born is not None and born < since
