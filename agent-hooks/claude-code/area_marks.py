"""The marks that tie a call's code to the check after it, and what that check has judged.

Called by area-guard.py before a call (`leave`: this call runs code that may write into these
areas' folders) and by area_after.py after it (`take`: which folders to look at; `judged_before`
and `remember`: each change of a file is judged once per area, by the first session to see it;
`cut_off_told` and `remember_cut_off`: a walk that was cut off is told once to a session for the same
places; `keep_unlooked` and `take_unlooked`: the files a scan that ran out of time did not reach, looked
at first by the session's next marked call in the same area).
A call with no mark is not looked at after it: the check never walks a folder for it.

A mark is one file per call under `<marks folder>/area-writes/marks/`, named by the session and the
call, and is taken (removed) by the check that reads it. A mark of a call that never ran (it was
refused after the mark was left) is removed once it is older than STALE_S.

Beside the folder of this file lie the side files of each conversation. bootstrap-machine.sh runs this file
after a new version of the guard is in place, to remove the old ones of SWEPT_ENDINGS (sweep_side_files).

Both hooks start a process for every tool call, so this file imports little: no `hashlib`, no
`dataclasses`, no `typing` (each is a few milliseconds of every call).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import time
import zlib
from collections import namedtuple
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import escaped_dollars  # noqa: E402
import guard_places  # noqa: E402
import private_files  # noqa: E402

STATE = guard_places.marks_folder() / "area-writes"
# A mark older than this belongs to a call that did not run.
STALE_S = 24 * 3600.0
# What stands for the call of a hook event that carries no id.
UNNAMED_CALL = "unnamed"
# How many files a session's cut-off looks leave for its next call in an area, at most: the newest are kept.
UNLOOKED_KEPT = int(os.environ.get("GUARD_UNLOOKED_KEPT", "20000"))   # the variable lowers it for the tests
# The side files, `<session>.<ending>` in the marks folder, that go once they were not written for SIDE_KEPT_S: a
# conversation that comes back is judged no looser without them. A missing `.ide` has its record read from the
# start again, and a missing `.work` is written again by its next call; until then no other session's look takes
# a file for this one's. The others stay: `.json` is the marks themselves; without `.hand`, `.area` or `.handed`
# a look starts at its own call and misses what changed since the last one; without `.calls` or `.seen` a look may
# take a file of this session for another's and leave it out; and `.orders` holds the blocks of an order that are
# spent.
SWEPT_ENDINGS = (".ide", ".work")
SIDE_KEPT_S = 14 * 24 * 3600.0

#: What to look at after a call, for one area: its name, its folder, the path of the word list its
#: readers are held to (`<area>.txt`), the places in the folder to look at: (path, deep) pairs, a
#: folder looked at in full or only the files in it, and the folders inside it that the session may
#: not read (areas of their own), which are not looked at, and the files the command names as written
#: there, which are held to the list first. The first three are strings.
AreaMark = namedtuple("AreaMark", ["area", "folder", "words", "walks", "skips", "named"], defaults=((),))


def leave(session: str, call: str | None, marks: list[AreaMark]) -> None:
    """Keep that this call may have written into these areas' folders. Nothing is left for no marks."""
    if not marks or os.environ.get(escaped_dollars.AGAIN):       # the first judgement's record stands
        return
    record = _mark_file(session, call)
    try:
        record.parent.mkdir(parents=True, exist_ok=True)
        remove_stale(record.parent)
        record.write_text(json.dumps([{**mark._asdict(), "walks": [[str(path), deep] for path, deep in mark.walks],
                                       "skips": [str(path) for path in mark.skips],
                                       "named": [str(path) for path in mark.named]} for mark in marks]))
    except OSError:
        pass


def take(session: str, call: str | None) -> list[AreaMark]:
    """The marks this call left, removed; an empty list when it left none."""
    marks = left(session, call)
    forget(session, call)
    return marks


def forget(session: str, call: str | None) -> None:
    """Remove the marks this call left."""
    with contextlib.suppress(OSError):
        _mark_file(session, call).unlink(missing_ok=True)


def left(session: str, call: str | None) -> list[AreaMark]:
    """The marks this call left, which stay; an empty list when it left none."""
    try:
        found = json.loads(_mark_file(session, call).read_text())
        return [AreaMark(item["area"], item["folder"], item["words"], [(Path(p), bool(deep)) for p, deep in item["walks"]],
                         tuple(Path(p) for p in item["skips"]), tuple(Path(p) for p in item.get("named", [])))
                for item in found]
    except (OSError, ValueError, TypeError, KeyError):
        return []


def judged_before(area: str, path: Path, changed_ns: int) -> bool:
    """Whether this change of the file was judged for the area already."""
    try:
        return _judged_file(area, path).read_text() == f"{path}\n{changed_ns}\n"
    except OSError:
        return False


def remember(area: str, path: Path, changed_ns: int) -> None:
    """Keep that this change of the file was judged for the area."""
    record = _judged_file(area, path)
    try:
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(f"{path}\n{changed_ns}\n")
    except OSError:
        pass


def cut_off_told(session: str, mark: AreaMark) -> bool:
    """Whether the session was told already that looking at this mark's places was cut off."""
    try:
        return _cut_off_file(session, mark).read_text() == _cut_off_key(session, mark)
    except OSError:
        return False


