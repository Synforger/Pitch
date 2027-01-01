"""Which files of installed packages a look after a call looks for no key in. Called by hand_after.py; the other
checks of a look read those files, and every way out looks through them for keys.

A package manager unpacks thousands of published files, which hold example keys, pins of public keys and names that
read as keys, and the command that runs it names none of them; gitleaks' own rules pass the folder over by its name.
So a file in that folder is passed over, unless the call that changed it named a place in the folder or wrote to a
destination that could not be read, or a call of the session named the file's place there.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from pathlib import Path

import area_marks
from path_forms import holds

#: The folder passed over: the one of handed_contents.FETCHED_FOLDERS that gitleaks' own rules pass over by its name.
PASSED_OVER = "node_modules"


def keep_named(session: str, places: Iterable[Path], since: float, until: float, *, unread: bool) -> None:
    """Keep that a call that ran from `since` to `until` wrote at `places`, where one of them lies in the folder
    passed over, or with `unread`, at a destination that could not be read. Nothing is kept of any other call."""
    # A part that only holds the name counts too: a path the guard read with a backslash kept ahead of it is still one
    # into the folder. So does whatever case it is spelled in, which a file system without case takes for the same.
    named = [str(place) for place in places if any(PASSED_OVER in part.lower() for part in place.parts)]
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
    installed = {path: moment for path, moment in files.items() if PASSED_OVER in path.parts[:-1]}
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


def _record(session: str) -> Path:
    return area_marks.STATE / "named-installed" / re.sub(r"[^\w-]", "_", session)
