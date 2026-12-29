"""What a call changed among the guard's settings, told to a session that does not write them.

Called by handed.py after every call, whatever `hand-writes.txt` says and whatever the session has read. Before a
call the guard refuses the writes it can read from it; a script handed a setting through a variable, a loop or
another program is not read that far, so what it changed is seen here.

A file is told when it changed while the call ran (its modification or change time, LEAD_S before it included: the
hook may start that long after the call ends), once to each session, and the session may not write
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
import sys
import time
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import call_changes  # noqa: E402
import guard_places  # noqa: E402
from path_forms import resolved  # noqa: E402

HERE = Path(__file__).resolve().parent
NOTED = "settings-noted.json"
# Tools that write no file, and those that write the one file they are given.
NO_WRITE_TOOLS = frozenset({"Read", "Grep", "Glob", "AskUserQuestion", "TodoWrite", "ToolSearch", "Skill"})
FILE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
PASSED_OVER = frozenset({".DS_Store"})
# The folders of the settings folder that a job of the machine rewrites with no call of a session: the weekly audit
# keeps what it has seen under `audit/`.
MACHINE_WRITTEN = frozenset({"audit"})
# What a line that tells a change ends with: it may be another's.
REMEDY = "if this call changed it, have the guard's tab put it back; if it did not, do nothing"
# How much earlier than its duration gives, a call is taken to have begun: a loaded machine starts the hook that
# late, and a change the call made early must not fall outside what is looked at.
LEAD_S = float(os.environ.get("GUARD_SETTINGS_LEAD_S", "10"))


def reasons(event: dict, session: str) -> list[str]:
    """What the agent has to act on about the settings this call changed: one line, or nothing."""
    if event.get("tool_name") in NO_WRITE_TOOLS:
        return []
    duration = event.get("duration_ms")
    ran_s = duration / 1000 if isinstance(duration, (int, float)) else call_changes.UNTIMED_CALL_S
    since_ns = int((time.time() - ran_s - LEAD_S) * 1e9)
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
    """The changed paths this session is told of. What it wrote itself or may write, and what it is told, is noted."""
    record = guard_places.marks_folder() / NOTED
    try:
        noted = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        noted = {}
    unseen = {path: when for path, when in changed.items()
              if when not in (noted.get(str(path)), noted.get(f"{session} {path}"))}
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
            own[f"{session} {path}"] = when     # this session is not told of the same change again
    if own:
        record.parent.mkdir(parents=True, exist_ok=True)
        fresh = record.with_name(f"{NOTED}.{os.getpid()}")
        fresh.write_text(json.dumps({**noted, **own}), encoding="utf-8")
        os.replace(fresh, record)
    return sorted(told)
