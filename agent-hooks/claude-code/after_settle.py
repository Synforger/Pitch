"""Finish the looks a call depends on before it runs (area-guard.py calls `before`), and those a commit depends on
before it is made (left_outside.py calls `before_commit` for the hook of git).

A look after a call is made apart from the tab (after_queue.py), so a later call may run before it. Three kinds of
call must not:

- any call but a reading tool, while the check in front of an earlier call of the session is still under way: that
  check may yet mark the session
- one that takes something out of this machine or hands it on (a send, a commit, a push)
- one that reads a file a look may be about to list as left outside (left_outside.py)

Such a call waits for them, WAIT_S at most, and then makes the looks left itself, BEFORE_S in all at most. Where that
is not enough it is refused, to be run again; the sheets stay, and a worker goes on with them.

A look matters to a send when it is of this session, and to a send or a read when it is of another session, stands
where the call reads or sends from, and was made with an area the caller has not read: only such a look can list a file
that this session is refused. A session's own looks never change what its own reads get, as its areas only grow. A
read of one file by another session's look matters only where the file changed since that call began, which is all
such a look lists. A read of a folder waits BRIEF_S for such a look and then passes: it read what was there before
the look, as it would have before that call's own check had ended.

A commit is waited for in git's own hook as well, since the words of a call do not always show one (`make`, a script
that is run). There only the looks count that may list a file the commit holds, of whichever session.

A sheet of what an earlier look did not reach (after_queue.py) waits behind all others and holds no call for being of
its session. A call depends on the files of it that it takes: for a send, those in a place it reads, stands in or
names, or in the repository of one, and all of them where code that sends opens a file the words do not name; for a
commit, those it commits; for another session's read of a file, that file. Those are taken out into a sheet looked at
like any call's, and waited for.

A send that finds something to act on, in a look just made or one made before and not yet told, is stopped once and
told it.
"""

from __future__ import annotations

import functools
import os
import time
from collections.abc import Callable
from pathlib import Path

import after_queue
import guard_places
import session_state
from path_forms import holds

WAIT_S = float(os.environ.get("GUARD_LOOK_WAIT_S", "4"))
#: The longest a call is held before it runs, waiting and looking together.
BEFORE_S = float(os.environ.get("GUARD_LOOK_BEFORE_S", "10"))
#: How long a read of a folder waits for another session's look.
BRIEF_S = 1.0
STEP_S = 0.05
UNFINISHED = ("area-guard: what an earlier call of yours or of another tab left is still being looked at, so this "
              "call is not run yet. Run it again in a little while.")
UNFINISHED_COMMIT = ("[pre-commit] what an earlier call left in this repository is still being looked at, so this "
                     "commit is not made yet. Run it again in a little while.")
STOPPED = ("area-guard: what your earlier calls left was looked at before this call takes anything out, and there is "
           "something to act on. Nothing of this call ran. Act on it, then run the call again.")


def before(session: str, *, reading: bool, takes_out: Callable[[], bool], places: Callable[[], list[Path]],
           marks: set[str], unnamed: Callable[[], bool] = lambda: False) -> tuple[str | None, bool]:
    """(why this call is not to run yet, or None; whether it waited, so that the session's marks may have grown
    since they were read). `reading`: the call is a reading tool's; `takes_out`: whether it sends, commits, pushes
    or hands on; `places`: what it reads, and for a send where it stands; `marks`: the areas this session has read.
    `unnamed`: whether code that sends opens a file the words do not name, asked only where files of the session
    wait behind all others. All but `session` and `reading` are asked only when a look or a finding waits."""
    if not after_queue.any_waiting():
        return None, False
    end = time.monotonic() + BEFORE_S
    waited = False
    if not reading and (front := _in_front(session)):
        waited = True
        if wait(front, end):
            return UNFINISHED, waited
    sheets = after_queue.waiting_sheets()
    # a finding left for another conversation costs this call no reading of what it sends
    if not sheets:
        import after_found   # loaded where it is used: most calls find nothing left
        if not after_found.any_for(session):
            return None, waited
    sends = takes_out()
    where = places()
    unnamed = functools.cache(unnamed)
    first = min(time.monotonic() + WAIT_S, end)
    looked = False
    # asked again once those are made: the check in front of a call, waited for, puts its sheet as it ends, and a
    # look leaves what it did not reach as a sheet of its own
    while True:
        wanted, brief, behind = _matter(sheets, session, where, sends=sends, unnamed=unnamed, marks=marks)
        if brief:
            waited = True
            wait(list(brief), min(time.monotonic() + BRIEF_S, end))
        if not wanted and not behind:
            break
        waited = True
        if looked and time.monotonic() >= end or not _finish(wanted | _brought(behind, end), first, end):
            return UNFINISHED, waited
        looked = True
        sheets = after_queue.waiting_sheets()
    if not sends:
        return None, waited
    import after_found
    with after_found.telling(session, only_refused=True) as (refused, notes):
        if not refused:
            return None, waited
        return "\n\n".join([STOPPED, *refused, *notes]), waited


