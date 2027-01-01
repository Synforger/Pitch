"""The looks after calls that wait to be made, and the workers that make them.

handed.py writes a sheet after a call (`put`) and starts a worker (`ensure_worker`); after_worker.py takes the
sheets (`claim`, `done`, `give_back`); after_settle.py asks before a call which looks are still to be made
(`waiting_sheets`). Reading and writing under `<marks folder>/behind/`, which no session writes:

    jobs/<name>     a sheet that waits, readable by its owner alone
    taken/<name>    a sheet being looked at; whoever looks holds a lock on the file, so a lock that can be
                    had says the looker died
    locks/<session> one look of a session at a time: its looks carry files and told records from one to the next
    slot.<n>        a lock each running worker holds, WORKERS of them at most

A sheet is two lines: what a call asks of it before it runs, and the files that were there before its own call, which
only the look takes and which are nearly all of its size. Every call reads the first line of every sheet that waits.

A sheet is removed once it is looked at. The entry guard imports this file on every call, so it imports little.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import sys
import time
import zlib
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402

FOLDER = guard_places.marks_folder() / "behind"
JOBS = FOLDER / "jobs"
TAKEN = FOLDER / "taken"
LOCKS = FOLDER / "locks"
FOUND = FOLDER / "found"
WORKERS = 2
#: Set, the look is made in front of the call that asks for it, which then waits for it: the stricter way, for
#: the tools and tests that read the answer from the same process.
IN_FRONT = "GUARD_LOOK_IN_FRONT"
#: A sheet that has waited this long while no worker runs is looked at by the next call of its session.
STUCK_S = 60.0
#: How often a sheet may be left by a looker that died before the session is told it was not looked at.
TRIES = 2
#: What of a sheet's `hand` stands on its second line.
THERE = "there"
WORKER = Path(__file__).with_name("after_worker.py")
#: The variables a sheet keeps: those the guard reads. No other leaves the call's process.
KEPT_PREFIXES = ("GUARD_", "ANON_", "AREA_GUARD_")
#: Those kept besides the prefixes that a file of the guard reads as it is loaded: a worker serves the sheets that
#: share them.
LOADED_NAMES = frozenset({"HOME", "AGENT_PLATFORM_ROOT", "XDG_CONFIG_HOME"})
#: Those kept that are read when asked for.
ASKED_NAMES = frozenset({"PATH", "TMPDIR", "CLAUDE_CONFIG_DIR", "PWA_SID", "PWA_NOTE", "TMUX_PANE", "CDPATH",
                         "CURL_HOME", "HOMEBREW_PREFIX", "AGENT_CHILD"})
#: Those with a prefix that differ from session to session and are read when asked for.
OF_A_SESSION = frozenset({"GUARD_WORK_FOLDER", "GUARD_DEST_KNOWN", IN_FRONT})


def environment() -> dict[str, str]:
    """The variables of this process that a sheet keeps."""
    return {name: value for name, value in os.environ.items()
            if name in LOADED_NAMES or name in ASKED_NAMES or name.startswith(KEPT_PREFIXES)}


def key(variables: dict[str, str]) -> int:
    """What a worker and a sheet must share for the worker to look at it: the variables files read as they load."""
    shared = sorted((name, value) for name, value in variables.items()
                    if (name in LOADED_NAMES or name.startswith(KEPT_PREFIXES)) and name not in OF_A_SESSION)
    return zlib.crc32(json.dumps(shared).encode("utf-8", "surrogateescape"))


def write_private(path: Path, text: str) -> None:
    """Put a file in place whole, readable by its owner alone. Raises OSError."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    scratch = path.with_name(f".{path.name}.{os.getpid()}")
    opened = os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(opened, "w", encoding="utf-8", errors="surrogateescape") as out:
        out.write(text)
    os.replace(scratch, path)


def _written(sheet: dict) -> str:
    """The text of a sheet: its first line, and the files that were there before the call, if any, on a second."""
    hand = sheet.get("hand")
    if not hand or not hand.get(THERE):
        return json.dumps(sheet)
    head = {**sheet, "hand": {name: value for name, value in hand.items() if name != THERE}}
    return f"{json.dumps(head)}\n{json.dumps(hand[THERE])}"


