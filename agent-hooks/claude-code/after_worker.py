"""A worker that makes the looks after calls which wait (after_queue.py), apart from the tabs that made the calls.

Started by after_queue.ensure_worker, in a session of its own. It loads what a look takes once
(area-guard.py among it), then looks at one sheet at a time, each in a child it forks, so that what a look reads of
the settings and the word tables is not kept for the next. It ends once no sheet has waited for IDLE_S, or when the
guard's code changed. `look` is also what after_settle.py runs where a call cannot wait any longer.
"""

from __future__ import annotations

import contextlib
import os
import pickle
import signal
import sys
import time
import traceback
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import after_found  # noqa: E402
import after_queue  # noqa: E402

IDLE_S = float(os.environ.get("GUARD_LOOK_IDLE_S", "10"))
STEP_S = 0.1
#: How long the sheets of one session, taken one after another, go ahead of an older sheet of another: half the
#: ten seconds a send waits for its looks. The variable sets it for the tests.
RUN_S = float(os.environ.get("GUARD_LOOK_RUN_S", "5"))
#: How long the checks of the files of the waiting sheets of one session, run together before the first is looked
#: at, have once the files are gathered: half the ten seconds a send waits. What they do not reach is checked by the
#: look at its sheet. The variable sets it for the tests.
AHEAD_S = float(os.environ.get("GUARD_LOOK_AHEAD_S", str(RUN_S)))
#: How long one sheet's look goes on before it puts off the files it has not reached, and when its child is ended
#: where one step does not come back.
LOOK_LIMIT_S = float(os.environ.get("GUARD_LOOK_LIMIT_S", "50"))
LOOK_HARD_S = float(os.environ.get("GUARD_LOOK_HARD_S", "60"))
#: How a look ended: all of it looked at; some put off for the time; broken or ended.
DONE, CUT, BROKE = "done", "cut", "broke"
CUT_STATUS = 3
#: The records of calls no look came for (a call refused after the guard let it pass, a judgement run for itself)
#: are removed by a worker as it starts, not in front of a call.
#: The code whose change ends a worker: what it loaded is then no longer the guard.
CODE = (HERE, HERE.parents[1] / "_common", HERE.parents[1] / "scanners")
LOG_BYTES = 64 << 10
#: How long the walks and checks of a look may take here. No call waits for its own look, but the next call that sends
#: or commits waits for it, ten seconds at most, so a walk that would not end anyway is cut off well before that. A
#: variable of the same meaning set for the call (the tests) stands over these.
WIDE = (("GUARD_HAND_BROAD_LIMIT_S", "hand_after", "BROAD_LIMIT_S", 1.0),
        ("GUARD_AREA_WALK_LIMIT_S", "area_after", "WALK_LIMIT_S", 2.0),
        ("GUARD_AREA_CHECK_LIMIT_S", "area_after", "CHECK_LIMIT_S", 60.0),
        ("GUARD_HANDED_WALK_S", "handed", "WALK_S", 15.0))


def log(words: str) -> None:
    """Add a line to the workers' log: what went wrong where no tab sees it."""
    path = after_queue.FOLDER / "worker.log"
    try:
        if path.exists() and path.stat().st_size > LOG_BYTES:
            path.unlink()
        with path.open("a", encoding="utf-8", errors="surrogateescape") as out:
            out.write(f"{time.strftime('%F %T')} {os.getpid()} {words}\n")
    except OSError:
        pass


@contextlib.contextmanager
def _as_called(sheet: dict, *, wide: bool) -> Iterator[None]:
    """With the variables the call of the sheet ran with, and with `wide` the longer limits of the walks and checks."""
    before = dict(os.environ)
    # a variable the call ran without is not lent to it by the process that looks
    for name in after_queue.environment():
        if name not in sheet["env"]:
            del os.environ[name]
    os.environ.update(sheet["env"])
    try:
        if wide:
            for variable, module, name, seconds in WIDE:
                if variable not in os.environ:
                    setattr(sys.modules[module], name, seconds)
        yield
    finally:
        os.environ.clear()
        os.environ.update(before)


