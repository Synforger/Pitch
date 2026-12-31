"""Files the agent left for the operator to hand to people, judged after the call that left them.

Called by Claude Code after each tool call (PostToolUse, and PostToolUseFailure for a call that
ended in an error). A file tool's write into such a file is judged before it is made
(outgoing.py); every other way of writing one -- a redirection, a copy, a program that writes its
own output -- is only seen once the call has run. So after each call, every file a `file:` line of
destinations.txt names (see send-scan.py) that changed during the call is judged as a send there,
and the agent is told which ones carry what may not reach people. The file stays where it is: the
guard only observes, and the agent rewrites or removes it.

A line ending with `copies` names a folder whose recipient is settled, and its files are looked at
more closely. A file there changed when anything about it did (its change time too), so one moved
there, or copied with its old time kept, is judged; so are the files of a folder moved there whole.
A file that arrived from outside is judged like any other, and one with no text to take out is
reported, pictures, video and sound aside.

Which folders are walked is handed_folders.py's to say: a line that names a folder of one name wherever it
stands does not have the whole tree walked after each call. The walk itself ends after WALK_S; what it left out is said
beside the call's result, and looked at first after the next call (unwalked_folders.py).

During the call is as call_changes.py reads it, from this check's own stamp. Each change of a file
is judged once, by the first session to see it (`<marks folder>/handed/`), so another session's file
is not reported twice.

A change is recorded as judged once nothing is left to say of it: at once when the file passes, and after
the reply is written when there is something to tell. A look that fails is named in the reply, what the others
found is told with it, and it begins again where it did. A check that stops before that (an error, the hook's
time limit) leaves the files it had taken up in a log of its own (`<marks folder>/handed/taken/`, locked
while the check runs), and the next check looks at them again, however long ago they changed. A file at
which STOPPED_CHECKS checks in a row stopped is told once as one that could not be checked, and recorded.

The same hook also runs area_after.py for a call that left a mark before it ran: the files the
code of a command wrote into an area's folders are held to that area's word list. Where
`hand-writes.txt` says `tell`, hand_after.py looks in its place, and more widely. And
narrowed_after.py for a search the guard let run with channels left out: its result is looked at for
them. And settings_watch.py for a change of the guard's settings by a session that does not write them, after every
call, and gate_after.py for a command the send gate was put into: whether it ran with it. All are told together, in one
reply. What the agent has to act on blocks the reply; a look at
an area's folders that was cut off with nothing found is only a note beside the call's result.

Under a `copies` line a program, a zip or another packed file, a file of an app bundle, or a link, is read by
handed_gate.py (its documents in full, the rest for names and identifiers alone, which is said once it
passes), and a file `scripts/hand-over.sh` placed is not judged while it holds what was looked through
(cleared_files.py). Under a line without `copies`, a zip too large to be read here is not reported; one
that holds zips nested deeper than is opened is, as one not looked at all the way inside.

A file whose text cannot be taken out while it is still being written (a PDF an application is
saving) is held, not reported: it is looked at again at each later call, and reported only once it
has not changed for SETTLE_S and still cannot be read (`<marks folder>/handed/held.json`). A file
taken away or renamed in the meantime was not handed on under that name.

Under a line without `copies`, a file that arrived from outside and has not changed since is
nobody's writing here, and is not judged: a browser or a chat application marks what it takes in
(macOS's quarantine attribute) with the time, and the operator's download lands in the folder during
whatever call happens to be running. One changed after the mark is judged like any other, and a
command's own download (`curl`) carries no mark.

This file is the entry point and does its own reading of the folders and of what it judged; where
a file sits and what it may carry are decided by send-scan.py, and a file's text is taken out by
outgoing.py.
"""

from __future__ import annotations

import contextlib
import fcntl
import functools
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import IO, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scanners/secrets"))
import area_after  # noqa: E402
import call_changes  # noqa: E402
import cleared_files  # noqa: E402
import gate_after  # noqa: E402
import guard_places  # noqa: E402
import hand_after  # noqa: E402
import handed_contents  # noqa: E402
import handed_folders  # noqa: E402
import handed_gate  # noqa: E402
import kept_lists  # noqa: E402
import left_outside  # noqa: E402
import narrowed_after  # noqa: E402
import settings_watch  # noqa: E402
import unwalked_folders  # noqa: E402

