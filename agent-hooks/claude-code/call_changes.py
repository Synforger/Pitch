"""What changed on disk during a tool call, for the checks that look at a call's files once it has run.

Called by handed.py (the files left for the operator) and area_after.py (the files a call's code
wrote into an area's folders), both run by Claude Code after each tool call. Reading the disk only:
what to do with a changed file is theirs to decide.

During the call means since the call began (its duration, given by Claude Code, back from now), or
since the last call of this session that the same check looked after ended, if that is earlier: a
command left running in the background writes after its own call has ended. Each check keeps its own
stamp (`<session>.<check>`), so a check that looks after every call does not move the start of one
that looks after some calls only, past what the background wrote in between.

A file changed when its content changed (`content_ns`, its modification time): the operator who opens
a file, renames it or gives it another mode has not written it. A check that must also see a file
renamed in, copied with its old modification time kept, or set back to an old one after it was
written asks for `change_ns` (its change time, which a program cannot set).

A check that looks back past its own call, to see what a command left running wrote after an earlier
call, asks for `arrived_since` too. What an unpacked archive leaves is a file whose modification time
is the archive's (old, or ahead of now) and whose change time is that of the call that unpacked it:
a call that left no mark and that no check looked after. Such a file is not changed in this call. The
change time tells it from what a command left running put there between two calls (a copy that keeps
the old modification time, an archive unpacked in the background): that time is in no call, and the
file is told by the next call that looks. The calls are those of call_records.py, given as
`earlier_calls`.
"""

from __future__ import annotations

import contextlib
import functools
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402

STATE = guard_places.marks_folder()
# A file's modification time is kept to the second on some file systems, and the hook starts a
# little after the call ends: the call is taken to have begun this much earlier. The variable
# shortens it for the tests: a file's change time cannot be set back, so a file that changed
# before the call is one that is older than the call by more than this.
SLACK_S = float(os.environ.get("GUARD_CALL_SLACK_S", "2"))
# A call whose duration Claude Code does not give is taken to have run this long.
UNTIMED_CALL_S = 600.0
# The tools that write no file.
NO_WRITE_TOOLS = frozenset({"Read", "Grep", "Glob", "AskUserQuestion", "TodoWrite", "ToolSearch", "Skill"})
# The only folder `hidden=True` passes over: a repository's own store, which holds nobody's writing
# and is large.
REPOSITORY_STORE = ".git"

#: When a file changed, in ns, from its stat.
Stamp = Callable[[os.stat_result], int]
#: Whether a time falls in a call that left no mark (call_records.py).
Within = Callable[[float], bool]


def only_reads(tool: str | None, tool_input: object) -> bool:
    """Whether read_only.py knows the call to read only; it answers no to whatever it does not know. It is the file a
    guard that cannot judge falls back on, so it is loaded here: where it cannot be, the call is one that may write,
    and the guard judges on without it."""
    try:
        import read_only

        return read_only.reads_only(tool, tool_input)
    except Exception:  # noqa: BLE001 -- a broken or half written file
        return False


def writes_nothing(event: dict) -> bool:
    """Whether the call of this event can have written no file: a tool that writes none, or a command each part of
    which is known to read only (`only_reads`). Nothing is kept for a look at such a call and none is made: what was
    written meanwhile, by a command left running or by a program git's own settings run, is seen by the next one. So
    only a look that goes back to the one before it, and learns nothing from the call itself, may ask this."""
    tool = event.get("tool_name")
    return tool in NO_WRITE_TOOLS or only_reads(tool, event.get("tool_input"))


class Tally:
    """How many files a walk has looked at."""

    files = 0


def content_ns(stat: os.stat_result) -> int:
    """When a file's content last changed, in ns: its modification time."""
    return stat.st_mtime_ns


def change_ns(stat: os.stat_result) -> int:
    """When a file last changed in any way, in ns: its modification time or its change time, the later.
    Opening, renaming or giving a file another mode moves the change time alone."""
    return max(stat.st_mtime_ns, stat.st_ctime_ns)


def stamp_of(path: Path, stamp: Stamp) -> int:
    """When `path` changed by `stamp`, a link by the later of its own time and that of what it leads to, as
    changed_files_within tells it with `links`. OSError where `path` itself is not there."""
    own = path.lstat()
    with contextlib.suppress(OSError):
        return max(stamp(own), stamp(path.stat()))
    return stamp(own)


def changed_files(folders: list[Path], since: float, *, hidden: bool = False,
                  stamp: Stamp = content_ns) -> list[tuple[Path, int]]:
    """(file, its time in ns by `stamp`) of every file under the folders changed since `since`.
    Hidden folders and files are passed over, or with `hidden` only a repository's own store is."""
    found, _ = changed_files_within([(folder, True) for folder in folders], since, hidden=hidden, deadline=None,
                                    stamp=stamp)
    return found


