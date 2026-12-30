"""Which files are of a browser's own profile: a folder a Chromium browser made for itself and writes on its own.

Used by hand_after.py. A new, empty profile already holds values that read as keys (the public keys of its own
extensions, random salts, a checksum for each setting), a dozen in two files, and more with each version.
"""

from __future__ import annotations

import functools
from pathlib import Path

# What the browser puts at the top of the folder it is given, before it writes the first profile below it.
TOP_FILES = ("Local State", "Last Version")


def in_profile(path: Path, repository: Path | None) -> bool:
    """Whether the file lies in a profile (`Default/` and the like) below such a folder. The top folder's own files
    are in none, and neither is a file of a repository that is itself the top folder or stands below it."""
    for folder in path.parents:
        if folder == repository:
            return False
        if folder != path.parent and _is_top(folder):
            return True
    return False


@functools.lru_cache(maxsize=None)
def _is_top(folder: Path) -> bool:
    return all((folder / name).is_file() for name in TOP_FILES)
