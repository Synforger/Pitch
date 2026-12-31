"""What a session's calls left on this machine, looked at after each call, where the guard lets local
writes run (`hand-writes.txt` says `tell`; with `stop`, or no file, this does nothing and area_after.py
looks as before).

area-guard.py calls `expect` before a call with the places it lets the call write; handed.py calls
`note` as every call returns, which keeps what cannot be told later and looks at nothing, and `look` with what it
kept, mostly from a worker apart from the tab (after_worker.py). A look made later leaves to other looks a file
changed after its call that no call of this session changed or made. The look does not rest on the reading of the command: besides those places
it reads the repository the command stands in (and one it `cd`s to) and the session's work folder. A call
that may go on after it returns (run in the background, `&`, `nohup`, `setsid`, a watch) leaves its places with
the session, and every later look reads them too.

Each changed file is held to four things:

- place: the session read inside a boundary, the file is outside what it may write (area-guard's own
  `may_write`), and it is in another boundary or in a repository that publishes outside every boundary.
  Such a file is listed (left_outside.py), words of an area in it or not. The session's own work folder,
  the agents' folders and the settings are never listed.
- names: the word lists of the areas that hold the file; in a repository outside every area, the list
  that repository is committed with. Not the `.git` file of a worktree (area_after.is_worktree_pointer).
- copies: text of the documents of other areas (send-scan.py `judge_handed`), where the session has
  read something that comparison would count.
- secret: key values (scanners/secrets/secret-scan.py), but not where keys are kept by rule, nor in a browser's
  own profile (browser_profiles.py).

A file git has already at a remote (clean and pushed) is not this session's writing and is left out.
Of a file the guard did not hand over by its own path (one below a folder it handed over is none), whose it is goes by when it changed and where the
calls then running were: only in another session's call at that place, it is theirs and left out; in one of
theirs there and in one of this session's, it cannot be told, so it is told with a word that says so and not
listed; else it is looked at as this session's. A change that lies in no call of this session is told with a word
that says who changed it cannot be told.

A file is this session's to remove only where one of its calls made it: it was created during such a call, the
path held no file before (as `expect` saw it, or a commit made earlier), and every change since lies in a call of
the session. Of any other file the session is told to put back what it changed, not to remove it. A program that
replaces a file by renaming another over it gives it a new creation time, so `expect` lists what stands where
the look will read, and not only the places the call names. Where that list says nothing of a file (git
ignores it, or its folder could not be listed), it counts as there, unless the guard named that very path and
no file was at it.

A look made from a sheet (after_worker.py) takes the files in small groups, those of repositories and areas first,
and begins no further group once its time is over: what it did not reach waits as a sheet of its own (after_queue.py),
with what the look needs to judge it as this one would have. A file in no repository and no area that the key scan
found clean is not taken up again while it stays as it is, nor is one that waits in such a sheet already. A look that
got through no file keeps what it has for the session's next look. The folders the guard keeps are not walked.

The session is told once of each content of a file, with the path, the lines and the kinds, never a word, a text,
a key or a boundary's name. Nothing is moved.
"""

from __future__ import annotations

import contextlib
import fnmatch
import functools
import heapq
import importlib.util
import json
import math
import os
import re
import sys
import time
import zlib
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import after_found  # noqa: E402
import after_queue  # noqa: E402
import area_after  # noqa: E402
import area_marks  # noqa: E402
import browser_profiles  # noqa: E402
import call_changes  # noqa: E402
import call_records  # noqa: E402
import guard_places  # noqa: E402
import hand_writes  # noqa: E402
import left_outside  # noqa: E402
import monitor_calls  # noqa: E402
from path_forms import compared_names, holds, holds_below, resolved  # noqa: E402

HERE = Path(__file__).resolve().parent
SEND_SCAN = HERE.parents[1] / "scanners/destinations/send-scan.py"
SECRET_SCAN = HERE.parents[1] / "scanners/secrets/secret-scan.py"
# The name this look's own stamp, carried files and cut-off records go by; no area is named so.
LOOK = "hand"
CARRIED = "*hand"
# How long the walk and the git calls of the folders the command stands in and the session works in may
# take: they are read after every call that may write, so this is what a plain command pays at most.
BROAD_LIMIT_S = float(os.environ.get("GUARD_HAND_BROAD_LIMIT_S", "0.2"))
# How long the walks before a call may take, all together: every call that may write waits for them, and a folder
# cut off costs only that no file below it counts as the call's to remove.
LIST_LIMIT_S = float(os.environ.get("GUARD_HAND_LIST_LIMIT_S", "0.05"))
# How much of the files one run of the checks takes: a check stopped by the time loses all it was given, so what a
# look finishes must be small beside the look (4 s). Key values are the slowest to look for, some 2.4 MB/s.
GROUP_BYTES = 2 << 20
# The groups of a look that stops at its time (files, bytes). A run of the key scan costs about as much to start as
# to read a hundred small files, so a group is large while the one before ended within QUICK_GROUP_S, and small at
# first and on a loaded machine, so that the look stops soon after its time.
SMALL_GROUP = (25, 256 << 10)
LARGE_GROUP = (area_after.SCAN_BATCH_FILES, 1 << 20)
QUICK_GROUP_S = 0.4
# A file larger than that is begun only with this much of the look's time left. One that has it and is not
# finished never will be: it is told, and not kept for the next look.
LARGE_FILE_SHARE = 0.75
# How much before the start its duration gives a call is taken to have begun, where no `expect` record gives
# the start: the hook after a call starts a little late, the more the machine is loaded.
LEAD_S = 1.0
# A call an `expect` record stands for and no look has taken is running for this long at most: the longest a
# command runs in front is 600 s. A record older than that is of a call that was refused or broken off.
RUNNING_S = 660.0
# What the line of a file says when another session's call ran where it is as it changed, and one of this
# session's did; and of a file changed outside every call of this session.
OTHER_HERE = "another session was working here too"
UNTOLD = "changed outside this session's calls, so who changed it cannot be told"
# What heads the files a call of the session made, which it may remove, and the other files, which it may not.
MADE_HEAD = ("hand-after: files changed during this call that may not stay as and where they are. Remove each, "
             "or move it into the folder of the work it belongs to:")
KEPT_HEAD = ("hand-after: files changed during this call that may not stay as they are, and are not known to be "
             "made by this session. Do not remove them: put back what this session changed in each (from git, or by "
             "undoing the edit), or tell the tab of its folder:")
LISTED_FOOT = ("\nA file told as `[place]` is listed as left outside: it is not committed, handed on or read by "
               "another session until it is removed or moved, or is back to what git holds; where none of these "
               "fits, the guard's own tab takes it off the list (`left_outside.py --clear <path>`).")
SKIPPED_FOLDERS = frozenset({".git", "__pycache__"})
# A command that leaves something running after it returns: a `&` that is no part of `&&` or of a redirection,
# `nohup`, `setsid`. A `&` in a quoted word may match, which only adds places to read.
LEFT_RUNNING = re.compile(r"""(?<![&>|<\\])&(?=\s|$|[;)}"'])|(?:^|[;&|\n(])\s*(?:nohup|setsid)\s""")
# A path a command writes from the root, and how many of a command are looked at.
WHOLE_PATH = re.compile(r"""(?<![\w.~/}*-])/[^\s'"`$;|&<>(){}*?\\]+""")
NAMED_KEPT = 64
# Which folders a walk reads first: those the command names, then the others.
NAMED, OTHERS = 0, 1
# How many places of such calls a session keeps, the newest.
RUNNING_ON_KEPT = 64
CHANGE_OF_FOLDER = re.compile(r"""(?:(?:^|[;&|\n(])\s*(?:cd|pushd)|\bgit\s+-C)\s+("[^"]*"|'[^']*'|[^\s;&|)<>]+)""")
# A line of judge_handed's refusal, for the files it is given under the names `#<number>`. The last one may end with
# where the file belongs (send-scan.py `wrong_place_hint`).
HANDED_LINE = re.compile(r"not sent to #(\d+): it carries (.*), on line ([\d, ]+)(?: and \d+ more)?(?: -- .*)?$")
SHOWN_LINES = 5
KINDS = ("place", "names", "copies", "secret")