def look(sheet: dict, *, wide: bool, limit_s: float) -> int:
    """Make the look a sheet asks for, with the variables its call ran with, and keep what it finds; how many files
    it put off for the time. With `wide`, the walks and checks have the longer limits."""
    import handed
    with _as_called(sheet, wide=wide):
        try:
            refused, notes, put_off = handed.look(sheet, apart=True, limit_s=limit_s)
            after_found.keep(sheet["session"], refused, notes, sheet["env"])
            after_found.commit()
            return put_off
        finally:
            after_found.forget()


def look_apart(sheet: dict, *, wide: bool, limit_s: float = LOOK_LIMIT_S, hard_s: float = LOOK_HARD_S) -> str:
    """`look` in a forked child, so that nothing it loads or reads stays here; DONE, CUT or BROKE. The child puts
    off what it has not reached after `limit_s` and is ended after `hard_s`. Where no child can be forked, the look
    is made here."""
    sys.stdout.flush()
    sys.stderr.flush()
    # where the sheets of a session are taken one after another, what the child lists and asks comes back by a pipe
    hand_after = sys.modules.get("hand_after")
    back = os.pipe() if hand_after is not None and hand_after.reused is not None else None
    try:
        child = os.fork()
    except OSError as error:
        log(f"cannot fork ({error}): looking in this process")
        for opened in back or ():
            os.close(opened)
        try:
            return CUT if look(sheet, wide=wide, limit_s=limit_s) else DONE
        except Exception:  # noqa: BLE001 -- a look that breaks is counted against its sheet
            log(traceback.format_exc())
            return BROKE
    if child:
        if back is not None:
            _take_back(hand_after, back)
        _, status = os.waitpid(child, 0)
        return {0: DONE, CUT_STATUS: CUT}.get(os.waitstatus_to_exitcode(status), BROKE)
    status = 1
    try:
        signal.signal(signal.SIGALRM, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_REAL, hard_s)
        status = CUT_STATUS if look(sheet, wide=wide, limit_s=limit_s) else 0
        if back is not None:
            _send_back(hand_after, back)
    except BaseException:  # noqa: BLE001 -- the child ends here whatever happened
        log(traceback.format_exc())
    finally:
        os._exit(status)


def _send_back(hand_after: ModuleType, back: tuple[int, int]) -> None:
    """Say from the child what it listed, asked and checked."""
    os.close(back[0])
    with os.fdopen(back[1], "wb") as out:
        pickle.dump(hand_after.added, out)


def _check_ahead(hand_after: ModuleType, sheets: list[dict]) -> None:
    """Check together, in a child, the files of the waiting sheets of one session, and keep what it found for the
    looks at them. Where no child can be forked, or the check breaks or runs over, each look checks for itself."""
    sys.stdout.flush()
    sys.stderr.flush()
    back = os.pipe()
    try:
        child = os.fork()
    except OSError as error:
        log(f"cannot fork ({error}): each sheet is checked by itself")
        for opened in back:
            os.close(opened)
        return
    if child:
        _take_back(hand_after, back)
        os.waitpid(child, 0)
        return
    try:
        signal.signal(signal.SIGALRM, signal.SIG_DFL)
        signal.setitimer(signal.ITIMER_REAL, 4 * AHEAD_S)     # for a step that does not come back
        with _as_called(sheets[0], wide=True):
            hand_after.check_ahead(sheets, limit_s=AHEAD_S)
        _send_back(hand_after, back)
    except BaseException:  # noqa: BLE001 -- the child ends here whatever happened
        log(traceback.format_exc())
    finally:
        os._exit(0)


def _take_back(hand_after: ModuleType, back: tuple[int, int]) -> None:
    """Keep what the child listed, asked and checked; nothing of a child that ended before it had said it all."""
    os.close(back[1])
    with os.fdopen(back[0], "rb") as said, contextlib.suppress(EOFError, pickle.UnpicklingError):
        hand_after.reused.update(pickle.load(said))


