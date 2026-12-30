"""The folders the check after a call did not get to within its time, for the next call to look at (handed.py).

A folder left out is kept with the time its changes were asked for from, so a file put there during a call whose walk was
cut off is told after a later one. What no walk reached goes first the next time, and a folder a walk was cut off in goes
last: one folder too large to be walked in time does not keep the others from being looked at.

The list is one file for every session (`<marks folder>/handed/unwalked.json`), and the checks of several sessions run
at once, so what one writes is put beside what the others wrote since it read the list.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402

KEPT = guard_places.marks_folder() / "handed/unwalked.json"
# How long a check waits for another to have written the list. Every call waits for its check, so past this it
# writes without the lock.
LOCK_WAIT_S = 0.2
LOCK_ASK_S = 0.005      # between two tries at a lock another holds


class Left(NamedTuple):
    since: float        # its changes since this time are still to be told
    begun: bool         # whether the walk was cut off in it, not before it


def load() -> dict[Path, Left]:
    try:
        return {Path(folder): Left(float(since), bool(begun))
                for folder, (since, begun) in json.loads(KEPT.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def in_order(folders: list[Path], left: dict[Path, Left]) -> list[Path]:
    """The folders in the order to walk them: those no walk reached, the others, those a walk was cut off in."""
    return sorted(folders, key=lambda folder: 1 if folder not in left else 2 if left[folder].begun else 0)


def keep(before: dict[Path, Left], after: dict[Path, Left]) -> None:
    """Keep what this walk left out (`after`), and what other checks wrote since it read the list (`before`).
    The file is written only when something is left, or was."""
    if not before and not after:
        return
    try:
        KEPT.parent.mkdir(parents=True, exist_ok=True)
        with _locked():
            # an entry still as it was read is this walk's to answer for: kept only if it is in `after`
            kept = {folder: left for folder, left in load().items() if left != before.get(folder)}
            for folder, left in after.items():
                other = kept.get(folder, left)
                kept[folder] = Left(min(left.since, other.since), left.begun or other.begun)
            draft = KEPT.with_name(f"{KEPT.name}.{os.getpid()}")
            draft.write_text(json.dumps({str(folder): left for folder, left in kept.items()}, ensure_ascii=False),
                             encoding="utf-8")
            os.replace(draft, KEPT)
    except OSError:
        return


@contextlib.contextmanager
def _locked() -> Iterator[None]:
    """One check at a time reads and writes the list, for LOCK_WAIT_S at most. The lock is on a file of its own,
    as session_state.py's is: the list is replaced by each write."""
    until = time.monotonic() + LOCK_WAIT_S
    with KEPT.with_name("unwalked.lock").open("a") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > until:
                    break
                time.sleep(LOCK_ASK_S)
        yield