def active() -> bool:
    """Whether local writes run and are looked at here (hand_writes.load_mode says `tell`)."""
    return hand_writes.load_mode(guard_places.setting("hand-writes.txt"))[0] == hand_writes.TELL


def expect(session: str, tool_use_id: str | None, places: Iterable[tuple[str | os.PathLike | None, bool]],
           marks: Iterable[str], *, cwd: str | None = None, command: str | None = None) -> None:
    """Keep the places the call is let write, as (path, all below it) pairs, a path of None for a
    destination that could not be read, the areas the session has read inside, this call included, and the
    files that stand before the call where its look will read: the places, `cwd` and the folders `command`
    changes to from there, and the work folder."""
    if not active():
        return
    record = _expected_file(session, tool_use_id)
    record.parent.mkdir(parents=True, exist_ok=True)
    # where the call stands, for the looks of other sessions while it runs; what it `cd`s to is not told here
    stands = [*filter(None, [os.environ.get(call_records.WORK_FOLDER)])]
    with contextlib.suppress(OSError):
        stands.append(os.getcwd())
    places = [[None if path is None else os.fspath(path), bool(deep)] for path, deep in places]
    # what the call did not make
    standing, unlisted = _standing(session, cwd, command, places)
    # two lines: a look reads the first of every running call's record, and the second, which may be long, of its own
    record.write_text(json.dumps({"session": session, "places": places, "marks": sorted(marks), "stands": stands})
                      + "\n" + json.dumps({"there": standing, "unlisted": unlisted}))


def note(event: dict, session: str, *, ended: float | None = None) -> dict | None:
    """What a look at this call needs that is only there as it returns, kept as words and numbers: the places,
    what stood there before, when the call ran (it had ended by `ended`, now when None). None where no look is
    called for. Nothing is walked or judged."""
    return _Look(event, session).note(time.time() if ended is None else ended)


def look(noted: dict, event: dict, session: str, marks: Iterable[str],
         *, deadline: float = math.inf) -> tuple[list[str], list[str], int]:
    """(what the agent has to act on, notes, how many files were put off) about what a call left on the machine: a
    paragraph for the files to remove and one for the files to put back, and one note. `noted` is what `note` kept
    of the call, `marks` what the session had read as it returned. Files not reached by `deadline` (of
    time.monotonic) are put off to the session's next look, and counted."""
    try:
        return _Look(event, session, deadline=deadline).look(noted, set(marks))
    except Exception as error:  # noqa: BLE001 -- a look that fails says so and leaves the hook's other checks to run
        after_found.forget()
        return [failed(error)], [], 0


def failed(error: Exception) -> str:
    return (f"hand-after: the files this call changed could not be looked at ({type(error).__name__}: {error}), "
            f"so they are not known to be clean")


#: area-guard.py as loaded ahead of the looks (`preload`), by a process that makes many.
_loaded: ModuleType | None = None


def preload() -> None:
    """Load what every look takes of area-guard.py, for the processes forked from this one."""
    global _loaded
    _loaded = _guard()


def _expected_file(session: str, call: str | None) -> Path:
    return area_marks.STATE / "expected" / re.sub(r"[^\w-]", "_", f"{session}.{call or area_marks.UNNAMED_CALL}")