def remember_cut_off(session: str, mark: AreaMark) -> None:
    """Keep that the session was told that looking at this mark's places was cut off."""
    record = _cut_off_file(session, mark)
    try:
        record.parent.mkdir(parents=True, exist_ok=True)
        remove_stale(record.parent)
        record.write_text(_cut_off_key(session, mark))
    except OSError:
        pass


def keep_unlooked(session: str, area: str, files: list[tuple[Path, int]]) -> None:
    """Keep the files a look in the area did not reach, each with the change time it was found with,
    newest last, for the session's next marked call there. An empty list forgets those kept before."""
    record = _unlooked_file(session, area)
    try:
        if not files:
            record.unlink(missing_ok=True)
            return
        record.parent.mkdir(parents=True, exist_ok=True)
        remove_stale(record.parent)
        # whole or not at all: a commit asks this record while a look writes it
        private_files.write(record, json.dumps([session, area, [[str(path), ns]
                                                                for path, ns in files[-UNLOOKED_KEPT:]]]))
    except OSError:
        pass


def take_unlooked(session: str, area: str) -> dict[Path, int | None]:
    """`unlooked`, removed."""
    found = unlooked(session, area)
    if found:
        _unlooked_file(session, area).unlink(missing_ok=True)
    return found


def unlooked(session: str, area: str) -> dict[Path, int | None]:
    """The files the session's earlier looks in the area did not reach, with the change time each was
    found with (None when kept without one); empty when there are none. They stay kept, for a look that may end
    before it says what it keeps (`keep_unlooked`)."""
    return unlooked_known(session, area) or {}


def unlooked_known(session: str, area: str) -> dict[Path, int | None] | None:
    """`unlooked`, or None where a record is there and does not read: what it holds is then not known."""
    record = _unlooked_file(session, area)
    try:
        kept_session, kept_area, files = json.loads(record.read_text())
        if (kept_session, kept_area) != (session, area):
            return {}
        if all(isinstance(item, str) for item in files):        # kept by a version that kept names alone
            return {Path(item): None for item in files}
        return {Path(path): int(ns) for path, ns in files}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError):
        return None


def note_dropped(session: str, area: str, count: int) -> None:
    """Keep that `count` files put off were one too many to keep (`keep_unlooked`), until the session is told."""
    record = _dropped_file(session, area)
    try:
        record.parent.mkdir(parents=True, exist_ok=True)
        remove_stale(record.parent)
        private_files.write(record, str(dropped(session, area) + count))
    except OSError:
        pass


def dropped(session: str, area: str) -> int:
    """How many files put off were not kept and have not been told."""
    try:
        return int(_dropped_file(session, area).read_text())
    except (OSError, ValueError):
        return 0


def forget_dropped(session: str, area: str) -> None:
    _dropped_file(session, area).unlink(missing_ok=True)


def _dropped_file(session: str, area: str) -> Path:
    return STATE / "unlooked-dropped" / _unlooked_file(session, area).name


def _unlooked_file(session: str, area: str) -> Path:
    """The file that keeps the files not reached; it holds the session and the area too, as a checksum may be shared."""
    return STATE / "unlooked" / f"{zlib.crc32(f'{session}:{area}'.encode()):08x}"


def _cut_off_key(session: str, mark: AreaMark) -> str:
    """The session, the area and the places of the mark, one line each."""
    return "\n".join([session, mark.area, *sorted(f"{path} {deep}" for path, deep in mark.walks)]) + "\n"


def _cut_off_file(session: str, mark: AreaMark) -> Path:
    """The file that keeps that the session was told. It holds the key too, so two keys that share a
    checksum only make the guard tell the other again."""
    return STATE / "cut-off" / f"{zlib.crc32(_cut_off_key(session, mark).encode()):08x}"


def _mark_file(session: str, call: str | None) -> Path:
    """The file of a call's mark, named by the two ids (word characters; any other is replaced)."""
    return STATE / "marks" / re.sub(r"[^\w-]", "_", f"{session}.{call or UNNAMED_CALL}")


def _judged_file(area: str, path: Path) -> Path:
    """The file that keeps the last change judged of a file for an area. It holds the path too, so
    two files that share a checksum only make the guard judge the other again."""
    return STATE / "judged" / f"{zlib.crc32(f'{area}:{path}'.encode()):08x}"


def sweep_side_files(folder: Path) -> int:
    """Remove the side files of SWEPT_ENDINGS in the marks folder last written more than SIDE_KEPT_S ago, and
    return how many went. No folder is nothing to remove; one file that cannot be removed stays."""
    limit = time.time() - SIDE_KEPT_S
    try:
        entries = list(os.scandir(folder))
    except FileNotFoundError:
        return 0
    removed = 0
    for entry in entries:
        if not entry.name.endswith(SWEPT_ENDINGS):
            continue
        try:
            if entry.is_file(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_mtime < limit:
                os.unlink(entry.path)
                removed += 1
        except OSError:
            pass
    return removed


def remove_stale(folder: Path) -> None:
    """Remove the records in the folder that are older than STALE_S: those of calls that did not run."""
    limit = time.time() - STALE_S
    for record in folder.iterdir():
        try:
            if record.stat().st_mtime < limit:
                record.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    print(f"side files of old conversations swept: {sweep_side_files(guard_places.marks_folder())}")