def read(path: Path) -> dict | None:
    """What a sheet holds, or None when it is gone or does not read."""
    try:
        head, _, there = path.read_text(encoding="utf-8", errors="surrogateescape").partition("\n")
        held = json.loads(head)
        if there:
            held["hand"][THERE] = json.loads(there)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return held if isinstance(held, dict) else None


def read_head(path: Path) -> dict | None:
    """What the first line of a sheet holds, or None when it is gone or does not read. No look is made from it and
    it is not written back: the files that were there are not in it."""
    try:
        with path.open(encoding="utf-8", errors="surrogateescape") as lines:
            held = json.loads(lines.readline())
    except (OSError, ValueError):
        return None
    return held if isinstance(held, dict) else None


def put(sheet: dict) -> str:
    """Keep a sheet to be looked at; its name, which sorts by the time it was put. Raises OSError."""
    name = f"{time.time_ns():020d}-{os.getpid()}"
    write_private(JOBS / name, _written(sheet))
    return name


def front_mark(session: str, event: dict, variables: dict[str, str]) -> tuple[str, int]:
    """Say that the check in front of a call is under way, as a taken sheet with nothing to look at, so that a later
    call waits for it: (its name, its lock, which the process that does the check holds). Raises OSError."""
    name = f"{time.time_ns():020d}-{os.getpid()}"
    scratch = TAKEN / f".{name}"
    write_private(scratch, json.dumps({"front": True, "session": session, "event": event, "env": variables,
                                       "key": key(variables), "marks": [], "hand": None, "handed": None}))
    if (opened := lock(scratch)) is None:
        raise OSError(f"cannot lock {scratch}")
    os.replace(scratch, TAKEN / name)
    return name, opened


def names(folder: Path) -> list[str]:
    """The names of the files in a folder of records, oldest first; none when it is not there."""
    try:
        return sorted(name for name in os.listdir(folder) if not name.startswith("."))
    except OSError:
        return []


def any_waiting() -> bool:
    """Whether a look is still to be made or a finding still to be told, of any session."""
    return bool(names(JOBS) or names(TAKEN) or names(FOUND))


def waiting_sheets() -> list[tuple[str, dict]]:
    """(name, the first line of its sheet) of every look not finished, waiting or under way, oldest first."""
    found = {}
    # put_again moves a sheet from `taken/` back to `jobs/`, so the first is asked again
    for folder in (JOBS, TAKEN, JOBS):
        for name in names(folder):
            if name not in found and (sheet := read_head(folder / name)) is not None:
                found[name] = sheet
    return sorted(found.items())


def is_waiting(name: str) -> bool:
    return any((folder / name).exists() for folder in (JOBS, TAKEN, JOBS))


def turn(name: str, sheet: dict) -> int:
    """Where a waiting sheet stands in line: by when it was put, or last put back to go on."""
    return sheet.get("again") or int(name.partition("-")[0])


def goes_on(session: str, *, but: str | None = None) -> bool:
    """Whether a sheet of the session, other than `but`, waits to go on with what its earlier looks left."""
    return any(name != but and sheet.get("session") == session and (sheet.get("hand") or {}).get("goes_on")
               for name, sheet in waiting_sheets())


@contextlib.contextmanager
def deciding(session: str, *, anyway: bool = False) -> Iterator[None]:
    """Held while it is decided which sheet goes on with what the session's looks put off (a cut sheet that leaves
    it to another says so, `leave_more`, and that one asks, `take_more`, before it is removed), and while a record
    of what they left is read and written again. Raises OSError where it cannot be had; with `anyway`, goes on
    without it."""
    held = None
    try:
        try:
            LOCKS.mkdir(mode=0o700, parents=True, exist_ok=True)
            held = (LOCKS / f"{_named(session)}.deciding").open("w")
            fcntl.flock(held, fcntl.LOCK_EX)
        except OSError:
            if not anyway:
                raise
        yield
    finally:
        if held is not None:
            held.close()


def leave_more(session: str) -> None:
    """Say that the sheet of the session that goes on was left more. The caller is `deciding`. Raises OSError."""
    (LOCKS / f"{_named(session)}.more").touch()


def take_more(session: str) -> bool:
    """Whether `leave_more` was said since this was last asked. The caller is `deciding`."""
    try:
        (LOCKS / f"{_named(session)}.more").unlink()
    except OSError:
        return False
    return True


def _named(session: str) -> str:
    """The session as a file name."""
    return re.sub(r"[^\w-]", "_", session)