def finish(name: str, sheet: dict, *, wide: bool) -> str:
    """Make the look of a taken sheet and take the sheet where it ends: removed, put to wait again, or given up and
    told. The caller holds its lock."""
    ended = look_apart(sheet, wide=wide)
    if ended == DONE:
        after_queue.done(name)
    elif ended == BROKE:
        if (lost := after_queue.give_back(name)) is not None:
            not_looked_at(lost)
    else:
        sheet["cuts"] = sheet.get("cuts", 0) + 1
        if sheet["cuts"] < after_queue.TRIES:
            after_queue.put_again(name, sheet)
        else:
            after_queue.done(name)
            tell(sheet, f"were not all looked at: the look was cut off after {LOOK_LIMIT_S:g} s "
                        f"{after_queue.TRIES} times. The files left are looked at after a later call")
    return ended


def tell(sheet: dict, what: str) -> None:
    """Tell the session of a sheet what became of its call's look."""
    event = sheet.get("event", {})
    after_found.keep(sheet["session"], [
        f"hand-after: the files changed during an earlier call ({event.get('tool_use_id') or 'unnamed'}, in "
        f"{event.get('cwd')}) {what}, so they are not known to be clean. Tell the guard's tab"], [], sheet["env"])


def not_looked_at(sheet: dict) -> None:
    """Tell the session of a sheet given up on that its call's files were not looked at."""
    tell(sheet, "could not be looked at: the check ended half way" if sheet.get("front")
         else f"could not be looked at: the look ended half way {after_queue.TRIES} times")


def _sweep() -> None:
    """Remove the records of calls that no look came for, once they are old."""
    import area_marks
    folder = area_marks.STATE / "expected"
    if folder.is_dir():
        area_marks.remove_stale(folder)


def _code_stamp() -> tuple[int, int]:
    """(how many files of the guard's code there are, the latest of their change times)."""
    count, latest = 0, 0
    waiting = [str(folder) for folder in CODE]
    while waiting:
        try:
            with os.scandir(waiting.pop()) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name != "__pycache__":
                            waiting.append(entry.path)
                    else:
                        count += 1
                        latest = max(latest, entry.stat(follow_symlinks=False).st_mtime_ns)
        except OSError:
            continue
    return count, latest


def _preload() -> None:
    """Load what every look takes, once: the children forked from here have it."""
    import handed
    import hand_after
    hand_after.preload()
    handed.load(handed.SEND_SCAN, "send_scan")
    handed.load(handed.OUTGOING, "outgoing")


def _of_session(session: str, key: int) -> tuple[list[str], str | None]:
    """(the names of the sheets of the session that wait for this worker's kind, oldest first; the name of the oldest
    sheet of another session that does, or None)."""
    own, other = [], None
    for name in after_queue.names(after_queue.JOBS):
        if (sheet := after_queue.read(after_queue.JOBS / name)) is None or sheet.get("key") != key:
            continue
        if sheet["session"] == session:
            own.append(name)
        elif other is None:
            other = name
    return own, other


def _take_session(name: str, sheet: dict, opened: int, key: int, stamp: tuple[int, int]) -> None:
    """Look at a claimed sheet and, while the lock of its session is held, at the others of the session that wait,
    one after another. What one look lists, asks git and checks serves the next; where the others go to places the
    first does not, the files of all are checked together first. They go ahead of an older sheet of another session
    for RUN_S. A look that does not get through ends the run, and what waits is taken one by one."""
    session, begun = sheet["session"], time.monotonic()
    hand_after = sys.modules.get("hand_after")
    later: list[str] | None = None
    try:
        if hand_after is not None:
            hand_after.reused = {}
            others = (after_queue.read(after_queue.JOBS / waiting) for waiting in _of_session(session, key)[0])
            # under the variables of one call, so only with the sheets of calls that ran with the same
            together = [one for one in (sheet, *others)
                        if one is not None and one.get("hand") is not None and one["env"] == sheet["env"]]
            if len(together) > 1 and hand_after.comes_to_more(together):
                _check_ahead(hand_after, together)
        while True:
            try:
                ended = finish(name, sheet, wide=True)
            finally:
                os.close(opened)
            if ended != DONE:
                return
            if later is None:
                later, other = _of_session(session, key)
            while later:
                name = later.pop(0)
                if other is not None and name > other and time.monotonic() - begun >= RUN_S:
                    return
                if (opened := after_queue.claim(name)) is None:
                    continue
                if (sheet := after_queue.read(after_queue.TAKEN / name)) is not None:
                    break
                os.close(opened)
            else:
                return
            if _code_stamp() != stamp:
                after_queue.put_again(name, sheet)
                os.close(opened)
                return
    finally:
        if hand_after is not None:
            hand_after.reused = None