def before_commit(paths: list[Path], root: Path) -> str | None:
    """Why a commit of these files of the repository at `root` is not to be made yet, or None. It waits for each look
    that may list one of them as left outside: one made with an area read, that stands where the file is, of a call
    since whose start the file changed or a folder that holds it was moved in; or one of a file an earlier look did
    not reach."""
    sheets = after_queue.waiting_sheets()
    paths = [path for path in paths if not guard_places.in_own_folder(path)] if sheets else []
    end = None
    while True:
        wanted, behind = {}, {}
        for name, sheet in sheets:
            if not (hand := sheet.get("hand")) or not _read_inside(sheet):
                continue
            if after_queue.named_files(sheet):
                if not (taken := _taken_by(sheet, paths, [])):
                    continue
                if after_queue.is_rest(name):
                    behind[name] = taken
                else:
                    wanted[name] = sheet
            elif any(_changed_in(path, root, hand["since"]) and any(_meet(at, path) for at in _stands(hand))
                     for path in paths):
                wanted[name] = sheet
        if not wanted and not behind:
            return None
        if end is None:
            now = time.monotonic()
            first, end = min(now + WAIT_S, now + BEFORE_S), now + BEFORE_S
        elif time.monotonic() >= end:
            return UNFINISHED_COMMIT
        # git tells its hook the index and the folder of this commit; a look reads other repositories too
        told = {name: os.environ.pop(name) for name in list(os.environ) if name.startswith("GIT_")}
        try:
            if not _finish(wanted | _brought(behind, end), first, end):
                return UNFINISHED_COMMIT
        finally:
            os.environ.update(told)
        sheets = after_queue.waiting_sheets()


def _read_inside(sheet: dict) -> set[str]:
    """The areas a look of the sheet is made with: those read by its call, and, for what an earlier look did not
    reach, those the session has read since."""
    marks = set(sheet["hand"]["marks"]) | set(sheet["marks"])
    if after_queue.named_files(sheet):
        marks |= set(session_state.load(guard_places.marks_folder(), sheet["session"])["areas"])
    return marks


def _taken_by(sheet: dict, paths: list[Path], places: list[Path]) -> set[str]:
    """The files a sheet names that are one of `paths`, or that lie in one of `places` or in the repository of one."""
    exact = {str(path).casefold() for path in paths}
    roots = [*places, *(top for place in places if (top := _repository(place)) is not None)]
    return {path for path, *_ in after_queue.named_files(sheet)
            if path.casefold() in exact or any(holds(root, Path(path)) for root in roots)}


def _repository(path: Path) -> Path | None:
    return next((folder for folder in (path, *path.parents) if (folder / ".git").exists()), None)


def _brought(behind: dict[str, set[str]], end: float) -> dict[str, dict]:
    """The files a call waits for, taken out of the sheets that wait behind all others into sheets looked at like
    any call's. One a worker is looking at is waited for until `end`; what it did not reach is in a sheet of its own
    then, which the next asking finds."""
    brought = {}
    for name, paths in behind.items():
        while (forward := after_queue.bring_forward(name, paths)) is None and after_queue.is_waiting(name) \
                and time.monotonic() < end:
            time.sleep(STEP_S)
        brought |= forward or {}
    return brought


def _changed_in(path: Path, root: Path, since: float) -> bool:
    """Whether the file, or a folder of `root` that holds it, changed since then: a folder moved in whole leaves the
    times of its files as they were."""
    return any(_changed_since(each, since) for each in (path, *(at for at in path.parents if root in at.parents)))


def _in_front(session: str) -> list[str]:
    """The checks in front of earlier calls of the session that are still under way."""
    return [name for name, sheet in after_queue.waiting_sheets()
            if sheet.get("front") and sheet.get("session") == session]


