"""The lock and the write of a list the check after a call keeps for every session, under the marks folder.

The checks of several sessions run at once. One that writes such a list takes the lock, reads the list again and puts
what it has to say beside what the others wrote; what stays and what goes is its keeper's to say (handed.py,
handed_folders.py, unwalked_folders.py).
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import time
from collections.abc import Iterator
from pathlib import Path

# How long a check waits for another to have written a list. Every call waits for its check, so past this it
# writes without the lock.
LOCK_WAIT_S = 0.2
LOCK_ASK_S = 0.005      # between two tries at a lock another holds


@contextlib.contextmanager
def locked(kept: Path) -> Iterator[None]:
    """One check at a time reads and writes the list at `kept`, for LOCK_WAIT_S at most. The lock is on a file of
    its own, as session_state.py's is: the list is replaced by each write."""
    until = time.monotonic() + LOCK_WAIT_S
    with kept.with_suffix(".lock").open("a") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > until:
                    break
                time.sleep(LOCK_ASK_S)
        yield


def save(kept: Path, value: object) -> None:
    """Put `value` at `kept` as JSON, whole: a reader sees the list before this write or after it."""
    draft = kept.with_name(f"{kept.name}.{os.getpid()}")
    draft.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(draft, kept)