def _next_sheet(key: int) -> tuple[str, dict, int, int] | dict | None:
    """(name, sheet, its lock, the lock of its session) of the oldest waiting sheet this worker may take; the
    variables of an older one that no running worker serves, for this worker to give way to; or None."""
    busy, running = set(), None
    for name in after_queue.names(after_queue.JOBS):
        if (sheet := after_queue.read(after_queue.JOBS / name)) is None:
            continue
        if sheet.get("key") != key:
            running = after_queue.kinds_running() if running is None else running
            if str(sheet.get("key")) not in running:
                return sheet["env"]
            continue
        session = sheet["session"]
        if session in busy:
            continue
        if (held := after_queue.session_lock(session)) is None:
            busy.add(session)
            continue
        if (opened := after_queue.claim(name)) is None:
            os.close(held)
            continue
        return name, sheet, opened, held
    return None


def _serve(key: int, stamp: tuple[int, int]) -> dict | None:
    """Look at sheets until none of this worker's has waited for IDLE_S or the code changed, and return None; or
    until an older sheet waits that no running worker serves, and return its variables."""
    until = time.monotonic() + IDLE_S
    while time.monotonic() < until:
        # nothing is read of the sheets or the code while no sheet is there
        if not after_queue.names(after_queue.JOBS) and not after_queue.names(after_queue.TAKEN):
            time.sleep(STEP_S)
            continue
        if after_queue.names(after_queue.JOBS) and _code_stamp() != stamp:
            return None
        for sheet in after_queue.abandoned():
            not_looked_at(sheet)
        if (taken := _next_sheet(key)) is None:
            # one that waits for another look of its session to end is still this worker's to wait for
            if _waiting(key):
                until = time.monotonic() + IDLE_S
            time.sleep(STEP_S)
            continue
        if isinstance(taken, dict):
            return taken
        name, sheet, opened, held = taken
        try:
            _take_session(name, sheet, opened, key, stamp)
        except OSError:
            log(traceback.format_exc())
        finally:
            os.close(held)
        until = time.monotonic() + IDLE_S
    return None


def _waiting(key: int) -> bool:
    """Whether a sheet of this worker's kind waits."""
    return any((sheet := after_queue.read(after_queue.JOBS / name)) is not None and sheet.get("key") == key
               for name in after_queue.names(after_queue.JOBS))


def _left_to_others(key: int) -> dict[str, str] | None:
    """The variables of a waiting sheet that no worker of this kind looks at, or None."""
    for name in after_queue.names(after_queue.JOBS):
        if (sheet := after_queue.read(after_queue.JOBS / name)) is not None and sheet.get("key") != key:
            return sheet.get("env")
    return None


def main() -> int:
    key, stamp = after_queue.key(after_queue.environment()), _code_stamp()
    if (held := after_queue.slot(key)) is None:
        return 0
    try:
        _preload()
        _sweep()
        give_way_to = _serve(key, stamp)
    except Exception:  # noqa: BLE001 -- nobody reads this process's output
        log(traceback.format_exc())
        return 1
    finally:
        os.close(held)
    if give_way_to is not None:
        after_queue.ensure_worker(give_way_to)
    # a sheet put while this worker was ending found its slot still held, so it is looked for once more
    if _waiting(key):
        after_queue.ensure_worker()
    elif give_way_to is None and (variables := _left_to_others(key)) is not None:
        after_queue.ensure_worker(variables)
    return 0


if __name__ == "__main__":
    sys.exit(main())