def _guard() -> ModuleType:
    """area-guard.py, for its judgement of where a session may write and its reading of the areas."""
    if _loaded is not None:
        return _loaded
    spec = importlib.util.spec_from_file_location("area_guard", HERE / "area-guard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _repository(path: Path) -> Path | None:
    """The nearest folder at or above `path` that holds a `.git`."""
    return next((folder for folder in (path, *path.parents) if (folder / ".git").exists()), None)


def _broad_folders(cwd: str | None, command: object) -> list[tuple[Path, bool]]:
    """(folder, whether it is the work folder) for the folders read whatever the command said."""
    folders = [(cwd, False)] if cwd else []
    if cwd and isinstance(command, str):
        for word in CHANGE_OF_FOLDER.findall(command):
            folders.append((os.path.join(cwd, os.path.expanduser(os.path.expandvars(word.strip("\"'")))), False))
    if work := os.environ.get(call_records.WORK_FOLDER):
        folders.append((work, True))
    kept = {}
    for folder, is_work in folders:
        # os.path: a word of the command that is no name the system takes is no folder, not an error
        if os.path.isdir(path := resolved(folder)):
            kept.setdefault(path, is_work)
    return list(kept.items())


def _is_too_wide(folder: Path) -> bool:
    """Whether a folder that is no repository holds the things of everyone rather than of one work, so that only the
    files right in it are read: home and what is above it, the root of the platform, and a folder of one job right
    below that root (`agents`, `tools`, `state`), where every session and every service writes at any moment."""
    if holds(folder, Path.home()):
        return True
    if (named := guard_places.platform_root()) is None:
        return False
    root = resolved(named)
    return holds(folder, root) or folder.parent == root


def _tops() -> set[Path]:
    """The real paths of the root of the machine and of the folders right below it: `/tmp` of macOS is `/private/tmp`,
    and `/lib` of a Linux may be `/usr/lib`."""
    root = Path("/")
    return {root, *(resolved(folder) for folder in root.iterdir())}


def _git(folder: Path, *words: str, fed: str | None = None) -> str | None:
    """What git prints in `folder`, or None when it cannot say. check-ignore's "none of them" is an answer."""
    import subprocess   # loaded where it is used: most calls find no changed file
    try:
        # a repository met here may be anyone's: its fsmonitor command is not run; and no lock of its index is
        # taken, which a command still running there would trip on
        r = subprocess.run(["git", "--no-optional-locks", "-C", str(folder), "-c", "core.quotePath=false",
                            "-c", "core.fsmonitor=false", *words],
                           input=fed, capture_output=True, text=True, errors="surrogateescape", timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 or (words[0] == "check-ignore" and r.returncode == 1) else None


class _CutOff(Exception):
    """A walk ran past its deadline."""


def _files_below(folder: Path, *, deep: bool, deadline: float,
                 moved: Callable[[os.stat_result], float | None] = lambda stat: None,
                 first: Sequence[Path] = ()) -> Iterator[tuple[Path, float | None]]:
    """The files in `folder`, and below it with `deep`, each with what `moved` says of the folder it came in. A walk
    of a large folder is cut off, so what a call most likely wrote comes first: the folders below it named in `first`
    with all below them, then of all the folders still to be read the one something was put in or taken from last."""
    # (NAMED or not, the time it changed, turned round, its path, what `moved` says): the least is read next
    # what the guard keeps is no session's writing, and holds more files than a look has time for
    guarded = _kept_by_guard()
    if any(holds(kept, folder) for kept in guarded):
        return
    barred = {str(kept) for kept in guarded}
    try:
        waiting = [(OTHERS, -math.inf, str(folder), moved(folder.stat()))]
    except OSError:
        return
    ahead, root_moved = set(), waiting[0][3]
    for path in first if deep else ():
        with contextlib.suppress(OSError, ValueError):
            between = [path, *path.parents][:len(path.relative_to(folder).parts)]
            if between:
                came = next(filter(None, (moved(at.stat()) for at in between)), None)
                ahead.add(str(path))
                heapq.heappush(waiting, (NAMED, -math.inf, str(path), came or root_moved))
    while waiting:
        rank, _, where, moved_at = heapq.heappop(waiting)
        try:
            with os.scandir(where) as entries:
                for entry in entries:
                    if time.monotonic() > deadline:
                        raise _CutOff
                    if entry.is_dir(follow_symlinks=False):
                        if deep and entry.name not in SKIPPED_FOLDERS and entry.path not in ahead \
                                and entry.path not in barred:
                            stat = entry.stat(follow_symlinks=False)
                            heapq.heappush(waiting, (rank, -stat.st_mtime, entry.path, moved_at or moved(stat)))
                    elif entry.is_file():
                        yield Path(entry.path), moved_at
        except OSError:
            continue


def _kept_by_guard() -> list[Path]:
    """The folders where the guard keeps its own records."""
    return [resolved(guard_places.marks_folder()), resolved(guard_places.word_tables_folder())]


def _status(top: Path, within: Path) -> list[tuple[str, str]] | None:
    """(the two letters git gives, the name from `top`) of each file under `within` that is not clean, or None
    where git cannot say."""
    status = _git(top, "status", "--porcelain", "-z", "--untracked-files=all", "--", str(within))
    if status is None:
        return None
    named, fields = [], iter(status.split("\0"))
    for field in fields:
        if field:
            named.append((field[:2], field[3:]))
            if field[0] in "RC":
                next(fields, None)      # the name a renamed file had
    return named


def _standing(session: str, cwd: str | None, command: str | None,
              places: list[list]) -> tuple[list[str], list[str]]:
    """(the files that stand, before the call, where its look will read; the folders that could not be listed).
    In a repository these are the ones git does not call clean, untracked or added among them: of a clean one a
    commit holds the path, which _held_by_git asks. What git ignores is listed only where the call names it."""
    files: set[str] = set()
    unlisted: list[str] = []
    # (folder, whether only what is below it is read, else all of its repository)
    folders = list(_broad_folders(cwd, command))
    named = [(resolved(path), deep) for path, deep in places if path]
    named += _running_on(session, [])
    for place, deep in named:
        if os.path.isdir(place):
            folders.append((place, True))
        elif os.path.isfile(place):
            files.add(str(place))
            if deep:
                folders.append((place.parent, True))
    listed: list[tuple[Path, Path]] = []
    walked: list[tuple[Path, bool]] = []      # (folder, whether what is below it too)
    for folder, narrow in folders:
        if (top := _repository(folder)) is None:
            # as the look walks it
            walked.append((folder, not _is_too_wide(folder)))
        else:
            within = folder if narrow else top
            if any(top == other and holds(done, within) for other, done in listed):
                continue
            listed.append((top, within))
            if (status := _status(top, within)) is None:
                unlisted.append(str(within))
                continue
            files.update(str(top / name) for letters, name in status if letters[1] != "D" and name[-1] != "/")
            walked += [(top / name, True) for _, name in status if name[-1] == "/"]    # a repository nested here
    deadline = time.monotonic() + LIST_LIMIT_S
    for below, deep in walked:
        try:
            found = [str(path) for path, _ in _files_below(below, deep=deep, deadline=deadline)]
        except _CutOff:
            unlisted.append(str(below))     # all below it counts as there, so the names met are not needed
        else:
            files.update(found)
    return sorted(files), unlisted


class _Found:
    """One changed file: when it last changed, the moment it came to be where it is (its own change time, or
    that of the folder moved in with it), whether it came with a folder, the place of the guard or the walk
    it was found under, whether the guard handed over its own path as a destination, whether git named it as changed,
    and whether an earlier look left it."""

    def __init__(self, stat: os.stat_result, *, moved_at: float | None = None, named: Path | None = None,
                 handed: bool = False, of_git: bool = False, carried: bool = False) -> None:
        self.changed_ns = call_changes.change_ns(stat)
        self.moved = moved_at is not None
        self.moment = stat.st_ctime if moved_at is None else moved_at
        self.named, self.handed, self.of_git, self.carried = named, handed, of_git, carried
        # changed since an earlier look found it and put it off: `moment` stays the one it was found with
        self.rewritten = False


class _Look:
    """One call's look: gather the changed files, judge them, tell."""

    def __init__(self, event: dict, session: str, *, deadline: float = math.inf) -> None:
        self.event, self.session = event, session
        # past this the look puts off what it has not reached
        self.deadline = deadline
        self.put_off: set[Path] = set()
        self.found: dict[Path, _Found] = {}
        self.cut_folders: list[Path] = []
        # the top folders of the machine, where the guard named several of them at once
        self.all_over: set[Path] = set()
        # when the call began, where an `expect` record says it
        self.expected_at: float | None = None
        # the folders read whatever the command said, where `note` kept them
        self.broad: list[tuple[Path, bool]] | None = None
        # the files that were there before the call, in lower case (a file system without case), and the folders
        # whose files could not be listed then, each of which counts as there
        self.was_there: set[str] = set()
        self.unlisted: list[Path] = []
        # the places the guard named by their own path where no file was
        self.absent: set[str] = set()
        self.calls: _Calls | None = None
        # (place, whether the guard handed it over) of the session's calls that may still be running
        self.running_on: list[tuple[Path, bool]] = []
        # when the look began, which the time it may take goes by
        self.began_looking = time.monotonic()
        # the folders the command names, kept by `note`: the command itself is not there when the look is made
        self.named: list[Path] = []

    def note(self, ended: float) -> dict | None:
        """What `look` takes of this call (see `note`)."""
        places, marks = self._taken()
        call_records.record(self.event, self.session, marked=True)
        # nothing is looked at for a call that writes nothing, unless the guard named a place
        if not places and call_changes.writes_nothing(self.event):
            return None
        since = call_changes.call_began(self.event, self.session, check=LOOK)
        self._keep_seen([place for place, _, handed in places if handed], ended)
        running_on = _running_on(self.session, self._goes_on(places))
        return {"places": [[str(place), deep, handed] for place, deep, handed in places], "marks": sorted(marks),
                "there": sorted(self.was_there), "unlisted": [str(path) for path in self.unlisted],
                "absent": sorted(self.absent), "since": since, "until": ended,
                "began": self.expected_at if self.expected_at is not None else call_changes.call_started(self.event),
                "broad": [[str(folder), work] for folder, work in self._broad()],
                "running_on": [[str(place), handed] for place, handed in running_on],
                "named": [str(folder) for folder in self._named()]}

    def look(self, noted: dict, session_marks: set[str]) -> tuple[list[str], list[str], int]:
        """Gather the changed files, or take up those a sheet names, judge them, tell."""
        places = [(Path(place), deep, handed) for place, deep, handed in noted["places"]]
        self.since, self.until, self.began = noted["since"], noted["until"], noted["began"]
        self.was_there, self.absent = set(noted["there"]), set(noted["absent"])
        self.unlisted = [Path(path) for path in noted["unlisted"]]
        self.broad = [(Path(folder), work) for folder, work in noted["broad"]]
        self.running_on = [(Path(place), handed) for place, handed in noted["running_on"]]
        # a sheet kept before a guard that names these has none
        self.named = [Path(folder) for folder in noted.get("named", ())]
        # made from a sheet: what is not reached waits as one, and the groups are small where the look is to stop
        queued, budget_s = "budget_s" in noted, noted.get("budget_s")
        # the files an earlier look of a call did not reach, where the sheet names them
        named_by_sheet = noted.get("files")
        if named_by_sheet is None:
            self._gather(places)
        else:
            self._take_up(named_by_sheet)
        if not self.found and not self.cut_folders:
            if named_by_sheet is None:
                area_marks.keep_unlooked(self.session, CARRIED, [])
            return [], [], 0
        guard = _guard()
        areas = guard.load_areas()
        marks = set(noted["marks"]) | session_marks
        if named_by_sheet is not None:
            import session_state   # loaded where it is used, as this module is loaded in front of calls too
            # what the session read since the call holds what waited
            marks |= set(session_state.load(guard_places.marks_folder(), self.session)["areas"])
        judge = _Judge(guard, areas, self._marks(guard, areas, marks), self.session)
        listed = not left_outside.empty()
        if queued and named_by_sheet is None:
            self._drop_settled(judge, listed)
        findings, left, unreached, order = self._judge_found(judge, listed, queued, budget_s)
        told = self._told(judge, findings, left)
        missed = left | self.put_off | unreached
        later = [path for path in order if path in missed]
        # a look that got through none would only be made again: what it has is kept as a look in front keeps it
        if queued and later and len(later) < len(order) and self._put_rest(noted, later, marks):
            later = []
        if named_by_sheet is None or later:
            kept = {} if named_by_sheet is None else area_marks.unlooked(self.session, CARRIED)
            kept |= {path: self.found[path].changed_ns for path in later}
            area_marks.keep_unlooked(self.session, CARRIED, list(kept.items()))
        return told, self._notes(judge), len(later) if time.monotonic() >= self.deadline else 0

    def _take_up(self, entries: list[list]) -> None:
        """Fill `found` with the files a sheet names, as the look that did not reach them found them; one that is
        gone is left out. Whose a file is goes by the moment it was found with: another session that writes over it
        while it waits is told by its own look, and takes it from nobody."""
        for path, _, moved_at, named, handed, of_git, carried, moment in entries:
            with contextlib.suppress(OSError):
                found = _Found(Path(path).stat(), moved_at=moved_at, named=Path(named) if named else None,
                               handed=handed, of_git=of_git, carried=carried)
                found.rewritten, found.moment = found.moment != moment, moment
                self.found[Path(path)] = found

    def _put_rest(self, noted: dict, later: list[Path], marks: set[str]) -> bool:
        """Keep the files not reached as a sheet that waits behind every other one, in the order they were to be
        looked at; False where it cannot be written."""
        cased = {str(path).casefold() for path in later}
        files = [[str(path), found.changed_ns, found.moment if found.moved else None,
                  str(found.named) if found.named else None, found.handed, found.of_git, found.carried, found.moment]
                 for path, found in ((path, self.found[path]) for path in later)]
        hand = {**noted, "places": [], "running_on": [], "broad": [], "named": [], "marks": sorted(marks),
                "there": [path for path in noted["there"] if path in cased],
                "absent": [path for path in noted["absent"] if path in cased], "files": files}
        del hand["budget_s"]
        hand.pop("urgent", None)
        try:
            after_queue.put_rest(self.session, self.event, sorted(marks), hand)
        except OSError:
            return False
        return True

    def _drop_settled(self, judge: _Judge, listed: bool) -> None:
        """Take out of `found` the files that wait in a sheet of the session already as they are, and those in no
        repository and no area that the key scan found clean as they are now: only a key value can be held against
        such a file. With `listed`, the record of files left outside is still told that this session changed each."""
        import looked_files   # loaded where it is used: most calls find no changed file
        waiting = after_queue.waiting_files(self.session)
        looked = looked_files.LookedFiles.of_key_values()
        for path, found in list(self.found.items()):
            if waiting.get(str(path)) != found.changed_ns:
                if not judge.apart(path) or (kept := looked.load(path)) is None or kept.lines is not None:
                    continue
            if listed:
                left_outside.changed_by(path, self.session)
            del self.found[path]

    def _judge_found(self, judge: _Judge, listed: bool, queued: bool, budget_s: float | None) \
            -> tuple[dict[Path, dict[str, list[int]]], set[Path], set[Path], list[Path]]:
        """(the findings; the files a check did not finish; the files of the groups never begun; all of `found` in
        the order taken). All the files make one group, but with `budget_s` they are taken group by group, and none
        begins once the look is that many seconds old, nor, after the first, one a large file makes, which is to have
        the whole time of a look."""
        order = list(self.found)
        if queued:
            # what a commit or a push can take comes first, the files apart from every repository and area last
            order.sort(key=lambda path: (judge.apart(path), self.found[path].named != path,
                                         -self.found[path].changed_ns))
        self._ready()
        findings: dict[Path, dict[str, list[int]]] = {}
        left: set[Path] = set()
        deadline, at, most = None, 0, SMALL_GROUP
        while at < len(order):
            group = order if budget_s is None else _groups(order[at:at + most[0]], *most)[0]
            if at and (time.monotonic() >= self.began_looking + budget_s or _size(group[0]) > GROUP_BYTES):
                break
            begun = time.monotonic()
            files = self._kept(judge, group)
            if listed:
                for path in files:
                    # where it cannot be told who changed it, its digest alone keeps it from being anyone's own
                    if path not in judge.ambiguous:
                        left_outside.changed_by(path, self.session)
            if deadline is None:
                deadline = min(self.deadline, time.monotonic() + area_after.CHECK_LIMIT_S)
            found, missed = judge.findings(files, deadline)
            findings.update(found)
            left |= missed
            at += len(group)
            most = LARGE_GROUP if time.monotonic() - begun < QUICK_GROUP_S else SMALL_GROUP
        return findings, left, set(order[at:]), order

    def _taken(self) -> tuple[list[tuple[Path, bool, bool]], set[str]]:
        """(the places to look at, the marks `expect` kept for this call). A place is (path, all below it,
        whether it was handed over as a destination): those `expect` kept and, of the marks area-guard left
        for area_after.py, which this look stands in for, the files the command names (handed over) and the
        folders to walk (not: they are wide)."""
        record = _expected_file(self.session, self.event.get("tool_use_id"))
        places, marks = [], set()
        try:
            began = record.stat().st_mtime
            kept = {}
            for line in filter(None, record.read_text().split("\n")):
                kept.update(json.loads(line))
            record.unlink(missing_ok=True)
            places = [(resolved(path), deep, True) for path, deep in kept["places"] if path]
            marks = set(kept["marks"])
            self.expected_at = began
            # spelled as the look spells them already, and too many to resolve one by one
            self.was_there = {path.casefold() for path in kept.get("there", ())}
            self.unlisted = [Path(path) for path in kept.get("unlisted", ())]
            self.absent = {str(path).casefold() for path, _, _ in places} - self.was_there
        except (OSError, ValueError, KeyError, TypeError):
            pass
        for mark in area_marks.take(self.session, self.event.get("tool_use_id") or area_marks.UNNAMED_CALL):
            places += [*((path, deep, False) for path, deep in mark.walks),
                       *((path, False, True) for path in mark.named)]
        return places, marks

    def _keep_seen(self, handed: list[Path], ended: float) -> None:
        """Keep when this call ran and at which places, for the looks of other sessions and the later ones of
        this session."""
        duration_ms = self.event.get("duration_ms")
        timed = isinstance(duration_ms, (int, float)) and not isinstance(duration_ms, bool)
        # with no duration the call is taken as long as the look takes it: its own writing must not pass for others'
        starts = [ended - duration_ms / 1000 - LEAD_S if timed else call_changes.call_started(self.event)]
        starts += [self.expected_at] if self.expected_at is not None else []
        places = _stood_at([*(folder for folder, _ in self._broad()), *handed])
        call_records.record_seen(self.session, min(starts), ended, places)

    def _goes_on(self, places: list[tuple[Path, bool, bool]]) -> list[tuple[str, bool]]:
        """The places of this call to keep for the later looks, or none where it ends as it returns: what the
        guard named, and the folders read for it (the whole repository, but of the work folder that alone)."""
        given = self.event.get("tool_input") or {}
        command = given.get("command")
        if not (self.event.get("tool_name") == monitor_calls.TOOL or given.get("run_in_background")
                or isinstance(command, str) and LEFT_RUNNING.search(command)):
            return []
        stood = [(folder if work else _repository(folder) or folder, False) for folder, work in self._broad()]
        return [(str(place), handed) for place, handed in [*((place, handed) for place, _, handed in places), *stood]]

    def _gather(self, places: list[tuple[Path, bool, bool]]) -> None:
        """Fill `found`: the guard's places first, then the folders the command stands in and the session
        works in, the places of the calls that may still be running, and what earlier looks left."""
        # A text `/*` in the code a call runs is read as a place, and comes to every top folder of the machine: no
        # look reads those through, so they wait behind the other places and have only the time of the broad ones.
        folders = {place for place, deep, _ in places if deep}
        tops = folders & _tops() if len(folders) > 1 else set()
        self.all_over = tops if len(tops) > 1 else set()
        self._look_at([place for place in places if place[0] not in self.all_over], area_after.WALK_LIMIT_S)
        self._look_at([place for place in places if place[0] in self.all_over], BROAD_LIMIT_S)
        deadline = time.monotonic() + BROAD_LIMIT_S
        for folder, work in self._broad():
            self._read_folder(folder, whole=not work, deadline=deadline)
        deadline = time.monotonic() + BROAD_LIMIT_S
        for place, handed in self.running_on:
            if place.is_file():
                self._add(place, named=place if handed else None)
            elif place.is_dir():
                self._read_folder(place, whole=False, deadline=deadline)
        for path, kept_ns in area_marks.unlooked(self.session, CARRIED).items():
            with contextlib.suppress(OSError):
                if path not in self.found:
                    self.found[path] = _Found(path.stat(), carried=True)
                elif kept_ns is not None:
                    self.found[path].carried = True

    def _look_at(self, places: list[tuple[Path, bool, bool]], limit_s: float) -> None:
        """Look at places the guard named, for `limit_s` all together."""
        deadline = time.monotonic() + limit_s
        for place, deep, handed in places:
            if place.is_file():
                self._add(place, named=place, handed=handed)
                if deep:
                    self._walk(place.parent, deep=False, deadline=deadline, named=place.parent)
            elif place.is_dir():
                # a folder handed over says nothing of whose a file below it is
                self._walk(place, deep=deep, deadline=deadline, named=place)

    def _read_folder(self, folder: Path, *, whole: bool, deadline: float) -> None:
        """Look into a folder the guard did not hand over: as git names the changes where it is in a repository
        (with `whole`, those of all the repository), else by walking it."""
        if (top := _repository(folder)) is not None:
            self._from_git(top, top if whole else folder, deadline)
        else:
            self._walk(folder, deep=not _is_too_wide(folder), deadline=deadline)

    def _broad(self) -> list[tuple[Path, bool]]:
        """The folders read whatever the command said (`_broad_folders`)."""
        if self.broad is not None:
            return self.broad
        return _broad_folders(self.event.get("cwd"), (self.event.get("tool_input") or {}).get("command"))

    def _changed(self, stat: os.stat_result) -> bool:
        return call_changes.change_ns(stat) / 1e9 >= self.since

    def _moved(self, stat: os.stat_result) -> float | None:
        """When a folder was renamed into place (its own change time is new and what it holds was not
        touched), else None."""
        return stat.st_ctime if stat.st_ctime >= self.since > stat.st_mtime else None

    def _add(self, path: Path, *, moved_at: float | None = None, named: Path | None = None,
             handed: bool = False, of_git: bool = False) -> None:
        try:
            stat = path.stat()
        except OSError:
            return
        if path.name != ".DS_Store" and (moved_at is not None or self._changed(stat)):
            held = self.found.setdefault(path, _Found(stat, moved_at=moved_at, named=named))
            held.named = held.named or named
            held.handed = held.handed or handed
            held.of_git = held.of_git or of_git

    def _walk(self, folder: Path, *, deep: bool, deadline: float, named: Path | None = None) -> None:
        try:
            for path, moved_at in _files_below(folder, deep=deep, deadline=deadline, moved=self._moved,
                                               first=self._named_below(folder) if deep else ()):
                self._add(path, moved_at=moved_at, named=named)
        except _CutOff:
            self.cut_folders.append(folder)

    def _named(self) -> list[Path]:
        """The folders the command names by their whole path, or that hold a file it names so."""
        command = (self.event.get("tool_input") or {}).get("command")
        words = WHOLE_PATH.findall(command)[:NAMED_KEPT] if isinstance(command, str) else ()
        named = dict.fromkeys(resolved(word) for word in words)
        folders = dict.fromkeys(path if path.is_dir() else path.parent for path in named)
        return [path for path in folders if path.is_dir()]

    def _named_below(self, folder: Path) -> list[Path]:
        """Those of the folders the command names that lie below `folder`, without one inside another, which is
        walked with it."""
        below = [path for path in self.named if holds_below(folder, path)]
        return [path for path in below if not any(holds_below(other, path) for other in below)]

    def _from_git(self, top: Path, within: Path, deadline: float) -> None:
        """The changed files of a repository under `within`, as git names them: not clean, or committed
        in the window and at no remote. What git ignores is not named; the guard's places hold that."""
        scope = ["--", str(within)]
        status = _status(top, within)
        committed = _git(top, "log", "--branches", "HEAD", "--not", "--remotes", f"--since=@{int(self.since) - 1}",
                         "--name-only", "-z", "--pretty=format:", *scope)
        if status is None:
            self.cut_folders.append(within)
            return
        names = [name for _, name in status]
        names += [name.lstrip("\n") for name in (committed or "").split("\0")]
        moved_folders: dict[Path, float | None] = {}
        for name in filter(None, names):
            path = top / name
            if name.endswith("/"):                      # a repository nested in this one
                self._walk(path, deep=True, deadline=deadline)
                continue
            if SKIPPED_FOLDERS & set(Path(name).parts[:-1]):
                continue
            moved_at = None
            for folder in path.parents:
                if folder == top or moved_at is not None:
                    break
                if folder not in moved_folders:
                    try:
                        moved_folders[folder] = self._moved(folder.stat())
                    except OSError:
                        moved_folders[folder] = None
                moved_at = moved_folders[folder]
            self._add(path, moved_at=moved_at, of_git=True)

    def _marks(self, guard: ModuleType, areas: list, kept: set[str]) -> set[str]:
        """What the session had read inside as the call returned: what the guard handed over and kept for it
        (`kept`), and its parent's."""
        marks = set(guard.under_names_now(sorted(kept)))
        if areas:
            child = guard.children.registry.registration_of(os.environ.get("PWA_SID"))
            marks = set(guard.children.registry.held_marks(child, marks))
        return marks - {guard.EXEMPT, guard.NO_AREA}

    def _ready(self) -> None:
        """Read what `_kept` goes by, once for all the groups of a look."""
        self.records = call_records.load(self.session, since=self.since)
        self.during_other: dict[Path, Callable[[Path], bool]] = {}
        # read back to the oldest moment asked: a file an earlier look left changed before this window
        self.calls = _Calls(self.session, min((held.moment for held in self.found.values()), default=self.since),
                            self.began)
        self.kept_by_guard = _kept_by_guard()

    def _kept(self, judge: _Judge, paths: list[Path]) -> list[Path]:
        """Those of the files to judge: the ones git does not already hold at a remote, that were not only another
        session's call's to write, and, inside a folder of an area the session may not read, only those under a place the
        guard named there. Named files first, the newest first."""
        # what git named is neither ignored nor held clean at a remote
        judge.read_git([path for path in paths if not self.found[path].of_git])
        kept = []
        for path in paths:
            found = self.found[path]
            if time.monotonic() >= self.deadline:
                self.put_off.add(path)
                continue
            if judge.at_remote(path) or any(holds(folder, path) for folder in self.kept_by_guard):
                continue
            if any(holds(root, path) and not (found.named and holds(root, found.named))
                   for root in judge.unreadable):
                continue
            boundary = judge.boundary_of(path)
            own = self.calls.in_own(found.moment)
            ran = self.calls.ran(found.moment)
            # changed after the call looked at, by no call of this session: the look of whoever did takes it up
            if found.moment > self.until and not (found.handed or found.carried or own or self._made_then(path)):
                continue
            if not found.handed:
                other = self.calls.in_other(path, found.moment, boundary)
                if other and not own:
                    continue
                if other:
                    judge.ambiguous.add(path)
            # this one reads the time the file has now, which says nothing of a file written over since it was found
            elif not found.carried and not found.moved and not found.rewritten:
                if boundary not in self.during_other:
                    self.during_other[boundary] = self.records.during_other_in(boundary)
                if self.during_other[boundary](path):
                    continue
            if not ran:
                judge.untold.add(path)
            kept.append(path)
        return sorted(kept, key=lambda path: (self.found[path].named != path, -self.found[path].changed_ns))

    def _told(self, judge: _Judge, findings: dict[Path, dict[str, list[int]]], left: set[Path]) -> list[str]:
        """The paragraphs for the files with something not told before of their content, those a call of the
        session made apart from the others; `place` files are listed whether told or not."""
        born_here = {path: when for path in findings if (when := self._born_here(judge, path)) is not None}
        was_there = {path for path in findings if str(path).casefold() in self.was_there}
        # of these the list taken before the call says nothing where git ignores them or it was cut off
        unseen = {path for path in born_here if str(path).casefold() not in self.was_there | self.absent}
        was_there |= {path for path in unseen
                      if judge.ignores(path) or any(holds(folder, path) for folder in self.unlisted)}
        was_there |= _held_by_git({path: when for path, when in born_here.items() if path not in was_there},
                                  self.deadline)
        made_lines, kept_lines, listing = [], [], False
        for path, kinds in findings.items():
            if time.monotonic() >= self.deadline:
                self.put_off.add(path)
                continue
            untold = path in judge.untold
            made = path in born_here and path not in was_there and not untold and path not in judge.ambiguous
            listed = "place" in kinds and path not in judge.ambiguous
            if listed:
                made = left_outside.note(path, self.session, judge.marks, born_here=path in born_here,
                                         was_there=path in was_there, untold=untold)
            if not _new_to_tell(self.session, path, set(kinds), keep=path not in left):
                continue
            tags, where = [], []
            for kind in (kind for kind in KINDS if kind in kinds):
                tags.append(f"[{kind}]")
                if numbers := sorted(set(kinds[kind])):
                    more = f" and {len(numbers) - SHOWN_LINES} more" if len(numbers) > SHOWN_LINES else ""
                    where.append(f"{kind} line {', '.join(map(str, numbers[:SHOWN_LINES]))}{more}")
            if path in judge.unread:
                where.append("could not be read, so it is not known to be clean")
            if path in judge.ambiguous:
                where.append(OTHER_HERE)
            elif untold:
                where.append(UNTOLD)
            listing = listing or listed
            (made_lines if made else kept_lines).append(
                f"{' '.join(tags)} {path}" + (f" ({'; '.join(where)})" if where else ""))
        told = [_paragraph(head, lines) for head, lines in ((MADE_HEAD, made_lines), (KEPT_HEAD, kept_lines)) if lines]
        if listing:
            told[-1] += LISTED_FOOT
        return told

    def _made_then(self, path: Path) -> bool:
        """Whether the file was created during the call looked at."""
        born = left_outside.born(path)
        return born is not None and self.since <= born <= self.until

    def _born_here(self, judge: _Judge, path: Path) -> float | None:
        """When the file was created, where that lies in a call of this session and in no call of another at
        that place; else None."""
        when = left_outside.born(path)
        if when is None or not self.calls.ran(when) or self.calls.in_other(path, when, judge.boundary_of(path)):
            return None
        return when

    def _notes(self, judge: _Judge) -> list[str]:
        """What no look will look at, each told once: a file too large for a look's time, a folder a walk was cut
        off in, a check that could not run. The files a look ran out of time for are not told: the next look of
        the session takes them up."""
        parts = []
        if large := [path for path in sorted(judge.too_large)
                     if _new_to_tell(self.session, path, {"too-large"}, keep=True)]:
            parts.append("too large to look at in the time of one look, so not known to be clean, and not looked at "
                         "again until it changes:" + "".join(f"\n  {path}" for path in large[:area_after.SHOWN_FILES]))
        for folder in dict.fromkeys(Path("/") if folder in self.all_over else folder for folder in self.cut_folders):
            key = area_marks.AreaMark(CARRIED, str(folder), "", [(folder, True)], ())
            if not area_marks.cut_off_told(self.session, key):
                after_found.once_kept(functools.partial(area_marks.remember_cut_off, self.session, key))
                parts.append(f"looking for what changed under {folder} was cut off; files changed there may not "
                             f"have been seen.")
        if judge.unchecked:
            parts += [f"{what} could not be checked" for what in sorted(judge.unchecked)
                      if _new_to_tell(self.session, Path(what), {what}, keep=True)]
        return ["hand-after: " + "\n".join(parts)] if parts else []


def _paragraph(head: str, lines: list[str]) -> str:
    more = [f"... and {len(lines) - area_after.SHOWN_FILES} more"] if len(lines) > area_after.SHOWN_FILES else []
    return head + "".join(f"\n  {line}" for line in lines[:area_after.SHOWN_FILES] + more)


def _held_by_git(born: dict[Path, float], deadline: float = math.inf) -> set[Path]:
    """Those of the files, given with when each was created, whose path a commit made before then holds: git
    wrote such a file anew (a checkout, a stash), it did not come to be. A repository git cannot answer for holds
    all of them, as do the files not asked about by `deadline`: the session is then not told to remove them."""
    by_top: dict[Path, list[Path]] = {}
    for path in born:
        if (top := _repository(path.parent)) is not None:
            by_top.setdefault(top, []).append(path)
    held: set[Path] = set()
    for top, files in by_top.items():
        for batch in area_after.batches(files, set()):
            # git keeps the second of a commit: one made in the second the file was created is the same call's
            before = int(min(born[path] for path in batch)) - 1
            names = None if time.monotonic() >= deadline else _git(
                top, "log", "--all", f"--until=@{before}", "--name-only", "-z", "--pretty=format:", "--",
                *(str(path.relative_to(top)) for path in batch))
            if names is None:
                held |= set(batch)
                continue
            known = {top / name.lstrip("\n") for name in names.split("\0") if name.strip()}
            held |= known & set(batch)
    return held


def _running_on(session: str, more: list[tuple[str, bool]]) -> list[tuple[Path, bool]]:
    """The places kept of the session's calls that may still be running, `more` added to them."""
    record = area_marks.STATE / "running-on" / re.sub(r"[^\w-]", "_", session)
    try:
        kept = {place: bool(handed) for place, handed in json.loads(record.read_text())}
        os.utime(record)    # a session still looking keeps its places past the clean of old records
    except (OSError, ValueError, TypeError):
        kept = {}
    if more:
        for place, handed in more:
            kept[place] = kept.pop(place, False) or handed
        kept = dict(list(kept.items())[-RUNNING_ON_KEPT:])
        record.parent.mkdir(parents=True, exist_ok=True)
        area_marks.remove_stale(record.parent)
        record.write_text(json.dumps(list(kept.items())))
    return [(Path(place), handed) for place, handed in kept.items()]


def _new_to_tell(session: str, path: Path, kinds: set[str], *, keep: bool) -> bool:
    """Whether the session was not told all of these kinds of this content of the file; with `keep`, it
    is told now."""
    import hashlib   # loaded where it is used: most calls find nothing
    try:
        with path.open("rb") as opened:
            digest = hashlib.file_digest(opened, "sha256").hexdigest()
    except OSError:
        digest = ""
    record = area_marks.STATE / "told" / f"{zlib.crc32(f'{session}:{path}'.encode()):08x}"
    key = [session, str(path), digest]
    try:
        kept = json.loads(record.read_text())
        before = set(kept[3]) if kept[:3] == key else set()
    except (OSError, ValueError, IndexError, TypeError):
        before = set()
    if kinds <= before:
        return False
    if keep:
        after_found.once_kept(functools.partial(_write_told, record, [*key, sorted(kinds | before)]))
    return True


def _write_told(record: Path, told: list) -> None:
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(told))


def _stood_at(paths: Iterable[str | os.PathLike]) -> list[str]:
    """The places a call stood or wrote at: the repository a folder is in, else the folder or the file."""
    places = []
    for path in map(resolved, paths):
        places.append(str(_repository(path) or path) if path.is_dir() else str(path))
    return list(dict.fromkeys(places))


class _Calls:
    """When the calls of this session and of the others ran, and where those of the others were: from what the
    looks kept (call_records.seen_calls), and for a call still running, from its `expect` record. `began` is when
    the call being looked at began.

    The others' calls are kept by the place they were at (its names, as `holds` compares them), each place with
    the times a call was there: a file asks the places above it, however many calls ran."""

    def __init__(self, session: str, since: float, began: float) -> None:
        now = time.time()
        seen = call_records.seen_calls(since - LEAD_S)
        own = [(started, ended) for started, ended, _ in seen.get(session, [])]
        # the calls of this session that are known to have run: an `expect` record no look has taken is also
        # left by a call refused at the permission prompt or broken off, so one older than this call is not one
        known = list(own)
        others: dict[tuple[str, ...], list[tuple[float, float]]] = {}
        names = functools.cache(lambda path: compared_names(Path(path)))
        written = functools.cache(lambda places: tuple(map(names, json.loads(places))))
        for other, calls in seen.items():
            if other != session:
                for started, ended, places in calls:
                    for place in written(places):
                        others.setdefault(place, []).append((started, ended))
        stood = functools.cache(lambda path: _stood_at([path]))
        last = functools.cache(call_records.last_seen)
        records = area_marks.STATE / "expected"
        for record in records.iterdir() if records.is_dir() else ():
            try:
                started = record.stat().st_mtime
                if now - started > RUNNING_S:
                    continue
                with record.open() as opened:
                    kept = json.loads(opened.readline())
                if kept["session"] == session:
                    own.append((started, now))
                    if started >= began:
                        known.append((started, now))
                    continue
                # where it stands: what it said, and where its session's last call stood, however long ago
                for path in [*kept["stands"], *(path for path, _ in kept["places"] if path),
                             *json.loads(last(kept["session"]))]:
                    for place in stood(path):
                        others.setdefault(names(place), []).append((started, now))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        self._own, self._known = call_records.within_spans(own), call_records.within_spans(known)
        self._others = {place: call_records.within_spans(spans) for place, spans in others.items()}

    def in_own(self, moment: float) -> bool:
        """Whether the moment may be in a call of this session: one that ran, or one an `expect` record stands for."""
        return self._own(moment)

    def ran(self, moment: float) -> bool:
        """Whether the moment is in a call of this session that is known to have run."""
        return self._known(moment)

    def in_other(self, path: Path, moment: float, boundary: Path) -> bool:
        """Whether the moment is in a call of another session that was where the file is: at a place inside
        `boundary`, the file's repository or boundary, that holds it. A place above the boundary holds too much
        to say anything of the file."""
        names, top = compared_names(path), compared_names(boundary)
        if names[:len(top)] != top:
            return False
        return any((there := self._others.get(names[:length])) is not None and there(moment)
                   for length in range(len(top), len(names) + 1))


def _groups(files: list[Path], most_files: int = area_after.SCAN_BATCH_FILES,
            most_bytes: int = GROUP_BYTES) -> list[list[Path]]:
    """The files in their order, `most_files` at most and `most_bytes` at most in one group; a larger file is alone
    in its own."""
    groups: list[list[Path]] = []
    held_bytes = 0
    for path in files:
        size = _size(path)
        if not groups or len(groups[-1]) >= most_files or held_bytes + size > most_bytes:
            groups.append([])
            held_bytes = 0
        groups[-1].append(path)
        held_bytes += size
    return groups


def _size(path: Path) -> int:
    """How many bytes the checks read of the file: none of a form that keeps no text."""
    try:
        return 0 if area_after.weight(path) == area_after.UNREADABLE else path.stat().st_size
    except OSError:
        return 0


class _Judge:
    """What the four checks say of files, for a session with these marks."""

    def __init__(self, guard: ModuleType, areas: list, marks: set[str], session: str) -> None:
        self.guard, self.areas, self.marks, self.session = guard, areas, marks, session
        reach = guard.reach(areas)
        self.unreadable = [] if reach is None else [
            root for name, root in areas if name not in reach and name not in (guard.EXEMPT, guard.NO_AREA)]
        self.work = guard.work_folder()
        self.settings = resolved(guard_places.settings_folder())
        self.unchecked: set[str] = set()
        self.unread: set[Path] = set()
        # files another session's call may have written as well as one of this session's
        self.ambiguous: set[Path] = set()
        # files changed outside every call of this session
        self.untold: set[Path] = set()
        # files a look with its time to itself did not finish
        self.too_large: set[Path] = set()
        self._ignored: set[Path] = set()
        self._remote: set[Path] = set()
        self._boundaries: dict[Path, Path] = {}
        self._in_no_repository: dict[Path, bool] = {}
        self._ask_git_once()

    def _ask_git_once(self) -> None:
        """Keep the answers of the guard that take git calls, which `may_write` asks again for every file: the
        repository of a folder (`repo_root`), and for each repository what `publishes_outside` says (a handful
        of git calls and a scanner)."""
        rooted, roots = self.guard.repo_root, {}

        def repo_root(path: Path) -> Path | None:
            folder = path if path.is_dir() else path.parent
            if folder not in roots:
                roots[folder] = rooted(path)
            return roots[folder]

        self.guard.repo_root = repo_root
        asked, answers = self.guard.publishes_outside, {}

        def publishes_outside(place: Path, areas: list) -> bool:
            key = (_repository(place), self.guard.area_as_written(place, areas))
            if key not in answers:
                answers[key] = asked(place, areas)
            return answers[key]

        self.guard.publishes_outside = publishes_outside

    def apart(self, path: Path) -> bool:
        """Whether the file lies in no repository and in no area."""
        if (no_repository := self._in_no_repository.get(path.parent)) is None:
            no_repository = self._in_no_repository[path.parent] = _repository(path.parent) is None
        return no_repository and self.guard.area_of(path, self.areas) is None

    def read_git(self, files: list[Path]) -> None:
        """Ask each repository once which of its files it ignores, and which it holds clean at a remote."""
        by_top: dict[Path, list[Path]] = {}
        for path in files:
            if (top := _repository(path.parent)) is not None:
                by_top.setdefault(top, []).append(path)
        for top, held in by_top.items():
            names = [str(path.relative_to(top)) for path in held]
            ignored = _git(top, "check-ignore", "-z", "--stdin", fed="\0".join(names))
            self._ignored |= {top / name for name in (ignored or "").split("\0") if name}
            # a commit no remote holds: everything here may still be on its way out
            if _git(top, "rev-list", "-n1", "HEAD", "--not", "--remotes") != "":
                continue
            # in batches: the names are words of one command line
            for batch in area_after.batches(held, set()):
                status = _git(top, "status", "--porcelain", "-z", "--untracked-files=all", "--",
                              *(str(path.relative_to(top)) for path in batch))
                if status is not None:
                    dirty = {top / field[3:] for field in status.split("\0") if field}
                    self._remote |= set(batch) - dirty - self._ignored

    def ignores(self, path: Path) -> bool:
        return path in self._ignored

    def at_remote(self, path: Path) -> bool:
        return path in self._remote

    def boundary_of(self, path: Path) -> Path:
        """The folder whose sessions may have written the file: its repository, else its area's folder."""
        if (found := self._boundaries.get(path.parent)) is None:
            held = [root for name, root in self.areas
                    if name not in (self.guard.EXEMPT, self.guard.NO_AREA) and holds(root, path.parent)]
            found = _repository(path.parent) or max(held, key=lambda root: len(root.parts), default=path.parent)
            self._boundaries[path.parent] = found
        return found

    def findings(self, files: list[Path], deadline: float) -> tuple[dict[Path, dict[str, list[int]]], set[Path]]:
        """(the kinds each file is held for, with their lines; the files not looked at in full because
        `time.monotonic()` passed `deadline`, which the next look takes up). Each group is looked at to its end before
        the next, so that a look out of time has finished some, and those do not come back."""
        limit_s = deadline - time.monotonic()
        found: dict[Path, dict[str, list[int]]] = {}
        left: set[Path] = set()
        for group in _groups(files):
            remaining = deadline - time.monotonic()
            large = _size(group[0]) > GROUP_BYTES
            if remaining <= 0 or (large and remaining < LARGE_FILE_SHARE * limit_s):
                left |= set(group)
                continue
            held, missed = self._group_findings(group, deadline)
            found.update(held)
            if large:
                self.too_large |= missed
            else:
                left |= missed
        return found, left

    def _group_findings(self, files: list[Path], deadline: float) -> tuple[dict[Path, dict[str, list[int]]], set[Path]]:
        """What `findings` says, of one group."""
        found: dict[Path, dict[str, list[int]]] = {}
        names: dict[tuple[str | None, Path | None], list[Path]] = {}
        copies: dict[tuple[str, tuple[str, ...]], list[Path]] = {}
        secrets: list[Path] = []
        # files of a repository in no area, asked where it publishes only once a word is found in them
        unplaced: dict[Path, Path] = {}
        for path in files:
            top = _repository(path.parent)
            own_folder = guard_places.in_own_folder(path) or holds(self.settings, path)
            exempt = self.guard.area_of(path, self.areas) == self.guard.EXEMPT
            owners = set() if own_folder or exempt else self.guard.area_roles.innermost(path, self.areas)
            open_repository = bool(top) and not (owners or own_folder or exempt or path in self._ignored)
            # a session that read nothing has no place or copies to be held to: only a word found asks
            outward = open_repository and bool(self.marks) and self.guard.publishes_outside(top, self.areas)
            if self.marks and (owners or outward) and not self._may_stay(path, top):
                found.setdefault(path, {})["place"] = []
            if area_after.weight(path) == area_after.UNREADABLE:
                continue
            parts = path.parts[:-1]
            if not (path in self._ignored or "secrets" in parts or path.name == ".env"
                    or path.name.startswith(".env.") or browser_profiles.in_profile(path, top)):
                secrets.append(path)
            if own_folder or exempt or area_after.is_worktree_pointer(path):
                continue
            listed = False
            for name, _ in self.areas:
                table = guard_places.words_folder() / f"{name}.txt"
                if name not in (self.guard.EXEMPT, self.guard.NO_AREA) and self.guard.inside(path, name, self.areas) \
                        and table.is_file():
                    names.setdefault((str(table), None), []).append(path)
                    listed = True
            if not listed and (outward or (open_repository and not self.marks)):
                names.setdefault((None, top), []).append(path)
                if not self.marks:
                    unplaced[path] = top
            if target := (sorted(owners)[0] if owners else "OUTSIDE" if outward else None):
                # only text of an area the comparison counts could be in it, and the session read none
                if any(mark != target and not self.guard.area_roles.outer(mark, target, self.areas)
                       for mark in self.marks):
                    patterns = self.guard.carried(path, self.areas)
                    taken = tuple(sorted({name for name, _ in self.areas
                                          if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)}))
                    copies.setdefault((target, taken), []).append(path)
        left = self._names(names, found, deadline)
        for path, top in unplaced.items():
            if "names" in found.get(path, {}) and not self.guard.publishes_outside(top, self.areas):
                del found[path]["names"]
                if not found[path]:
                    del found[path]
        left |= self._secrets(secrets, found, deadline)
        left |= self._copies(copies, found, deadline)
        return found, left

    def _may_stay(self, path: Path, top: Path | None) -> bool:
        """Whether the session may leave a file of its own here: its own work folder, a handoff folder,
        or a place it may write."""
        if self.work is not None and holds(self.work, path) and top == _repository(self.work) \
                and self.guard.area_roles.innermost(path, self.areas) \
                == self.guard.area_roles.innermost(self.work, self.areas):
            return True
        return self.guard.handoff_of(path) is not None or self.guard.may_write(path, self.marks, self.areas)

    @staticmethod
    def _named_lines(output: str, named: dict[str, Path]) -> dict[Path, list[int]]:
        """The files a scan's output names (`<file>:<line>:...`), each with the numbers of its lines: none for a
        place that is no line, as a run of text in a binary file."""
        hits: dict[Path, list[int]] = {}
        for line in output.splitlines():
            if (path := area_after.named_by(line, named)) is not None:
                number = line[len(str(path)) + 1:].partition(":")[0]
                hits.setdefault(path, []).extend([int(number)] if number.isdigit() else [])
        return hits

    def _names(self, groups: dict, found: dict, deadline: float) -> set[Path]:
        import subprocess
        left: set[Path] = set()
        if not area_after.ANON_SCAN.is_file():
            return left
        import looked_files   # loaded where it is used: most calls find no changed file
        for (table, folder), files in groups.items():
            looked = looked_files.LookedFiles.of_words(table, folder)
            unknown = []
            for path in files:
                if (kept := looked.load(path)) is None:
                    unknown.append(path)
                elif kept.lines is not None:
                    found.setdefault(path, {}).setdefault("names", []).extend(kept.lines)
            heavy = {path for path in unknown if area_after.weight(path) == area_after.HEAVY}
            # no batch of no file: with no path named, the scan reads all the folder it is run in
            for batch in filter(None, area_after.batches(sorted(unknown, key=heavy.__contains__), heavy)):
                remaining = deadline - time.monotonic()
                try:
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired("anon-scan", 0)
                    r = area_after.run_scan(table, batch, remaining, cwd=folder)
                except subprocess.TimeoutExpired:
                    left |= set(batch)
                    continue
                named = {str(path): path for path in batch}
                hits, unread = self._named_lines(r.stdout, named), set()
                for path, numbers in hits.items():
                    found.setdefault(path, {}).setdefault("names", []).extend(numbers)
                # a file the scan could not read is not known to be clean
                for line in r.stderr.splitlines():
                    if "NOT scanned" in line and (path := area_after.named_by(line, named)) is not None:
                        unread.add(path)
                        if path.exists():
                            self.unread.add(path)
                            found.setdefault(path, {}).setdefault("names", [])
                # kept only where the run read every file it was given to its end, but those it names as unread
                if "not a file" not in r.stderr and (r.returncode == 0 or r.returncode == 1 and (hits or unread)):
                    # nor a zip a word is in: the scan names it `<file>!<member>`, which is not nothing found
                    looked.save({path: hits.get(path) for path in batch
                                 if path not in unread and f"{path}!" not in r.stdout})
                nothing = r.returncode == 2 and area_after.NOTHING_SCANNED in r.stderr
                if r.returncode == 2 and not nothing:
                    self.unchecked.add("the words of files changed here")
        return left

    def _secrets(self, files: list[Path], found: dict, deadline: float) -> set[Path]:
        import subprocess
        left: set[Path] = set()
        if not files or not SECRET_SCAN.is_file():
            return left
        import looked_files   # loaded where it is used: most calls find no changed file
        looked = looked_files.LookedFiles.of_key_values()
        unknown = []
        for path in files:
            if (kept := looked.load(path)) is None:
                unknown.append(path)
            elif kept.lines is not None:
                found.setdefault(path, {}).setdefault("secret", []).extend(kept.lines)
        # those go last in the run, so that no other file is read on from them, and what is found in them is not kept
        opening = {path for path in unknown if looked_files.opens_private_key(path)}
        # no batch of no file: with no file named, the scan reads its standard input
        for batch in filter(None, area_after.batches(sorted(unknown, key=opening.__contains__), set())):
            remaining = deadline - time.monotonic()
            try:
                if remaining <= 0:
                    raise subprocess.TimeoutExpired("secret-scan", 0)
                r = subprocess.run([sys.executable, str(SECRET_SCAN), *map(str, batch)],
                                   capture_output=True, text=True, timeout=remaining)
            except subprocess.TimeoutExpired:
                left |= set(batch)
                continue
            if r.returncode == 2:
                self.unchecked.add("key values in files changed here")
            named = {str(path): path for path in batch}
            hits = self._named_lines(r.stdout, named) if r.returncode == 1 else {}
            for path, numbers in hits.items():
                found.setdefault(path, {}).setdefault("secret", []).extend(numbers)
            # 1 with no file named is a scan that broke before it looked
            if r.returncode == 0 or r.returncode == 1 and hits:
                looked.save({path: hits.get(path) for path in batch if path not in opening})
        return left

    @staticmethod
    def _by_box(send, groups: dict) -> list[tuple[str, tuple[str, ...], tuple[str, ...] | None, list[Path]]]:
        """The groups of `_copies`, those that go into an intake box apart: (the area, the areas its line takes, what
        judge_handed is told of the box, the files). A file in a box is not compared with itself where it already
        lies. The folder a file is in, its links followed, decides the box, so each such folder is asked about once."""
        apart: dict[tuple, list[Path]] = {}
        boxes: dict[tuple[str, Path], tuple[str, ...] | None] = {}
        for (target, taken), files in groups.items():
            for path in files:
                if (at := (target, resolved(path).parent)) not in boxes:
                    boxes[at] = send.box_globs(send.file_name(path), target)
                apart.setdefault((target, taken, boxes[at]), []).append(path)
        return [(*key, files) for key, files in apart.items()]

    def _copies(self, groups: dict, found: dict, deadline: float) -> set[Path]:
        left: set[Path] = set()
        if not groups:
            return left
        outgoing = self.guard.outgoing_module()
        send = outgoing.send_scan_module(SEND_SCAN)
        for target, taken, not_own, files in self._by_box(send, groups):
            members, held = [], []
            for path in files:
                if "names" in found.get(path, {}):
                    continue        # already to be rewritten; what it is then is compared then
                if time.monotonic() >= deadline:
                    left.add(path)
                    continue
                text, _ = outgoing.file_text(path, SEND_SCAN)
                if text and text.strip():
                    members.append((f"#{len(held)}", text.splitlines(), None))
                    held.append(path)
            if not members:
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                left |= set(held)
                continue
            send.DOCUMENT_SCAN_SECONDS = max(1, round(remaining))
            status, why = send.judge_handed(target, taken, members, not_own)
            if status == 2:
                if time.monotonic() >= deadline:
                    left |= set(held)
                else:
                    self.unchecked.add("copies of documents in files changed here")
            elif status == 1:
                for part in why.split("; "):
                    if m := HANDED_LINE.match(part):
                        kind = "names" if "(word list)" in m[2] else "copies"
                        found.setdefault(held[int(m[1])], {})[kind] = [int(n) for n in m[3].split(",") if n.strip()]
        return left
