"""Finish the looks a call depends on before it runs (area-guard.py calls `before`).

A look after a call is made apart from the tab (after_queue.py), so a later call may run before it. Two kinds of call
must not: one that takes something out of this machine or hands it on (a send, a commit, a push), and one that reads
a file the look may be about to list as left outside (left_outside.py). Such a call waits for those looks, WAIT_S at
most, and then makes the ones left itself: none is passed over in silence.

A look matters to a send when it is of this session, and to a send or a read when it is of another session, stands
where the call reads or sends from, and was made with an area the caller has not read: only such a look can list a file
that this session is refused. A session's own looks never change what its own reads get, as its areas only grow.

A send that finds something to act on, in a look just made or one made before and not yet told, is stopped once and
told it.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path

import after_queue

WAIT_S = float(os.environ.get("GUARD_LOOK_WAIT_S", "4"))
STEP_S = 0.05
STOPPED = ("area-guard: what your earlier calls left was looked at before this call takes anything out, and there is "
           "something to act on. Nothing of this call ran. Act on it, then run the call again.")


def before(session: str, *, takes_out: Callable[[], bool], places: Callable[[], list[Path]],
           marks: set[str]) -> str | None:
    """Why this call is not to run yet, or None, once the looks it depends on are made. `takes_out`: whether it
    sends, commits, pushes or hands on; `places`: what it reads, and for a send where it stands; `marks`: the areas
    this session has read. Both are asked only when a look or a finding waits."""
    if not after_queue.any_waiting():
        return None
    import after_found
    sheets = after_queue.waiting_sheets()
    # a finding left for another conversation costs this call no reading of what it sends
    if not sheets and not after_found.any_for(session):
        return None
    sends = takes_out()
    if wanted := _matter(sheets, session, places(), sends=sends, marks=marks):
        _finish(wanted)
    if not sends:
        return None
    with after_found.telling(session, only_refused=True) as (refused, notes):
        if not refused:
            return None
        return "\n\n".join([STOPPED, *refused, *notes])


def _matter(sheets: list[tuple[str, dict]], session: str, places: list[Path], *, sends: bool,
            marks: set[str]) -> dict[str, dict]:
    """The waiting sheets this call depends on, by name."""
    wanted = {}
    for name, sheet in sheets:
        if sheet.get("session") == session:
            if sends:
                wanted[name] = sheet
            continue
        hand = sheet.get("hand")
        if not hand or set(hand["marks"]) | set(sheet["marks"]) <= marks:
            continue
        stands = [place for place, _, _ in hand["places"]] + [place for place, _ in hand["running_on"]] \
            + [folder for folder, _ in hand["broad"]]
        if any(_meet(Path(at), Path(place)) for at in stands for place in places):
            wanted[name] = sheet
    return wanted


def _meet(one: Path, other: Path) -> bool:
    """Whether one of two resolved places holds the other."""
    return one == other or one in other.parents or other in one.parents


def wait(names: list[str]) -> list[str]:
    """Wait WAIT_S at most for the looks of these sheets; the names of those not made by then."""
    until = time.monotonic() + WAIT_S
    left = [name for name in names if after_queue.is_waiting(name)]
    while left and time.monotonic() < until:
        time.sleep(STEP_S)
        left = [name for name in left if after_queue.is_waiting(name)]
    return left


def _finish(wanted: dict[str, dict]) -> None:
    """Wait for the looks of these sheets; make those left after WAIT_S here."""
    for variables in {after_queue.key(sheet["env"]): sheet["env"] for sheet in wanted.values()}.values():
        after_queue.ensure_worker(variables)
    if not (left := wait(list(wanted))):
        return
    import after_worker
    for name in left:
        opened = after_queue.claim(name)
        try:
            # one a worker holds is looked at here as well: what was told once is not told again
            if after_queue.is_waiting(name) and after_worker.look_apart(wanted[name], wide=False) and opened is not None:
                after_queue.done(name)
            elif opened is not None and (lost := after_queue.give_back(name)) is not None:
                after_worker.not_looked_at(lost)
        finally:
            if opened is not None:
                os.close(opened)
