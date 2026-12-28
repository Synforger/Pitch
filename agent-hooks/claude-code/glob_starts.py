"""Which folders a glob that matches more files than are looked at reads under, for the entry guard (`area-guard.py`,
globs_past_looking): the folders its names match one level after another, not all that lies under the folder before
its first glob character (`~` for `~/.claude*/projects/*/*.jsonl`).

The names are followed on the disk down to the last one, a hidden name, one of another case and any number of letters
for a `?` counted as matched, so that no shell and no `glob` of Python matches more. What a matched symlink leads to
is given besides, as a file read through it lies under none of the folders. A glob that cannot be followed so (a name
that is neither PLAIN_NAME nor STARRED_NAME, `..`, `**`), or whose way holds more than is looked through, has no
answer here, and the caller takes the folder before its first glob character.
"""

from __future__ import annotations

import fnmatch
import functools
import os
import re

#: The most folders given for one glob, and the most links of its way: the caller looks for areas under each.
FOLDERS_GIVEN = 64
#: The most folder entries looked through for one glob.
ENTRIES_LOOKED_AT = 20_000
GLOB_CHARACTER = re.compile(r"[*?\[]")
#: A name with a star or a question mark that every shell and Python read alike.
STARRED_NAME = re.compile(r"[A-Za-z0-9_.\-+@%,=: *?]+")
#: A name spelled out: none of the characters a shell may read as part of a pattern or an expansion.
PLAIN_NAME = re.compile(r"[^\[\](){}|^~#\\$<>!'\"`*?]+")


class _Untold(Exception):
    """The way of the glob holds more than is looked through."""


@functools.lru_cache(maxsize=None)
def starts(pattern: str) -> tuple[str, ...] | None:
    """The folders and link targets every file the absolute glob `pattern` matches lies under (or is), or None
    when they cannot be told."""
    names = pattern.split("/")
    first = next((at for at, name in enumerate(names) if GLOB_CHARACTER.search(name)), None)
    if first is None or not pattern.startswith("/"):
        return None
    rest = [name for name in names[first:] if name not in ("", ".")]
    if not all(_followable(name) for name in rest):
        return None
    try:
        return _followed("/".join(names[:first]) or "/", rest)
    except (OSError, _Untold):
        return None


def _followable(name: str) -> bool:
    if name == ".." or "**" in name:
        return False
    return bool(PLAIN_NAME.fullmatch(name) or STARRED_NAME.fullmatch(name))


def _followed(front: str, names: list[str]) -> tuple[str, ...] | None:
    """What `names`, matched one after another from the folder `front`, lead through."""
    folders = given = [front]
    links: list[str] = []
    left = ENTRIES_LOOKED_AT
    for at, name in enumerate(names):
        is_last = at == len(names) - 1
        below: list[str] = []
        for folder in folders:
            paths, looked = _matches(folder, name, left)
            left -= looked
            links += [os.path.realpath(path) for path in paths if os.path.islink(path)]
            if not is_last:
                below += [path for path in paths if os.path.isdir(path)]
        if len(links) > FOLDERS_GIVEN:
            return None
        if not is_last:
            folders = below
            given = folders if len(folders) <= FOLDERS_GIVEN else given
    return tuple(dict.fromkeys([*given, *links])) if folders else None


def _matches(folder: str, name: str, left: int) -> tuple[list[str], int]:
    """The paths in `folder` that `name` matches, and how many entries were looked at to find them."""
    if left < 1:
        raise _Untold
    if not GLOB_CHARACTER.search(name):
        path = os.path.join(folder, name)
        return ([path] if os.path.lexists(path) else []), 1
    # A letter the disk keeps as two (a letter and its mark) is one to the `?` of a shell and two to fnmatch.
    lowered = name.lower().replace("?", "*")
    found: list[str] = []
    looked = 0
    with os.scandir(folder) as entries:
        for entry in entries:
            looked += 1
            if looked > left:
                raise _Untold
            if fnmatch.fnmatchcase(entry.name.lower(), lowered):
                found.append(entry.path)
    return found, looked
