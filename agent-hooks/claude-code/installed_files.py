"""Which files of installed packages a look after a call looks for no key in. Called by hand_after.py; the other
checks of a look read those files, and every way out looks through them for keys.

A package manager unpacks thousands of published files, which hold example keys, pins of public keys and names that
read as keys, and the command that runs it names none of them; gitleaks' own rules pass node_modules over by its
name, and Python's installed packages too. So a file in node_modules, or in what uv unpacked into its cache, is passed
over, unless the call that changed it named a place in such a folder or wrote to a destination that could not be read,
or a call of the session named the file's place there. What uv builds from a folder of the machine is unpacked there
as well; the files it was built from are looked through where they are.
"""

from __future__ import annotations

import functools
import json
import os
import re
from collections.abc import Callable, Iterable
from pathlib import Path

import area_marks
from path_forms import holds

#: The folder passed over by its name: the one of handed_contents.FETCHED_FOLDERS that gitleaks' own rules pass over
#: so.
PASSED_OVER = "node_modules"
#: The folder of a uv cache that holds what it unpacked, whatever the number of its layout, and the file that marks a
#: folder as a cache. The name alone says nothing: it is passed over only right below a folder with the mark.
UV_UNPACKED = re.compile(r"archive-v\d+")
CACHE_MARK = "CACHEDIR.TAG"


def keep_named(session: str, places: Iterable[Path], since: float, until: float, *, unread: bool) -> None:
    """Keep that a call that ran from `since` to `until` wrote at `places`, where one of them lies in a folder
    passed over, or with `unread`, at a destination that could not be read. Nothing is kept of any other call."""
    # A part that only holds the name counts too: a path the guard read with a backslash kept ahead of it is still one
    # into the folder. So does whatever case it is spelled in, which a file system without case takes for the same.
    named = [str(place) for place in places
             if any(PASSED_OVER in part or UV_UNPACKED.search(part) for part in map(str.lower, place.parts))]
    if not named and not unread:
        return
    record = _record(session)
    record.parent.mkdir(parents=True, exist_ok=True)
    area_marks.remove_stale(record.parent)
    # added at the end: calls of one session may return together
    with record.open("a") as kept:
        kept.write(json.dumps([since, until, named]) + "\n")


def passed_over(session: str, files: dict[Path, float]) -> set[Path]:
    """Those of the files, each with when it changed, that no key is looked for in. None where what was kept of the
    session's calls cannot be read."""
    marked = functools.cache(lambda folder: os.path.isfile(os.path.join(folder, CACHE_MARK)))
    installed = {path: moment for path, moment in files.items() if _unpacked(path, marked)}
    if not installed:
        return set()
    try:
        lines = _record(session).read_text().splitlines()
    except FileNotFoundError:
        return set(installed)
    except OSError:
        return set()
    try:
        calls = [(float(since), float(until), [Path(place) for place in named])
                 for since, until, named in map(json.loads, lines)]
    except (ValueError, TypeError):
        return set()
    return {path for path, moment in installed.items()
            if not any(since <= moment <= until or any(holds(place, path) for place in named)
                       for since, until, named in calls)}


def _unpacked(path: Path, marked: Callable[[str], bool]) -> bool:
    """Whether a package manager unpacked the file: it lies below node_modules, or below what uv unpacked in a
    folder that `marked` says is a cache."""
    folders = path.parts[:-1]
    return PASSED_OVER in folders or any(
        UV_UNPACKED.fullmatch(name) and marked(os.path.join(*folders[:at])) for at, name in enumerate(folders) if at)


def _record(session: str) -> Path:
    return area_marks.STATE / "named-installed" / re.sub(r"[^\w-]", "_", session)
