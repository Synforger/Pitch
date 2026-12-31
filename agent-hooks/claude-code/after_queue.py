"""The looks after calls that wait to be made, and the workers that make them.

handed.py writes a sheet after a call (`put`) and starts a worker (`ensure_worker`); after_worker.py takes the
sheets (`claim`, `done`, `give_back`); after_settle.py asks before a call which looks are still to be made
(`waiting_sheets`). Reading and writing under `<marks folder>/behind/`, which no session writes:

    jobs/<name>     a sheet that waits, readable by its owner alone
    taken/<name>    a sheet being looked at; whoever looks holds a lock on the file, so a lock that can be
                    had says the looker died
    locks/<session> one look of a session at a time: its looks carry files and told records from one to the next
    slot.<n>        a lock each running worker holds, WORKERS of them at most

A sheet is removed once it is looked at. The entry guard imports this file on every call, so it imports little.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import sys
import time
import zlib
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
WORKER = Path(__file__).with_name("after_worker.py")
#: The variables a sheet keeps: those the guard reads. No other leaves the call's process.
KEPT_PREFIXES = ("GUARD_", "ANON_", "AREA_GUARD_", "AGENT_")
KEPT_NAMES = frozenset({"HOME", "PATH", "TMPDIR", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR", "PWA_SID", "PWA_NOTE",
                        "TMUX_PANE", "CDPATH", "CURL_HOME", "HOMEBREW_PREFIX"})
#: Those of the kept that differ from session to session and are read when asked for, not as a file is loaded:
#: one worker serves sessions that differ in these.
OF_A_SESSION = frozenset({"PATH", "TMPDIR", "CLAUDE_CONFIG_DIR", "PWA_SID", "PWA_NOTE", "TMUX_PANE", "CDPATH",
                          "GUARD_WORK_FOLDER", "GUARD_DEST_KNOWN", "AGENT_CHILD", IN_FRONT})


def environment() -> dict[str, str]:
    """The variables of this process that a sheet keeps."""
    return {name: value for name, value in os.environ.items()
            if name in KEPT_NAMES or name.startswith(KEPT_PREFIXES)}


def key(variables: dict[str, str]) -> int:
    """What a worker and a sheet must share for the worker to look at it: the variables files read as they load."""
    shared = sorted((name, value) for name, value in variables.items() if name not in OF_A_SESSION)
    return zlib.crc32(json.dumps(shared).encode("utf-8", "surrogateescape"))


def write_private(path: Path, text: str) -> None:
    """Put a file in place whole, readable by its owner alone. Raises OSError."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    scratch = path.with_name(f".{path.name}.{os.getpid()}")
    opened = os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(opened, "w", encoding="utf-8", errors="surrogateescape") as out:
        out.write(text)
    os.replace(scratch, path)


def read(path: Path) -> dict | None:
    """What a sheet holds, or None when it is gone or does not read."""
    try:
        held = json.loads(path.read_text(encoding="utf-8", errors="surrogateescape"))
    except (OSError, ValueError):
        return None
    return held if isinstance(held, dict) else None


def put(sheet: dict) -> str:
    """Keep a sheet to be looked at; its name, which sorts by the time it was put. Raises OSError."""
    name = f"{time.time_ns():020d}-{os.getpid()}"
    write_private(JOBS / name, json.dumps(sheet))
    return name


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
    """(name, sheet) of every look not finished, waiting or under way, oldest first."""
    found = {}
    for folder in (JOBS, TAKEN):
        for name in names(folder):
            if (sheet := read(folder / name)) is not None:
                found[name] = sheet
    return sorted(found.items())


def is_waiting(name: str) -> bool:
    return (JOBS / name).exists() or (TAKEN / name).exists()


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
    return lock(LOCKS / re.sub(r"[^\w-]", "_", session), create=True)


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
    if sheet["tries"] >= TRIES:
        (TAKEN / name).unlink(missing_ok=True)
        return sheet
    try:
        write_private(JOBS / name, json.dumps(sheet))
        (TAKEN / name).unlink(missing_ok=True)
    except OSError:
        pass
    return None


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


def slot() -> int | None:
    """The lock a worker holds while it runs, or None when WORKERS run already."""
    for number in range(WORKERS):
        if (opened := lock(FOLDER / f"slot.{number}", create=True)) is not None:
            return opened
    return None


def workers_running() -> int:
    held = 0
    for number in range(WORKERS):
        if (opened := lock(FOLDER / f"slot.{number}", create=True)) is None:
            held += 1
        else:
            os.close(opened)
    return held


def ensure_worker(variables: dict[str, str] | None = None) -> bool:
    """See that a worker runs for the sheets that wait: one, and a second while more than one waits. It runs on
    its own, with `variables` (this process's when None). False when none runs and none could be started."""
    try:
        FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
        running = workers_running()
        if running >= WORKERS or (running and len(names(JOBS)) < 2):
            return True
        import subprocess   # loaded where it is used: most calls find the workers running
        env = None if variables is None else {**os.environ, **variables}
        subprocess.Popen([sys.executable, str(WORKER)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, env=env, cwd="/")
    except OSError:
        return False
    return True