def changed_files_within(places: list[tuple[Path, bool]], since: float, *, hidden: bool = False,
                         deadline: float | None, skipping: tuple[Path, ...] = (), stamp: Stamp = content_ns,
                         tally: Tally | None = None, arrived_since: float | None = None,
                         earlier_calls: Within | None = None, links: bool = False) -> tuple[list[tuple[Path, int]], bool]:
    """(the changed files as changed_files gives them, whether every place was looked at in full).
    A place is (folder, deep): the files under the folder, or with `deep` False only those in it.
    A place another holds is looked at once. Nothing more is looked at once `time.monotonic()`
    passes `deadline`; None looks at everything. A folder of `skipping`, and what is under it, is
    not entered. The files looked at are counted into `tally`.

    With `arrived_since` (when the call itself began, later than `since`), a file is changed when its
    change time is from `arrived_since`; else, unless its change time is in a call of `earlier_calls`,
    when its modification time is from `since` until now (not ahead of it) or its change time is from
    `since`. The time a changed file is given back with is still the one `stamp` gives.

    With `links`, a link is changed when it or what it leads to is, and is given back with the later of the
    two times; a link to a folder and one that leads nowhere are told like any other, and neither is walked
    into."""
    found = []
    ahead = time.time() + SLACK_S
    barred = {str(folder) for folder in skipping}
    for folder, deep in _outermost(places):
        if _barred(folder, barred):
            continue
        # the folders still to look into, the next one last: a folder's own files come before what is under it
        waiting = [str(folder)]
        while waiting:
            if deadline is not None and time.monotonic() > deadline:
                return found, False     # asked at each folder too: a tree may hold folders and few files
            files, folders = _listed(waiting.pop(), hidden=hidden, links=links)
            for entry in files:
                if deadline is not None and time.monotonic() > deadline:
                    return found, False
                if tally is not None:
                    tally.files += 1
                try:
                    stats = _stats(entry, links=links)
                except OSError:
                    continue
                if any(_changed(stat, since, arrived_since, ahead, stamp, earlier_calls) for stat in stats):
                    found.append((Path(entry.path), max(map(stamp, stats))))
            if deep:
                waiting += [path for path in reversed(folders) if path not in barred]
    return found, True


def call_started(event: dict) -> float:
    """When this call itself began: its duration, given by Claude Code, back from now, and the slack. A check made
    again later (handed.py) counts from when the call returned, `ended_at`."""
    duration_ms = event.get("duration_ms")
    ended = event.get("ended_at") or time.time()
    return ended - (duration_ms / 1000 if isinstance(duration_ms, (int, float)) else UNTIMED_CALL_S) - SLACK_S


def call_began(event: dict, session: str, *, check: str, keeps: list[Callable[[], None]] | None = None) -> float:
    """When this call began, or the session's last call that `check` (`handed`, `area`) looked after
    ended if that is earlier; that check's last call is then taken to end now. With `keeps`, that is not
    written down here: what writes it is added to the list, for a check that may fail before it is through."""
    now = time.time()
    began = call_started(event)
    stamp = STATE / f"{session}.{check}"
    try:
        began = min(began, float(stamp.read_text()) - SLACK_S)
    except (OSError, ValueError):
        pass
    keep = functools.partial(_keep_stamp, stamp, now)
    if keeps is None:
        keep()
    else:
        keeps.append(keep)
    return began


def begin_again(session: str, *, check: str, began: float) -> None:
    """Have the next call `check` looks after begin at `began` again, for a look that failed. Once: until a look
    gets through, a further failure moves nothing back, so one that fails every time is not made for ever."""
    tried = STATE / f"{session}.{check}.again"
    if tried.exists():
        return
    _keep_stamp(STATE / f"{session}.{check}", began + SLACK_S)
    with contextlib.suppress(OSError):
        tried.touch()


def got_through(session: str, *, check: str) -> None:
    """A look of `check` got through: the next one that fails is begun again."""
    with contextlib.suppress(OSError):
        (STATE / f"{session}.{check}.again").unlink(missing_ok=True)


def _keep_stamp(stamp: Path, ended: float) -> None:
    try:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(f"{ended}\n")
    except OSError:
        pass


def _changed(stat: os.stat_result, since: float, arrived_since: float | None, ahead: float, stamp: Stamp,
             earlier_calls: Within | None) -> bool:
    """Whether a file with this stat is changed in the window; see changed_files_within."""
    if arrived_since is None:
        return stamp(stat) / 1e9 >= since
    if stat.st_ctime >= arrived_since:
        return True
    if earlier_calls is not None and earlier_calls(stat.st_ctime):
        return False
    return since <= stat.st_mtime <= ahead or stat.st_ctime >= since


def _stats(entry: os.DirEntry[str], *, links: bool) -> list[os.stat_result]:
    """The stats an entry is judged by: that of what it is or leads to, and with `links` for a link its own as
    well, which alone is there for one that leads nowhere. OSError where there is none."""
    if not (links and entry.is_symlink()):
        return [entry.stat()]
    stats = [entry.stat(follow_symlinks=False)]
    with contextlib.suppress(OSError):
        stats.append(entry.stat())
    return stats


def _listed(folder: str, *, hidden: bool, links: bool) -> tuple[list[os.DirEntry[str]], list[str]]:
    """(the files in the folder, the folders in it to look into); hidden ones are left out unless
    `hidden`, and a repository's own store always. A link to a folder is in neither: it is not
    followed; with `links` it is among the files. A folder that cannot be listed holds nothing.

    The entries of `os.scandir` are used as they are: building a path object for every file of a large
    folder takes as long as looking at it."""
    files: list[os.DirEntry[str]] = []
    folders: list[str] = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name.startswith(".") and not hidden:
                    continue
                try:
                    is_folder = entry.is_dir()
                except OSError:
                    is_folder = False
                if not is_folder or (links and entry.is_symlink()):
                    files.append(entry)
                elif entry.name != REPOSITORY_STORE and not entry.is_symlink():
                    folders.append(entry.path)
    except OSError:
        pass
    return files, folders


def _barred(folder: Path, barred: set[str]) -> bool:
    return str(folder) in barred or any(str(parent) in barred for parent in folder.parents)


def _outermost(places: list[tuple[Path, bool]]) -> list[tuple[Path, bool]]:
    """The places no other holds: a folder looked at deep holds what is under it, and the same
    folder looked at deep and not deep is deep."""
    deep = {folder for folder, is_deep in places if is_deep}
    kept = {folder: folder in deep for folder, _ in places}
    return sorted((folder, is_deep) for folder, is_deep in kept.items()
                  if not any(other in folder.parents for other in deep))
