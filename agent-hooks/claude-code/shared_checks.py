"""What the checks found in files, held by a worker for the sheets of one session it takes one after another, so that
one run of a check serves them all. Used by looked_files.py for the word and key scans and by hand_after.py for the
comparison with documents. Nothing of it is written to disk.

An answer is held by the place of the file, not by its content: a log written on all the time is never the same
content twice. It serves a look whose call had ended before the check read the file, while what the file held then
is still at its start: it is unchanged, or was only written on. What was written on it after that is a later
call's, whose look checks it. It serves only a look of a call that ran with the same variables: they can name what
a check goes by.
"""

from __future__ import annotations

import time
from pathlib import Path

READ_BYTES = 1 << 20


def _stamps_of(path: Path) -> tuple[int, int, int, int, int] | None:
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
    if (now := _stamps_of(path)) is None:
        return False
    return now == then or now[2] > then[2] and _digest_of(path, then[2]) == digest


class SharedChecks:
    """The answers one look takes and gives."""

    def __init__(self, held: dict[tuple, tuple], added: dict[tuple, tuple], ended: float) -> None:
        """`held` are the answers there are, `added` takes the new ones for the process that keeps them, and
        `ended` is when the call looked at had ended."""
        self.held, self.added, self.ended = held, added, ended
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
            return True, entry[3]
        asked_at = time.time()
        if (stamps := _stamps_of(path)) is not None and (digest := _digest_of(path, stamps[2])) is not None:
            self._asked[key] = (asked_at, stamps, digest)
        return False, None

    def give(self, check: tuple, path: Path, found: object) -> None:
        """Keep what the check found in a file it read to its end, unless what the file held when it was asked for
        is no longer there."""
        key = ("checked", self._variables, *check, str(path))
        if (asked := self._asked.get(key)) is not None and _still_there(*asked[1:], path):
            self.held[key] = self.added[key] = (*asked, found)