SEND_SCAN = Path(__file__).resolve().parents[2] / "scanners/destinations/send-scan.py"
OUTGOING = Path(__file__).with_name("outgoing.py")
STATE = guard_places.marks_folder()
OFF = guard_places.setting("agent-off")
# How long the folders are walked after one call, all together. Every call of every session waits for this
# walk, so no line of destinations.txt may make it longer. The variable shortens it for the tests.
WALK_S = float(os.environ.get("GUARD_HANDED_WALK_S", "3"))
SEND_SCAN_TIMEOUT_S = 180
QUARANTINE = "com.apple.quarantine"
# How long after its mark a file may still be the one that arrived: the application marks it when
# the download starts or ends. Over the marked files of a working Downloads folder the longest was
# 13 s. A download that takes longer is judged like any other file.
ARRIVING_S = 60.0
# How long a file that cannot be read must stay unchanged before it is reported. Two sessions saw the
# same PDF change, unreadable each time, 56 s apart before it was renamed; the same bound as
# ARRIVING_S. The variable shortens it for the tests.
SETTLE_S = float(os.environ.get("GUARD_HANDED_SETTLE_S", "60"))
HELD = "held.json"
TAKEN = STATE / "handed" / "taken"
# How many checks in a row may stop at a file before it is told as one that could not be checked.
STOPPED_CHECKS = 2
# How many files are judged together at most (and no more text than handed_gate.TEXT_BATCH_BYTES): the word-list scan
# is given their names in one environment variable.
TEXT_BATCH_FILES = 100


def load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def record_of(path: Path) -> Path:
    return STATE / "handed" / hashlib.sha256(str(path).encode()).hexdigest()[:24]


def judged_before(path: Path, mtime_ns: int) -> bool:
    """Whether this change of the file was judged already."""
    try:
        return record_of(path).read_text().strip() == str(mtime_ns)
    except OSError:
        return False


def remember(path: Path, mtime_ns: int) -> None:
    """Keep that this change of the file was judged."""
    record = record_of(path)
    try:
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(f"{mtime_ns}\n")
    except OSError:
        pass


def arrived_unchanged(path: Path, mtime_ns: int) -> bool:
    """Whether the file carries an application's quarantine mark (`flags;<hex seconds>;app;id`) and
    has not changed since it arrived. No mark, or one that cannot be read, is False."""
    try:
        r = subprocess.run(["xattr", "-p", QUARANTINE, str(path)], capture_output=True, text=True, timeout=10)
        marked_s = int(r.stdout.split(";")[1], 16) if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, IndexError, ValueError):
        return False
    return marked_s is not None and mtime_ns / 1e9 <= marked_s + ARRIVING_S


class Read(NamedTuple):
    """What was read of a file that is judged by its text."""
    text: str | None
    why_unread: str | None      # why something of it could not be read, and it may not be handed on for that
    too_deep: str | None        # what is said of one that was not looked at all the way inside


class Waiting(NamedTuple):
    """A file read and waiting to be judged with others."""
    path: Path
    name: str
    changed_ns: int
    read: Read
    slot: int                   # where what is said of it stands among what is told


class Taken(NamedTuple):
    """A file this check has taken up to judge."""
    path: Path
    name: str           # the destination it is judged as
    copies: bool        # a `copies` line holds it
    changed_ns: int
    stops: int          # the checks in a row that stopped at this change of it


def left_by(log: str) -> dict[str, tuple[int, int]]:
    """{path: (change, stops)} for the files the check of this log had taken up. The log's first line is
    those files, each later one the files it was judging from then on: those of the last have one stop more."""
    lines = log.splitlines()
    try:
        left = {path: (changed_ns, stops) for path, changed_ns, stops in json.loads(lines[0])}
    except (IndexError, ValueError, TypeError):
        return {}
    judging: list[str] = []
    for line in lines[1:]:
        try:
            judging = json.loads(line)
        except ValueError:
            continue
    for path in judging:
        if path in left:
            left[path] = (left[path][0], left[path][1] + 1)
    return left


