"""What a call changed among the guard's settings, told to a session that does not write them.

area-guard.py keeps when a call starts (`started`), and handed.py asks after every call (`reasons`), whatever
`hand-writes.txt` says and whatever the session has read. Before a call the guard refuses the writes it can read from
it; a script handed a setting through a variable, a loop or another program is not read that far, so what it changed
is seen here.

A file is told when it changed while the call ran: its modification or change time is not before the start kept
(the time of the record itself, so both come from one clock). Where no start was kept (the entry guard did not finish,
or the call carries no id), the call is taken to have begun its duration and hand_after.LEAD_S back. A file is told
where the session may not write
it: its tab owns the guard or the operator's grant hands it the file, or the call is a file tool writing that very
file, which the guard judged before it was made. What such a session wrote is noted (`settings-noted.json` among the
marks), so that no other session whose call ran meanwhile is told of it. A folder in which a file appeared or went,
with no changed file to name, is told as itself. A change is not told as this call's: the operator's own edit by hand,
and what a call of the guard's tab that is still running wrote, are told to a session whose call ran as they were
saved, so the line says what to do in either case. The folders the machine's own jobs write (MACHINE_WRITTEN) are not
looked at.

The walk is the whole cost of a call that changed nothing: area-guard.py is loaded only for a change.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import area_marks  # noqa: E402
import call_changes  # noqa: E402
import guard_places  # noqa: E402
from path_forms import resolved  # noqa: E402

HERE = Path(__file__).resolve().parent
NOTED = "settings-noted.json"
# The tools that write the one file they are given.
FILE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
PASSED_OVER = frozenset({".DS_Store"})
# The folders of the settings folder that a job of the machine rewrites with no call of a session: the weekly audit
# keeps what it has seen under `audit/`.
MACHINE_WRITTEN = frozenset({"audit"})
# What a line that tells a change ends with: it may be another's.
REMEDY = "if this call changed it, have the guard's tab put it back; if it did not, do nothing"
# Among the marks: one empty file a call that has started and not been looked at, named by the session and the call.
STARTED = "settings-started"


def started(event: dict) -> None:
    """Keep that the call of a PreToolUse event starts now. A call that writes nothing, or carries no id, keeps none."""
    record = _start_file(event)
    if record is None or event.get("tool_name") in call_changes.NO_WRITE_TOOLS:
        return
    try:
        try:
            record.write_bytes(b"")
        except FileNotFoundError:
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_bytes(b"")
    except OSError:
        pass      # without a record the call is taken back its duration; the verdict given stands


def _start_file(event: dict) -> Path | None:
    call = event.get("tool_use_id")
    if not call:
        return None
    name = re.sub(r"[^\w-]", "_", f"{event.get('session_id') or 'unknown'}.{call}")
    return guard_places.marks_folder() / STARTED / name


def _since_ns(event: dict) -> int:
    """When the call started, in ns: the time of the record kept of it (taken away here), else by its duration."""
    record = _start_file(event)
    if record is not None:
        try:
            kept = record.stat().st_mtime_ns
            record.unlink()
            return kept
        except OSError:
            pass
    import hand_after   # its lead: a hook after a call starts a little late
    duration = event.get("duration_ms")
    ran_s = duration / 1000 if isinstance(duration, (int, float)) else call_changes.UNTIMED_CALL_S
    ended = event.get("ended_at") or time.time()   # a check made again says when the call returned
    return int((ended - ran_s - hand_after.LEAD_S) * 1e9)


def reasons(event: dict, session: str) -> list[str]:
    """What the agent has to act on about the settings this call changed: one line, or nothing."""
    # A command that only reads is looked at too: this look goes back to the start of its own call and no further, so what
    # changed meanwhile would be told by no later one, and git runs programs its settings name (`core.fsmonitor`).
    if event.get("tool_name") in call_changes.NO_WRITE_TOOLS:
        return []
    since_ns = _since_ns(event)
    if (kept := guard_places.marks_folder() / STARTED).is_dir():
        area_marks.remove_stale(kept)   # of calls that were refused or broken off
    changed = changed_since(guard_places.settings_folder(), since_ns)
    if not changed:
        return []
    try:
        told = _not_the_sessions_to_write(event, session, changed)
    except Exception as error:  # noqa: BLE001 -- a judgement that breaks tells the change
        return [f"settings-watch: {', '.join(map(str, sorted(changed)))} changed while this call ran, and whose change it is "
                f"could not be told ({type(error).__name__}: {error}): {REMEDY}"]
    if not told:
        return []
    return [f"settings-watch: {', '.join(map(str, told))} changed while this call ran, and this session does not "
            f"write the guard's settings: {REMEDY}"]


def changed_since(folder: Path, since_ns: int) -> dict[Path, int]:
    """(path, when it changed in ns) of each file under the settings folder changed since `since_ns`, and of each
    folder a file was put into or taken out of since then that holds none of those files."""
    files: dict[Path, int] = {}
    folders: dict[Path, int] = {}
    waiting = [os.fspath(folder)]
    while waiting:
        here = waiting.pop()
        try:
            entered = os.stat(here).st_mtime_ns
            with os.scandir(here) as entries:
                for entry in entries:
                    if entry.name in PASSED_OVER:
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if here != os.fspath(folder) or entry.name not in MACHINE_WRITTEN:
                            waiting.append(entry.path)
                        continue
                    changed = 0
                    for follow in (False, True):    # a link put in place, and what it leads to
                        try:
                            stat = entry.stat(follow_symlinks=follow)
                        except OSError:
                            continue
                        changed = max(changed, stat.st_mtime_ns, stat.st_ctime_ns)
                    if changed >= since_ns:
                        files[Path(entry.path)] = changed
        except OSError:
            continue
        if entered >= since_ns:
            folders[Path(here)] = entered
    named = {file.parent for file in files}
    return {**files, **{path: when for path, when in folders.items() if path not in named}}


def _guard() -> ModuleType:
    """area-guard.py, for its judgement of which session writes a setting."""
    spec = importlib.util.spec_from_file_location("area_guard", HERE / "area-guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _not_the_sessions_to_write(event: dict, session: str, changed: dict[Path, int]) -> list[Path]:
    """The changed paths this session is told of; what it wrote itself, or may write, is noted."""
    record = guard_places.marks_folder() / NOTED
    try:
        noted = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        noted = {}
    unseen = {path: when for path, when in changed.items() if noted.get(str(path)) != when}
    if not unseen:
        return []
    args = event.get("tool_input") or {}
    written = args.get("file_path") or args.get("notebook_path") if event.get("tool_name") in FILE_TOOLS else None
    written = resolved(written) if written else None
    guard = _guard()
    marks = set(guard.load_state(session)["areas"])
    told, own = [], {}
    for path, when in unseen.items():
        judged = path / "_" if path.is_dir() else path      # a folder is judged by a file put into it
        # the file tool's own file, or the folder it put that file in: the guard judged that write before the call
        may = written is not None and (written == resolved(path) or path.is_dir() and written.parent == resolved(path))
        if not may:
            what = guard.kept(judged, event.get("transcript_path"), marks)
            may = what is None or what[1].startswith(guard.SETTINGS_WHY) and guard.owner_refusal() is None
        if may:
            own[str(path)] = when
        else:
            told.append(path)
    if own:
        record.parent.mkdir(parents=True, exist_ok=True)
        fresh = record.with_name(f"{NOTED}.{os.getpid()}")
        fresh.write_text(json.dumps({**noted, **own}), encoding="utf-8")
        os.replace(fresh, record)
    return sorted(told)
