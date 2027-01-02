"""Finish the looks a call depends on before it runs (area-guard.py calls `before`), and those a commit depends on
before it is made (left_outside.py calls `before_commit` for the hook of git).

A look after a call is made apart from the tab (after_queue.py), so a later call may run before it. Three kinds of
call must not:

- any call but a reading tool, while the check in front of an earlier call of the session is still under way: that
  check may yet mark the session
- one that takes something out of this machine or hands it on (a send, a commit, a push)
- one that reads a file a look may be about to list as left outside (left_outside.py)

Such a call waits for them, WAIT_S at most, and then makes the looks left itself, BEFORE_S in all at most. Where that
is not enough it is refused, to be run again; the sheets stay, and a worker goes on with them. What a refused call
waited for is kept (refused_waits.py).

A look matters to a send when it is of this session, and to a send or a read when it is of another session, stands
where the call reads or sends from, and was made with an area the caller has not read: only such a look can list a file
that this session is refused. A session's own looks never change what its own reads get, as its
areas only grow. A read of one file by another session's look matters only where the file changed since that call
began, which is all such a look lists. A read of a folder waits BRIEF_S for such a look and then passes: it read what
was there before the look, as it would have before that call's own check had ended.

Where a call takes something out only by a commit or by `tabs` commands, and its words tell every file that may
carry, only the looks count that may list one of those files: a call that carries no file waits for none, as a search
or a fetch on the web, whose words are all in the call.

A `tabs` send does not wait for a look of its own session where the files it carries, checked before the call by the
checks of a look, are held for nothing (carried_check.py): what the look finds in other files is told after.

A commit is waited for in git's own hook as well, as the words of a call do not always show one (`make`, a script that
is run): there only the looks count that may list a file the commit holds, of whichever session.

A send that finds something to act on, in a look just made or one made before and not yet told, is stopped once and
told it.

Reading what a call sends and where it stands can cost seconds, so it is not read where the sheets alone show that the
call waits for none of them and no finding is left for the conversation.
"""

from __future__ import annotations

import functools
import os
import time
from collections.abc import Callable
from pathlib import Path

import after_queue
import guard_places

WAIT_S = float(os.environ.get("GUARD_LOOK_WAIT_S", "4"))
#: The longest a call is held before it runs, waiting and looking together.
BEFORE_S = float(os.environ.get("GUARD_LOOK_BEFORE_S", "10"))
#: How long the check of the files a send carries may take (carried_check.py).
CARRIED_S = float(os.environ.get("GUARD_LOOK_CARRIED_S", "4"))
#: How long a read of a folder waits for another session's look.
BRIEF_S = 1.0
STEP_S = 0.05
#: How often what a call waits for is asked again, for the sheets put while it waited.
ROUNDS = 4
UNFINISHED = ("area-guard: what an earlier call of yours or of another tab left is still being looked at, so this "
              "call is not run yet. Run it again in a little while.")
UNFINISHED_COMMIT = ("[pre-commit] what an earlier call left in this repository is still being looked at, so this "
                     "commit is not made yet. Run it again in a little while.")
STOPPED = ("area-guard: what your earlier calls left was looked at before this call takes anything out, and there is "
           "something to act on. Nothing of this call ran. Act on it, then run the call again.")


