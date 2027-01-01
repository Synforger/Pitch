"""What a walk of the look after a call did not get to within its time, kept for the session's later looks to go on
from (hand_after.py). A walk is ended by its time, and what it had not reached would else never be looked at.

One file for each session (`<marks folder>/walk-rests/<checksum>`); it holds the session too, as a checksum may be
shared. Walks of one folder are kept as one, so what is kept is never more than what the folder holds.
"""

from __future__ import annotations

import json
import sys
import zlib
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import after_queue  # noqa: E402
import area_marks  # noqa: E402
import guard_places  # noqa: E402
import private_files  # noqa: E402

FOLDER = guard_places.marks_folder() / "walk-rests"
#: The most files and folders kept for one session; a walk that would take it past this is named and let go.
KEPT_ENTRIES = 50_000

#: (path, when the folder it came in was moved into place, or None)
Entry = tuple[str, float | None]
#: (since, until) of a call whose walk was cut off: what changed then is still to be looked at.
Span = tuple[float, float]


class Rest(NamedTuple):
    folder: str                 # the folder the walk was of
    deep: bool                  # whether all below it
    named: bool                 # whether the guard named it: a file found in it carries its name
    spans: list[Span]           # what changed in one of these is still to be looked at
    files: list[Entry]          # listed and not looked at
    folders: list[Entry]        # not listed yet

    @property
    def since(self) -> float:
        return min(since for since, _ in self.spans)

    def covers(self, moment: float) -> bool:
        return any(since <= moment <= until for since, until in self.spans)

    def size(self) -> int:
        return len(self.files) + len(self.folders)


def load(session: str) -> list[Rest]:
    """What the session's earlier walks left; empty where there is nothing."""
    return load_known(session) or []


def load_known(session: str) -> list[Rest] | None:
    """`load`, or None where a record is there and does not read: what was left is then not known."""
    try:
        kept_session, rests = json.loads(_record(session).read_text(encoding="utf-8"))
        if kept_session != session:
            return []
        return [Rest(folder, deep, named, [(float(since), float(until)) for since, until in spans],
                     [(path, moved) for path, moved in files], [(path, moved) for path, moved in folders])
                for folder, deep, named, spans, files, folders in rests]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError):
        return None


def kept(session: str) -> bool:
    """Whether something is left for a later look of the session, told without reading it."""
    return _record(session).is_file()


def merged(rests: list[Rest]) -> list[Rest]:
    """The rests with those of one folder, walked alike, made one: what either left, over the spans of both."""
    by_walk: dict[tuple[str, bool], Rest] = {}
    for rest in rests:
        if (other := by_walk.get((rest.folder, rest.deep))) is not None:
            rest = Rest(rest.folder, rest.deep, rest.named or other.named, sorted({*other.spans, *rest.spans}),
                        list(dict([*other.files, *rest.files]).items()),
                        list(dict([*other.folders, *rest.folders]).items()))
        by_walk[rest.folder, rest.deep] = rest
    return list(by_walk.values())


def within_bounds(rests: list[Rest]) -> tuple[list[Rest], list[str]]:
    """(the rests that are kept, the folders of those that are one too many to keep)."""
    keeping, dropped, size = [], [], 0
    for rest in rests:
        if size + rest.size() > KEPT_ENTRIES:
            dropped.append(rest.folder)
        else:
            keeping.append(rest)
            size += rest.size()
    return keeping, dropped


def save(session: str, rests: list[Rest], received: list[Rest] | None = None) -> None:
    """Keep these, in place of what was kept for the session; nothing forgets it. With `received`, what a look was
    given as it began, they take the place of that alone: what another look of the session kept since stays beside
    them."""
    record = _record(session)
    with after_queue.deciding(session, anyway=True):
        if received is not None:
            rests = merged([*(rest for rest in load(session) if rest not in received), *rests])
        try:
            if not rests:
                record.unlink(missing_ok=True)
                return
            record.parent.mkdir(parents=True, exist_ok=True)
            area_marks.remove_stale(record.parent)
            private_files.write(record, json.dumps([session, rests]))
        except OSError:
            pass


def _record(session: str) -> Path:
    return FOLDER / f"{zlib.crc32(session.encode()):08x}"