def other_checks() -> tuple[dict[str, tuple[int, int]], dict[str, int], list[tuple[Path, IO]]]:
    """(what stopped checks left, {path: change} that running checks have taken up, the logs of the stopped
    ones). A stopped check's log is returned locked, so that no other check takes it over meanwhile."""
    left: dict[str, tuple[int, int]] = {}
    running: dict[str, int] = {}
    stopped: list[tuple[Path, IO]] = []
    for log in sorted(TAKEN.glob("[!.]*")):
        try:
            handle = log.open(encoding="utf-8")
        except OSError:
            continue
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            with handle:
                running.update({path: change for path, (change, _) in left_by(handle.read()).items()})
            continue
        if not os.fstat(handle.fileno()).st_nlink:     # taken over and removed since it was listed
            handle.close()
            continue
        for path, found in left_by(handle.read()).items():
            left[path] = max(found, left.get(path, found))
        stopped.append((log, handle))
    return left, running, stopped


def open_log() -> IO | None:
    """A log for this check, locked for as long as it runs; None where none can be written. It takes its
    name once it is locked, so that no check reads it as one that stopped."""
    draft = TAKEN / f".{os.getpid()}-{time.time_ns()}"
    try:
        TAKEN.mkdir(parents=True, exist_ok=True)
        handle = draft.open("a", encoding="utf-8")
        fcntl.flock(handle, fcntl.LOCK_EX)
        os.rename(draft, draft.with_name(draft.name[1:]))
    except OSError:
        return None
    return handle


def write_log(log: IO | None, value: list) -> None:
    """Add a line to this check's log."""
    if log is None:
        return
    try:
        log.write(json.dumps(value) + "\n")
        log.flush()
    except OSError:
        pass


def settle(records: list[tuple[Path, int]], log: IO | None) -> None:
    """Keep what this check has told as judged, and let its log go."""
    for path, changed_ns in records:
        remember(path, changed_ns)
    if log is None:
        return
    with log:
        try:
            (TAKEN / Path(log.name).name[1:]).unlink(missing_ok=True)
        except OSError:
            pass


class Unsettled(Exception):
    """The file cannot be read yet, and changed too lately to tell that it is done being written."""