def before(session: str, *, reading: bool, takes_out: Callable[[], bool], places: Callable[[], list[Path]],
           carried: Callable[[], list[Path] | None], marks: set[str],
           clear: Callable[[list[Path], list[dict], float], bool]) -> tuple[str | None, bool]:
    """(why this call is not to run yet, or None; whether it waited, so that the session's marks may have grown
    since they were read). `reading`: the call is a reading tool's; `takes_out`: whether it sends, commits, pushes
    or hands on; `places`: what it reads, and for a send where it stands; `carried`: the files a call may carry where
    its words tell them all, else None; `marks`: the areas this session has read. The callables are asked only when a
    look of the session, a look of another that may be waited for, or a finding waits, and `places` only for the
    look of another. `clear` says whether the carried files, checked here and now, are held for nothing
    (carried_check.py): the session's own looks are then not waited for."""
    if not after_queue.any_waiting():
        return None, False
    end = time.monotonic() + BEFORE_S
    waited = False
    if not reading and (front := _in_front(session)):
        waited = True
        _take_up_lost(session)
        if left := wait(front, end):
            return _refused(session, {name: sheet for name, sheet in after_queue.waiting_sheets() if name in left})
    sheets = after_queue.waiting_sheets()
    carried, places = functools.cache(carried), functools.cache(places)
    # a look this call waits for none of, and a finding left for another conversation, cost it no reading of its line
    if _none_waited_for(sheets, session, carried, marks=marks):
        import after_found   # loaded where it is used: most calls find nothing left
        if not after_found.any_for(session):
            return None, waited
    sends = takes_out()
    files = carried() if sends else None
    # read before the wait is counted, so that the reading takes none of it
    if files is None and any(sheet.get("session") != session and not _holds_nothing(sheet, marks) for _, sheet in sheets):
        places()
    first = min(time.monotonic() + WAIT_S, end)
    # by the names of the session's own sheets that may list a carried file, what `clear` said of them
    cleared: dict[frozenset[str], bool] = {}
    # asked again once those are made: the check in front of a call, waited for, puts its sheet as it ends
    for _ in range(ROUNDS):
        if files is None:
            wanted, brief = _matter(sheets, session, places, sends=sends, marks=marks)
        else:
            wanted, brief = _may_list(sheets, files, session=session), {}
            if own := {name: sheet for name, sheet in wanted.items() if sheet.get("session") == session}:
                if (names := frozenset(own)) not in cleared:
                    waited = True
                    cleared[names] = clear(files, list(own.values()), min(time.monotonic() + CARRIED_S, end))
                if cleared[names]:
                    after_queue.ensure_worker(next(iter(own.values()))["env"])
                    wanted = {name: sheet for name, sheet in wanted.items() if name not in own}
        if brief:
            waited = True
            wait(list(brief), min(time.monotonic() + BRIEF_S, end))
        if not wanted:
            break
        waited = True
        if not _finish(wanted, first, end):
            return _refused(session, wanted)
        sheets = after_queue.waiting_sheets()
    else:
        return _refused(session, wanted)
    if not sends:
        return None, waited
    import after_found
    with after_found.telling(session, only_refused=True) as (refused, notes):
        if not refused:
            return None, waited
        return "\n\n".join([STOPPED, *refused, *notes]), waited


def _refused(session: str, wanted: dict[str, dict]) -> tuple[str, bool]:
    """What `before` answers a call that is not to run yet, once what it waited for is kept: the sheets of `wanted`
    still waiting."""
    import refused_waits   # loaded where it is used: a call is seldom refused
    waiting = {name: sheet for name, sheet in wanted.items() if after_queue.is_waiting(name)}
    refused_waits.keep(session, waiting or wanted)
    return UNFINISHED, True


def before_commit(paths: list[Path], root: Path) -> str | None:
    """Why a commit of these files of the repository at `root` is not to be made yet, or None. It waits for each look
    that may list one of them as left outside (_may_list)."""
    if not (wanted := _may_list(after_queue.waiting_sheets(), paths, root=root)):
        return None
    # git tells its hook the index and the folder of this commit; a look reads other repositories too
    told = {name: os.environ.pop(name) for name in list(os.environ) if name.startswith("GIT_")}
    try:
        now = time.monotonic()
        made, end = False, now + BEFORE_S
        # asked again once those are made: a sheet that was done for another to go on has left that one to wait for
        for _ in range(ROUNDS):
            if not _finish(wanted, min(now + WAIT_S, end), end):
                break
            if not (wanted := _may_list(after_queue.waiting_sheets(), paths, root=root)):
                made = True
                break
    finally:
        os.environ.update(told)
    return None if made else UNFINISHED_COMMIT


def _may_list(sheets: list[tuple[str, dict]], paths: list[Path], *, root: Path | None = None,
              session: str | None = None) -> dict[str, dict]:
    """The waiting sheets, by name, whose look may list one of these files as left outside: one made with an area
    read, that stands where the file is, of a call since whose start the file changed or a folder that holds it was
    moved in. A look of `session` counts without an area too: what it finds in the file stops that session's send.
    `root`: the repository of the files, where the caller knows it."""
    paths = [path for path in paths if not guard_places.in_own_folder(path)] if sheets else []
    return {name: sheet for name, sheet in sheets
            if sheet.get("hand")
            and (_marks_of(sheet) != set() or (session is not None and sheet.get("session") == session))
            and _lists(sheet, paths, root)}


