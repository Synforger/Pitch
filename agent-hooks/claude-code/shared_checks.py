"""What the checks found in files, held by a worker for the sheets of one session it takes one after another, so that
one run of a check serves them all. Used by looked_files.py for the word and key scans and by hand_after.py for the
comparison with documents and for the files no check found anything in. Nothing of it is written to disk.

An answer is held by the place of the file, not by its content: a log written on all the time is never the same
content twice. It serves a look whose call had ended before the check read the file, while what the file held then
is still at its start: it is unchanged, or was only written on. What was written on it after that is a later
call's, whose look checks it. It serves only a look of a call that ran with the same variables: they can name what
a check goes by.

A file every check went through and found nothing in is held too, with what that judgement went by, so that a later
look need not judge it again at all. It serves a look whose call had ended before the judgement began, of a file
whose stamps all stand. A judgement is as old as the oldest held answer it took, and one that took the answer of a
file that has grown since is not held: the answer says nothing of what was added.
"""

from __future__ import annotations

import time
from pathlib import Path

READ_BYTES = 1 << 20
# A file written again within one tick of the file system's clock keeps its stamps, so one changed this lately is
# not kept: ten times the longest tick of Linux (10 ms).
SETTLED_S = 0.1
# A stamp of a whole second is taken for that of a file system that keeps no finer ones, 2 s at the coarsest (FAT).
COARSE_SETTLED_S = 2.0


def settled(changed_ns: int, asked_at: float) -> bool:
    """Whether a file last changed at `changed_ns` had stood so long at `asked_at` that a write after that moves a
    stamp."""
    return asked_at - changed_ns / 1e9 >= (COARSE_SETTLED_S if changed_ns % 1_000_000_000 == 0 else SETTLED_S)


def stamps_of(path: Path) -> tuple[int, int, int, int, int] | None:
    """(device, inode, size, change time, content time) of the file, or None where it cannot be asked."""
    try:
        held = path.stat()
    except OSError:
        return None
    return held.st_dev, held.st_ino, held.st_size, held.st_ctime_ns, held.st_mtime_ns


def _digest_of(path: Path, size: int) -> bytes | None:
    """The hash of the first `size` bytes of the file, or None where it holds fewer or cannot be read."""
    import hashlib   # loaded where it is used: most calls find no changed file
    digest = hashlib.sha256()
    try:
        with path.open("rb") as opened:
            while size and (chunk := opened.read(min(size, READ_BYTES))):
                digest.update(chunk)
                size -= len(chunk)
    except OSError:
        return None
    return None if size else digest.digest()


def _still_there(then: tuple, digest: bytes, path: Path) -> bool:
    """Whether the file that had the stamps `then` and the hash `digest` holds all of that at its start still: its
    stamps stand, or it grew and what it held is unchanged."""
    if (now := stamps_of(path)) is None:
        return False
    return now == then or now[2] > then[2] and _digest_of(path, then[2]) == digest


class SharedChecks:
    """The answers one look takes and gives."""

    def __init__(self, held: dict[tuple, tuple], added: dict[tuple, tuple], ended: float,
                 served: dict[Path, float] | None = None) -> None:
        """`held` are the answers there are, `added` takes the new ones for the process that keeps them, and
        `ended` is when the call looked at had ended. `served` takes, for each file a held answer served, when the
        oldest such answer was asked, or 0 where the file has grown since."""
        self.held, self.added, self.ended, self.served = held, added, ended, served
        import after_queue      # a worker has it; no other process makes one of these
        # the variables of the call looked at, which the process has while it looks (after_worker.py)
        self._variables = tuple(sorted(after_queue.environment().items()))
        # when each file not served was asked for, and its stamps and hash then
        self._asked: dict[tuple, tuple[float, tuple, bytes]] = {}

    def take(self, check: tuple, path: Path) -> tuple[bool, object]:
        """(True, what the check found) where an answer of `check` on the file serves this look; else
        (False, None), and the file counts as asked from now (`give`). Ask before the check reads it."""
        key = ("checked", self._variables, *check, str(path))
        if (entry := self.held.get(key)) is not None and entry[0] > self.ended and _still_there(*entry[1:3], path):
            if self.served is not None:
                answered = entry[0] if stamps_of(path) == entry[1] else 0.0
                self.served[path] = min(answered, self.served.get(path, answered))
            return True, entry[3]
        asked_at = time.time()
        if (stamps := stamps_of(path)) is not None and (digest := _digest_of(path, stamps[2])) is not None:
            self._asked[key] = (asked_at, stamps, digest)
        return False, None

    def give(self, check: tuple, path: Path, found: object) -> None:
        """Keep what the check found in a file it read to its end, unless what the file held when it was asked for
        is no longer there."""
        key = ("checked", self._variables, *check, str(path))
        if (asked := self._asked.get(key)) is not None and _still_there(*asked[1:], path):
            self.held[key] = self.added[key] = (*asked, found)

    def take_clean(self, path: Path, stamps: tuple) -> tuple | None:
        """What the judgement went by that found nothing in the file (`give_clean`), where it serves this look and the
        file, which has `stamps` now, stands as it did then; else None."""
        entry = self.held.get(("clean", self._variables, str(path)))
        return entry[2] if entry is not None and entry[0] > self.ended and entry[1] == stamps else None

    def give_clean(self, path: Path, begun: float, stamps: tuple, went_by: tuple) -> None:
        """Keep that every check of the file, begun at `begun` when it had `stamps`, went to its end and found
        nothing, unless the file changed since, or so shortly before that a write after may have moved no stamp."""
        if stamps_of(path) == stamps and settled(max(stamps[3:]), begun):
            key = ("clean", self._variables, str(path))
            self.held[key] = self.added[key] = (begun, stamps, went_by)
