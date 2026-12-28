"""Copy a folder as clones of its files, which share their blocks (clonefile(2), macOS), never as a full copy.

Used by new_stops_cache.py. `cp -c` is not used: where it cannot clone it copies the whole file and says nothing.
"""
from __future__ import annotations

import ctypes
import errno
import os
import shutil
from pathlib import Path

LIBC = ctypes.CDLL(None, use_errno=True)


class CloneError(Exception):
    """A folder that cannot be copied as clones; the message says why and names no file."""


def clone_file(source: str, target: str) -> None:
    """Make `target` a clone of the file `source`. A source gone since it was listed is left out."""
    clone = getattr(LIBC, "clonefile", None)
    if clone is None:
        raise CloneError("this system has no clonefile(2)")
    if clone(os.fsencode(source), os.fsencode(target), 0) == 0:
        return
    number = ctypes.get_errno()
    if number != errno.ENOENT or os.path.lexists(source):
        raise CloneError(os.strerror(number))


def clone_tree(source: Path, target: Path) -> None:
    """Make `target` the folder `source` with every file of it cloned, and its links as they are."""
    try:
        shutil.copytree(source, target, symlinks=True, copy_function=clone_file)
    except (shutil.Error, OSError):
        raise CloneError("a folder or a link of it could not be made") from None