def _marks_of(sheet: dict) -> set[str] | None:
    """The areas a look of the sheet is made with: those of its call and, for a sheet that goes on, which looks at
    what later calls left too, those its session has read by now. None where that cannot be read."""
    marks = set(sheet["hand"]["marks"]) | set(sheet["marks"])
    if sheet["hand"].get("goes_on"):
        import session_state   # loaded where it is used: only a sheet that goes on asks
        if (held := session_state.areas_now(guard_places.marks_folder(), sheet["session"])) is None:
            return None
        marks |= set(held)
    return marks


def _lists(sheet: dict, paths: list[Path], root: Path | None) -> bool:
    """Whether the look of a sheet may list one of these files: one that stands where the file is, of a call since
    whose start it changed. A sheet that goes on with what earlier looks left may list a file those put off, and one
    below a folder a walk of the session left; while such a walk is left it is held to where it stands as well."""
    hand = sheet["hand"]
    if hand.get("goes_on"):
        import walk_rests   # loaded where it is used: only a sheet that goes on asks
        put_off, rests = _put_off(sheet["session"]), walk_rests.load_known(sheet["session"])
        # what a record that does not read holds is not known: it is waited for
        if put_off is None or rests is None:
            return True
        carried = {str(path).casefold() for path in put_off}
        if any(str(path).casefold() in carried for path in paths):
            return True
        if not walk_rests.kept(sheet["session"]):
            return False
        # what a walk did not reach is not told by name: the folders it left, from when their calls began
        for rest in rests:
            folder = Path(rest.folder)
            if any((_holds(folder, path) if rest.deep else _same(folder, path.parent))
                   and _changed_in(path, root or _root(path, folder), rest.since) for path in paths):
                return True
    return any(_meet(at, path) and _changed_in(path, root or _root(path, at), hand["since"])
               for path in paths for at in _stands(hand))


def _put_off(session: str) -> list[Path] | None:
    """The files earlier looks of the session put off; None where the record of them does not read."""
    import area_marks
    import hand_after   # loaded where they are used: only a sheet that goes on asks
    found = area_marks.unlooked_known(session, hand_after.CARRIED)
    return None if found is None else list(found)


def _root(path: Path, at: Path) -> Path:
    """The folder below which a move of a folder holding the file is seen: its repository, else the one that holds
    the place a look stands at."""
    return next((folder for folder in path.parents if (folder / ".git").exists()), at.parent)


def _changed_in(path: Path, root: Path, since: float) -> bool:
    """Whether the file, or a folder of `root` that holds it, changed since then: a folder moved in whole leaves the
    times of its files as they were."""
    return any(_changed_since(each, since) for each in (path, *(at for at in path.parents if root in at.parents)))


def _in_front(session: str) -> list[str]:
    """The checks in front of earlier calls of the session that are still under way."""
    return [name for name, sheet in after_queue.waiting_sheets()
            if sheet.get("front") and sheet.get("session") == session]


def _take_up_lost(session: str) -> None:
    """Give back the sheets whose looker died, and see that a worker runs for the checks in front that wait once more.
    A call refused for such a check runs no check after it, so nothing else may come to take the check up."""
    if lost := after_queue.abandoned():
        import after_worker   # loaded where it is used: a looker dies seldom
        for sheet in lost:
            after_worker.not_looked_at(sheet)
    for name, sheet in after_queue.waiting_sheets():
        if sheet.get("front") and sheet.get("session") == session and (after_queue.JOBS / name).exists():
            after_queue.ensure_worker(sheet["env"])


def _none_waited_for(sheets: list[tuple[str, dict]], session: str, carried: Callable[[], list[Path] | None], *,
                     marks: set[str]) -> bool:
    """Whether the call waits for none of these sheets, however what it sends or reads turns out."""
    if any(sheet.get("session") == session or not _holds_nothing(sheet, marks) for _, sheet in sheets):
        return False
    # a call whose words tell every file it carries is held to the looks that may list one, whatever the caller read
    return not sheets or (files := carried()) is None or not _may_list(sheets, files, session=session)