def _matter(sheets: list[tuple[str, dict]], session: str, places: list[Path], *, sends: bool,
            unnamed: Callable[[], bool],
            marks: set[str]) -> tuple[dict[str, dict], dict[str, dict], dict[str, set[str]]]:
    """(the waiting sheets this call depends on, by name; those it only waits a moment for; of the sheets that wait
    behind all others, the files it depends on, by the sheet's name)."""
    wanted, brief, behind = {}, {}, {}
    for name, sheet in sheets:
        if after_queue.named_files(sheet):
            if sheet.get("session") == session:
                if sends and unnamed():
                    taken = {path for path, *_ in after_queue.named_files(sheet)}
                else:
                    taken = _taken_by(sheet, [], places) if sends else set()
            elif _read_inside(sheet) <= marks:
                taken = set()
            else:
                taken = _taken_by(sheet, [], places if sends else [at for at in places if not at.is_dir()])
            if taken and after_queue.is_rest(name):
                behind[name] = taken
            elif taken:
                wanted[name] = sheet
            continue
        if sheet.get("session") == session:
            if sends:
                wanted[name] = sheet
            continue
        hand = sheet.get("hand")
        if not hand or set(hand["marks"]) | set(sheet["marks"]) <= marks:
            continue
        stands = _stands(hand)
        met = [place for place in places if any(_meet(at, place) for at in stands)]
        if sends:
            if met:
                wanted[name] = sheet
        elif any(not place.is_dir() and _changed_since(place, hand["since"]) for place in met):
            wanted[name] = sheet
        elif any(place.is_dir() for place in met):
            brief[name] = sheet
    return wanted, brief, behind


def _stands(hand: dict) -> list[Path]:
    """The places a look looks at."""
    return [Path(at) for at in [*(place for place, _, _ in hand["places"]),
                                *(place for place, _ in hand["running_on"]),
                                *(folder for folder, _ in hand["broad"])]]


def _changed_since(path: Path, since: float) -> bool:
    try:
        return path.stat().st_ctime >= since
    except OSError:
        return False


def _meet(one: Path, other: Path) -> bool:
    """Whether one of two resolved places holds the other."""
    return one == other or one in other.parents or other in one.parents


def wait_for_session(session: str) -> None:
    """Wait WAIT_S at most for every look of the session, those put while waiting among them; not for the sheets
    that wait behind all others, which may take long."""
    until = time.monotonic() + WAIT_S
    while (own := [name for name, sheet in after_queue.waiting_sheets()
                   if sheet.get("session") == session and not after_queue.is_rest(name)]) \
            and time.monotonic() < until:
        after_queue.ensure_worker()
        wait(own, until)


def wait(names: list[str], until: float) -> list[str]:
    """Wait until `until` (of time.monotonic) at most for the looks of these sheets; the names of those not made
    by then."""
    left = [name for name in names if after_queue.is_waiting(name)]
    while left and time.monotonic() < until:
        time.sleep(STEP_S)
        left = [name for name in left if after_queue.is_waiting(name)]
    return left


def _finish(wanted: dict[str, dict], first: float, end: float) -> bool:
    """Wait for the looks of these sheets until `first`; make those left then here, until `end`. Whether all are
    made. A sheet whose look did not get through here stays for a worker: that it was cut off here says nothing
    against it."""
    for variables in {after_queue.key(sheet["env"]): sheet["env"] for sheet in wanted.values()}.values():
        after_queue.ensure_worker(variables)
    if not (left := wait(list(wanted), first)):
        return True
    import after_worker
    made = True
    for name in left:
        room = end - time.monotonic()
        # the check in front of a call has nothing here to look at, and is only waited for
        if wanted[name].get("front"):
            made = not wait([name], end) and made
            continue
        if room <= 0:
            return False
        opened = after_queue.claim(name)
        try:
            if opened is None and not after_queue.is_waiting(name):
                continue
            # one a worker holds is looked at here as well: what was told once is not told again
            done = after_worker.look_apart(wanted[name], wide=False, limit_s=room * 0.7, hard_s=room) \
                == after_worker.DONE
            if opened is not None:
                if done:
                    after_queue.done(name)
                else:
                    after_queue.put_again(name, wanted[name])
                    after_queue.ensure_worker(wanted[name]["env"])
            made = done and made
        finally:
            if opened is not None:
                os.close(opened)
    return made