def others_wait(session: str) -> bool:
    """Whether a sheet of another session waits for a worker."""
    return any((sheet := read_head(JOBS / name)) is not None and sheet.get("session") != session
               for name in names(JOBS))


def lock(path: Path, *, create: bool = False) -> int | None:
    """A lock on the file at `path`, as an open descriptor, or None when another holds it or it is not there.
    The file met after the lock is had is the one still at `path`."""
    try:
        opened = os.open(path, os.O_RDWR | (os.O_CREAT if create else 0), 0o600)
    except OSError:
        return None
    try:
        fcntl.flock(opened, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.stat(path).st_ino == os.fstat(opened).st_ino:
            return opened
    except OSError:
        pass
    os.close(opened)
    return None


def session_lock(session: str) -> int | None:
    """The lock of the session's looks, or None while another look of it is under way."""
    try:
        LOCKS.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        return None
    return lock(LOCKS / _named(session), create=True)


def claim(name: str) -> int | None:
    """Take a waiting sheet: moved to `taken/` with its lock held, which is returned. None when another has it."""
    if (opened := lock(JOBS / name)) is None:
        return None
    try:
        TAKEN.mkdir(mode=0o700, exist_ok=True)
        os.replace(JOBS / name, TAKEN / name)
    except OSError:
        os.close(opened)
        return None
    return opened


def done(name: str) -> None:
    """The sheet was looked at."""
    (TAKEN / name).unlink(missing_ok=True)


def give_back(name: str) -> dict | None:
    """A taken sheet whose looker died: put to wait again, or, at the TRIES time, taken away and returned for its
    session to be told it was not looked at. The caller holds its lock."""
    if (sheet := read(TAKEN / name)) is None:
        (TAKEN / name).unlink(missing_ok=True)
        return None
    sheet["tries"] = sheet.get("tries", 0) + 1
    # the check in front of a call holds nothing to be made again
    if sheet.get("front") or sheet["tries"] >= TRIES:
        (TAKEN / name).unlink(missing_ok=True)
        return sheet
    try:
        write_private(JOBS / name, _written(sheet))
        (TAKEN / name).unlink(missing_ok=True)
    except OSError:
        pass
    return None


def put_again(name: str, sheet: dict) -> None:
    """A taken sheet whose look did not get through in its time waits once more, under the same name. The caller
    holds its lock. Raises OSError."""
    write_private(JOBS / name, _written(sheet))
    (TAKEN / name).unlink(missing_ok=True)


def abandoned() -> list[dict]:
    """Put back the taken sheets whose looker died; return those that died under too many."""
    lost = []
    for name in names(TAKEN):
        if (opened := lock(TAKEN / name)) is None:
            continue
        try:
            if (sheet := give_back(name)) is not None:
                lost.append(sheet)
        finally:
            os.close(opened)
    return lost


def slot(kind: int) -> int | None:
    """The lock a worker of the kind (`key`) holds while it runs, or None when WORKERS run already."""
    for number in range(WORKERS):
        if (opened := lock(FOLDER / f"slot.{number}", create=True)) is not None:
            os.ftruncate(opened, 0)
            os.pwrite(opened, str(kind).encode(), 0)
            return opened
    return None


def kinds_running() -> list[str]:
    """The kind of each worker that runs, as written; empty for one that has not written it yet."""
    running = []
    for number in range(WORKERS):
        path = FOLDER / f"slot.{number}"
        if (opened := lock(path, create=True)) is None:
            try:
                running.append(path.read_text())
            except OSError:
                running.append("")
        else:
            os.close(opened)
    return running


def ensure_worker(variables: dict[str, str] | None = None) -> bool:
    """See that a worker runs for the sheets that wait: one of the kind of `variables` (this process's when None),
    and a second while more than one waits. It runs on its own, with those variables. False when no worker runs and
    none could be started."""
    try:
        FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
        running = kinds_running()
        wanted = str(key(environment() if variables is None else variables))
        if len(running) >= WORKERS or (wanted in running and len(names(JOBS)) < 2):
            return True
        import subprocess   # loaded where it is used: most calls find the workers running
        env = None if variables is None else {**os.environ, **variables}
        subprocess.Popen([sys.executable, str(WORKER)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, env=env, cwd="/")
    except OSError:
        return False
    return True