def _holds_nothing(sheet: dict, marks: set[str]) -> bool:
    """Whether a send or a read of a session that has read `marks` waits for no look of this sheet of another session:
    it has no look to make, or one made with areas the caller has read."""
    return not sheet.get("hand") or ((held := _marks_of(sheet)) is not None and held <= marks)


def _matter(sheets: list[tuple[str, dict]], session: str, places: Callable[[], list[Path]], *, sends: bool,
            marks: set[str]) -> tuple[dict[str, dict], dict[str, dict]]:
    """(the waiting sheets this call depends on, by name; those it only waits a moment for)."""
    wanted, brief = {}, {}
    for name, sheet in sheets:
        if sheet.get("session") == session:
            if sends:
                wanted[name] = sheet
            continue
        if _holds_nothing(sheet, marks):
            continue
        if (reaches := _reaches(sheet)) is None:    # a record of what it goes on with does not read
            wanted[name] = sheet
            continue
        stands, since = reaches
        met = [place for place in places() if any(_meet(at, place) for at in stands)]
        if sends:
            if met:
                wanted[name] = sheet
        elif any(not place.is_dir() and _changed_since(place, since) for place in met):
            wanted[name] = sheet
        elif any(place.is_dir() for place in met):
            brief[name] = sheet
    return wanted, brief


def _reaches(sheet: dict) -> tuple[list[Path], float] | None:
    """(the places a look of the sheet may look at, from when a change there is its): those it stands at and, for a
    sheet that goes on, the files put off and the folders the walks of its session left. None where a record of
    those does not read."""
    hand = sheet["hand"]
    stands, since = _stands(hand), hand["since"]
    if hand.get("goes_on"):
        import walk_rests   # loaded where it is used: only a sheet that goes on asks
        put_off, rests = _put_off(sheet["session"]), walk_rests.load_known(sheet["session"])
        if put_off is None or rests is None:
            return None
        stands += [*put_off, *(Path(rest.folder) for rest in rests)]
        since = min([since, *(rest.since for rest in rests)])
    return stands, since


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
    """Whether one of two resolved places holds the other, however their names are spelled."""
    return _holds(one, other) or _holds(other, one)


def _holds(folder: Path, path: Path) -> bool:
    """Whether `path` is `folder` or lies in it, by the files the two name: a disk that takes `A.md` for `a.md`
    gives one file two names."""
    return folder == path or folder in path.parents or any(_same(folder, each) for each in (path, *path.parents))


def _same(one: Path, other: Path) -> bool:
    try:
        return os.path.samefile(one, other)
    except OSError:     # one that is not there is told by its name, in either case of its letters
        return str(one).casefold() == str(other).casefold()


def wait_for_session(session: str) -> None:
    """Wait WAIT_S at most for every look of the session, those put while waiting among them."""
    until = time.monotonic() + WAIT_S
    while (own := [name for name, sheet in after_queue.waiting_sheets() if sheet.get("session") == session]) \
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


def _whole(name: str) -> dict | None:
    """The sheet with all its look takes, wherever it is, or None. A worker may take it or put it back between the
    two places, so the first is asked again."""
    for folder in (after_queue.TAKEN, after_queue.JOBS, after_queue.TAKEN):
        if (sheet := after_queue.read(folder / name)) is not None:
            return sheet
    return None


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
            if (sheet := _whole(name)) is None:
                # gone once its look was made; one that is there and does not read is not looked at here
                made = not after_queue.is_waiting(name) and made
                continue
            # one a worker holds is looked at here as well: what was told once is not told again
            ended = after_worker.look_apart(sheet, wide=False, limit_s=room * 0.7, hard_s=room)
            done = ended == after_worker.DONE
            if opened is not None:
                if done:
                    if after_worker.take_down(name, sheet):
                        after_queue.ensure_worker(wanted[name]["env"])
                elif ended == after_worker.BROKE:     # that it broke here says nothing against it
                    after_queue.put_again(name, sheet)
                    after_queue.ensure_worker(wanted[name]["env"])
                else:
                    after_worker.put_back(name, sheet, ended, counts=False)
                    after_queue.ensure_worker(wanted[name]["env"])
            made = done and made
        finally:
            if opened is not None:
                os.close(opened)
    return made