def held_files() -> list[Path]:
    """The files held for being unreadable while still changing."""
    try:
        return [Path(p) for p in json.loads((STATE / "handed" / HELD).read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError):
        return []


def keep_held(read: list[Path], still: list[Path]) -> None:
    """Keep the files this check still holds (`still`), and those other checks held since it read the list
    (`read`). A file it read and holds no more is let go."""
    record = STATE / "handed" / HELD
    try:
        record.parent.mkdir(parents=True, exist_ok=True)
        with kept_lists.locked(record):
            others = set(held_files()) - set(read)
            kept_lists.save(record, sorted(str(p) for p in others | set(still)))
    except OSError:
        pass


def changed_in(places: dict[Path, float], *, moved: bool) -> tuple[list[Path], dict[Path, unwalked_folders.Left]]:
    """(the files under the places that changed since the time of each, the places not looked at in full within
    WALK_S). With `moved`, the files of a folder moved there too."""
    deadline = time.monotonic() + WALK_S
    found: list[Path] = []
    cut: dict[Path, unwalked_folders.Left] = {}
    for folder, start in places.items():
        if time.monotonic() > deadline:
            cut[folder] = unwalked_folders.Left(start, begun=False)
            continue
        changed, whole = call_changes.changed_files_within([(folder, True)], start, deadline=deadline,
                                                           stamp=call_changes.change_ns, links=True)
        found += [path for path, _ in changed]
        if whole and moved:
            try:
                found.extend(moved_folder_files([folder], start, deadline))
            except TimeoutError:
                whole = False
        if not whole:
            cut[folder] = unwalked_folders.Left(start, begun=True)
    return found, cut


def moved_folder_files(folders: list[Path], since: float, deadline: float) -> Iterator[Path]:
    """The files of each folder under `folders` that may have been moved into place since `since`: moving
    a folder leaves the times of the files in it as they were, and only its own change time is new.
    A folder a file was put in has a new one too, so the files judged before are among these: the
    caller leaves them out (`judged_before`). Hidden folders and files are passed over, as
    call_changes.py passes them over. TimeoutError once `deadline` (of time.monotonic) has passed: it is
    asked at each folder, for a tree may hold nothing that moved."""
    for top in folders:
        for where, names, _ in os.walk(top):
            if time.monotonic() > deadline:
                raise TimeoutError
            names[:] = [name for name in names if not name.startswith(".")]
            for name in list(names):
                folder = Path(where) / name
                try:
                    stat = folder.lstat()
                except OSError:
                    continue
                if folder.is_symlink() or stat.st_ctime < since:
                    continue
                names.remove(name)      # everything under it is given here
                for inner, below, files in os.walk(folder):
                    if time.monotonic() > deadline:
                        raise TimeoutError
                    below[:] = [n for n in below if not n.startswith(".")]
                    linked = [n for n in below if os.path.islink(os.path.join(inner, n))]     # not walked into
                    yield from (Path(inner) / n for n in (*files, *linked) if not n.startswith("."))


def packed_refusal(name: str, path: Path, changed_ns: int, gate: handed_gate.HandedGate,
                   judged: ModuleType, outgoing: ModuleType, held_there: Callable[[Path], bool]) -> str | None:
    """What of a file the gate reads could not be read, or None; what it holds is told by the gate
    once every file is read. Raises Unsettled as refusal does."""
    # a link's file that lies beside it, or under, is judged there as itself, where a line holds it
    within = handed_contents.leads_within(path, path.parent) if path.is_symlink() else None
    unread = gate.add(name, path, follow=within is None or not held_there(path.parent / within))
    why_unread = outgoing.held_unread(judged, name, path, path, unread)
    if why_unread and time.time() - changed_ns / 1e9 < SETTLE_S:
        raise Unsettled
    return f"{name} cannot be scanned ({why_unread})" if why_unread else None


def read_to_judge(name: str, path: Path, changed_ns: int, copies: bool, judged: ModuleType,
                  outgoing: ModuleType) -> Read | None:
    """What can be read of the file, or None where it passes unread. A file that arrived from outside as it is
    passes. Under a `copies` line a file that arrived is judged too, and of what cannot be read only pictures,
    video and sound pass; without one, one that holds no words (an image) passes, and so does such a file
    inside a zip. A zip holding zips nested deeper than is opened is told under either line."""
    if not copies and not path.is_symlink() and arrived_unchanged(path, changed_ns):
        return None
    text, unread = outgoing.file_text(path, SEND_SCAN)
    if copies:
        return Read(text, outgoing.held_unread(judged, name, path, path, unread), None)
    # a zip too large to be read here may lie in a folder like this one without being handed on
    worded = [one for one in unread if not one.wordless and one.over != "zip"]
    why_unread = outgoing.why_unread(path, worded) if worded else None
    too_deep = f"a zip nested more than {outgoing.ZIP_DEPTH} deep"
    deep = f"{name} was not looked at all the way inside ({too_deep}), so what it holds is not known"
    return Read(text, why_unread, deep if any(one.why == too_deep for one in unread) else None)


def concluded(name: str, path: Path, changed_ns: int, read: Read, found: str | None) -> str | None:
    """Why the file may not be handed on, or None, `found` being what its text was found to carry. Raises
    Unsettled for a file that cannot be read and changed within SETTLE_S."""
    if not read.why_unread:
        return read.too_deep or found
    if found is None and time.time() - changed_ns / 1e9 < SETTLE_S:
        raise Unsettled
    cannot = f"{name} cannot be scanned ({read.why_unread})"
    return cannot if found is None else f"{found}\n  {cannot}"


def refusal(name: str, path: Path, changed_ns: int, copies: bool, judged: ModuleType,
            outgoing: ModuleType) -> str | None:
    """Why the file, judged alone, may not be handed on, or None. Raises Unsettled as concluded does."""
    if (read := read_to_judge(name, path, changed_ns, copies, judged, outgoing)) is None:
        return None
    found = None if read.text is None else worded_refusal(name, read.text, path)
    return concluded(name, path, changed_ns, read, found)


def worded_refusal(name: str, text: str, path: Path) -> str | None:
    """Why a text of the file at `path` may not be handed on as `name`, keys and all, or None."""
    return with_keys(name, text_refusal(name, text), text, path)


def with_keys(name: str, found: str | None, text: str, path: Path) -> str | None:
    """`found`, what the text of a file was found to carry, with what is said of a key in it."""
    import secret_check   # loaded only for a file there is to judge: most calls leave none
    status, keys = secret_check.why(name, text, path=str(path))
    if not status:
        return found
    return f"{name}: {keys}" if found is None else f"{found}\n  {name}: {keys}"


def worded_refusals(files: list[tuple[str, str, Path]], judged: ModuleType) -> list[str | None]:
    """worded_refusal of each of these (destination name, text, file), by one scan of each kind over all of
    them: only a file those could not judge, or one holding a key, is looked at again by itself."""
    try:
        refused, unjudged = judged.judge_each([(name, text) for name, text, _ in files])
    except (Exception, SystemExit):  # noqa: BLE001 -- each is then asked by itself, as a send is, which says why
        refused, unjudged = {}, set(range(len(files)))
    for at in unjudged:
        if why := text_refusal(*files[at][:2]):
            refused[at] = why
    import secret_check
    parts = [secret_check.Part(str(at), text.encode("utf-8", "replace"), str(path))
             for at, (_, text, path) in enumerate(files)]
    try:
        keyed = sorted({int(found.name) for found in secret_check.findings(parts)})
    except secret_check.CannotScan:
        keyed = range(len(files))
    for at in keyed:
        name, text, path = files[at]
        if why := with_keys(name, refused.get(at), text, path):
            refused[at] = why
    return [refused.get(at) for at in range(len(files))]


def link_refusal(name: str, path: Path, changed_ns: int, judged: ModuleType, outgoing: ModuleType) -> str | None:
    """Why a link may not be handed on under a line without `copies`, or None: the path written in it is judged,
    unless it leads to the agent's own folder, and the file it leads to. Raises Unsettled as refusal does."""
    found = [None if handed_contents.leads_to_own(path) else worded_refusal(name, os.readlink(path), path)]
    if path.is_file():
        found.append(refusal(name, path, changed_ns, False, judged, outgoing))
    return "\n  ".join(filter(None, found)) or None


def text_refusal(name: str, text: str) -> str | None:
    """Why the text of a file may not be handed on as `name`, or None."""
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8",
                                     dir=os.environ.get("TMPDIR") or None) as fh:
        fh.write(text)
    try:
        r = subprocess.run(["python3", str(SEND_SCAN), "--dest", name, "--text", fh.name],
                           capture_output=True, text=True, timeout=SEND_SCAN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return f"{name} could not be judged within {SEND_SCAN_TIMEOUT_S}s"
    finally:
        os.unlink(fh.name)
    if r.returncode == 0:
        return None
    why = (r.stderr.strip().splitlines() or ["the send scan refused it"])[-1].removeprefix("send-scan: ")
    # the word and the line each hit stands on, as a send's refusal shows them
    return why + "".join(f"\n    {line.strip()}" for line in r.stderr.splitlines() if line.startswith("    "))


def handed_reasons(event: dict, began: Callable[[], float], notes: list[str],
                   settled: list[Callable[[], None]], unchecked: list[str]) -> list[str]:
    """Why each file left for the operator that changed during the call may not be handed on, and each one a
    stopped check left. What is to be said of the files that pass is added to `notes`, and to `settled` what
    keeps the files told of as judged, for the caller to run once the reply is written. The destinations of the
    files told as ones that could not be checked are added to `unchecked`.

    A file there is something to say of stays among those being judged, in this check's log, until that reply is
    written: a check cut off before then counts one stop at it."""
    judged = load(SEND_SCAN, "send_scan")
    if not (patterns := judged.file_patterns()):
        return []
    held = held_files()
    since = began()
    has_copies = judged.has_copies_lines()

    def held_there(path: Path) -> bool:
        name = judged.file_name(path)
        return judged.file_matches(name, patterns) and judged.compares_copies(name)

    # Every file changed in any way; a line without `copies` then keeps those whose content changed.
    left = unwalked_folders.load()
    places = handed_folders.places(patterns, event, judged.file_name, left)
    late = {folder for folder, own in places if own is not None}
    starts = {folder: min(since if own is None else min(since, own), left[folder].since if folder in left else since)
              for folder, own in places}
    candidates, cut = changed_in({folder: starts[folder] for folder in unwalked_folders.in_order(list(starts), left)},
                                 moved=has_copies)
    unwalked_folders.keep(left, cut)
    if cut:
        notes.append(f"handed: looking for files left for the operator took more than {WALK_S:g} s and was cut off; "
                     f"files changed under {', '.join(map(str, sorted(cut)))} may not have been looked at; they are looked "
                     f"at again after the next call")
    left_over, running, stopped_logs = other_checks()
    todo: list[Taken] = []
    still: list[Path] = []
    for path in dict.fromkeys([*candidates, *held, *map(Path, left_over)]):
        name = judged.file_name(path)
        if not judged.file_matches(name, patterns):
            continue
        copies = has_copies and judged.compares_copies(name)
        try:
            changed_ns = call_changes.stamp_of(path, call_changes.change_ns if copies else call_changes.content_ns)
        except OSError:
            continue
        asked_since = min([since, *(starts[folder] for folder in path.parents if folder in starts)])
        found_late = any(folder in late for folder in path.parents)
        again = path in held or str(path) in left_over
        if not copies and not again and changed_ns / 1e9 < asked_since and not found_late:
            continue
        if judged_before(path, changed_ns):
            continue
        if running.get(str(path)) == changed_ns:
            if path in held:        # the other check may have just held it: it stays held
                still.append(path)
            continue
        change, stops = left_over.get(str(path), (changed_ns, 0))
        todo.append(Taken(path, name, copies, changed_ns, stops if change == changed_ns else 0))
    log = open_log() if todo else None
    write_log(log, [[str(one.path), one.changed_ns, one.stops] for one in todo])
    for old, handle in stopped_logs:
        with handle:
            if log is not None or not todo:     # what it left is in this check's log now, or done with
                with contextlib.suppress(OSError):
                    old.unlink()
    outgoing = None
    gate = None
    found = []
    told: list[tuple[Path, int]] = []       # recorded once the reply is written
    telling: list[str] = []                 # the paths of the files there is something to say of
    packed: list[str] = []
    waiting: list[Waiting] = []             # read, and to be judged together
    waiting_size = 0

    def judging(paths: list[str]) -> None:
        # those there is something to say of stay on the line; a path written twice would count two stops
        write_log(log, list(dict.fromkeys([*telling, *paths])))

    def tell(path: Path, changed_ns: int, why: str | None) -> None:
        if why:
            told.append((path, changed_ns))
            telling.append(str(path))
        else:
            remember(path, changed_ns)

    def judge_waiting() -> None:
        nonlocal waiting_size
        judging([str(one.path) for one in waiting])
        worded = [one for one in waiting if one.read.text is not None]
        whys = dict(zip((one.path for one in worded),
                        worded_refusals([(one.name, one.read.text, one.path) for one in worded], judged)))
        for one in waiting:
            try:
                why = concluded(one.name, one.path, one.changed_ns, one.read, whys.get(one.path))
            except Unsettled:
                still.append(one.path)
                continue
            found[one.slot] = why
            tell(one.path, one.changed_ns, why)
        waiting.clear()
        waiting_size = 0
        judging([])

    for path, name, copies, changed_ns, stops in todo:
        if stops >= STOPPED_CHECKS:
            unchecked.append(name)
            told.append((path, changed_ns))
            continue
        # a file left outside where it belongs is not handed on, whatever it holds
        if (listed := left_outside.entry(path)) is not None:
            # told once a change, under a record of its own: taken off the list, the file is still unjudged
            outside = Path(f"{path}#left-outside")
            if not judged_before(outside, changed_ns):
                found.append(f"not sent to {name}: it was left outside the folder it belongs to; "
                             f"{left_outside.remedy(listed)}")
                told.append((outside, changed_ns))
                telling.append(str(path))
            continue
        # a link put where a file was cleared has a path of its own to judge
        if copies and not path.is_symlink() and cleared_files.matches(path):
            remember(path, changed_ns)
            continue
        outgoing = outgoing or load(OUTGOING, "outgoing")
        judging([str(path)])
        in_gate = copies and handed_contents.takes(path)
        try:
            if in_gate:
                gate = gate or handed_gate.HandedGate(judged, outgoing)
                why = packed_refusal(name, path, changed_ns, gate, judged, outgoing, held_there)
            elif path.is_symlink():
                why = link_refusal(name, path, changed_ns, judged, outgoing)
            elif stops:
                # a check stopped at it before: judged alone, so that it takes no other file with it
                why = refusal(name, path, changed_ns, copies, judged, outgoing)
            else:
                if (read := read_to_judge(name, path, changed_ns, copies, judged, outgoing)) is None:
                    remember(path, changed_ns)
                    continue
                waiting.append(Waiting(path, name, changed_ns, read, len(found)))
                found.append(None)
                waiting_size += len(read.text or "")
                if waiting_size >= handed_gate.TEXT_BATCH_BYTES or len(waiting) >= TEXT_BATCH_FILES:
                    judge_waiting()
                continue
        except Unsettled:
            still.append(path)
            continue
        if why:
            found.append(why)
        if in_gate:
            packed.append(str(path))        # what the gate holds is judged once every file is read
            told.append((path, changed_ns))
            if why:
                telling.append(str(path))
        else:
            tell(path, changed_ns, why)
    if waiting:
        judge_waiting()
    found = [why for why in found if why]
    judging([])
    if held or still:
        keep_held(held, still)
    if gate is not None:
        judging(packed)
        with gate:
            held_back = gate.judge()
        telling += packed if held_back else []
        judging([])
        found += held_back
        passed = [name for name in gate.looked if not any(name in why for why in found)]
        if passed:
            more = f" and {len(passed) - 1} more" if len(passed) > 1 else ""
            notes.append(f"handed: inside {passed[0]}{more}, only names and part numbers were looked for in "
                         f"what is no document")
    found += [f"{name} could not be checked: the check of it stopped {STOPPED_CHECKS} times before it was through; "
              f"it is not looked at again until it changes" for name in unchecked[:handed_gate.SHOWN_FILES]]
    if len(unchecked) > handed_gate.SHOWN_FILES:
        found.append(f"and {len(unchecked) - handed_gate.SHOWN_FILES} more files could not be checked")
    settled.append(functools.partial(settle, told, log))
    if not found:
        return []
    return ["handed: a file left for the operator to hand to people carries what may not reach them. "
            "It stays where it is until it is rewritten or removed:\n" + "\n".join(f"  {why}" for why in found)]


def failed(what: str, error: Exception) -> str:
    """What is said in place of a look that failed."""
    return f"handed: the look at {what} failed ({type(error).__name__}), so it is not known to be clean"


def main() -> int:
    event = json.load(sys.stdin)
    if OFF.exists():
        return 0
    session = event.get("session_id") or "unknown"
    # when the call began is read (and that check's stamp moved) only by a check that has files to look at
    # written down only for a look that got through: one that failed begins again where it did
    handed_keeps: list[Callable[[], None]] = []
    area_keeps: list[Callable[[], None]] = []
    handed_began = functools.cache(lambda: call_changes.call_began(event, session, check="handed", keeps=handed_keeps))
    area_began = functools.cache(lambda: call_changes.call_began(event, session, check="area", keeps=area_keeps))
    # the search's result first: its marks are kept even if looking at the files fails
    passed: list[str] = []
    settled: list[Callable[[], None]] = []
    reasons = narrowed_after.reasons(event, session)
    reasons += settings_watch.reasons(event, session)   # whatever the session read and the settings say
    reasons += gate_after.reasons(event, session)
    unchecked: list[str] = []
    refused, notes = [], []
    if hand_after.active():
        # looked at first: what it lists as left outside, handed_reasons does not hand on
        refused, notes = hand_after.reasons(event, session)
        try:
            reasons += handed_reasons(event, handed_began, passed, settled, unchecked)
            settled += handed_keeps
        except Exception as error:  # noqa: BLE001 -- what the look before found is still told
            reasons.append(failed("the files left for the operator (handed)", error))
    else:
        reasons += handed_reasons(event, handed_began, passed, settled, unchecked)
        settled += handed_keeps
        # a file the checks of it stopped at too often is told now: a look that is cut off every time would
        # keep even that from being said
        if not unchecked:
            try:
                refused, notes = area_after.reasons(event, session, area_began)
                settled += area_keeps
            except Exception as error:  # noqa: BLE001 -- what the looks before found is still told
                refused = [failed("the files this call wrote into area folders (area_after)", error)]
    reasons += refused
    notes = passed + notes
    if reasons:
        print(json.dumps({"decision": "block", "reason": "\n\n".join(reasons + notes)}, ensure_ascii=False))
    elif notes:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event.get("hook_event_name", "PostToolUse"),
                                                 "additionalContext": "\n\n".join(notes)}}, ensure_ascii=False))
    sys.stdout.flush()
    for keep in settled:
        keep()
    return 0


if __name__ == "__main__":
    sys.exit(main())
