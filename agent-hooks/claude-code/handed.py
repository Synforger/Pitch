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

The same hook also runs area_after.py for a call that left a mark before it ran: the files the
code of a command wrote into an area's folders are held to that area's word list. Where
`hand-writes.txt` says `tell`, hand_after.py looks in its place, and more widely. And
narrowed_after.py for a search the guard let run with channels left out: its result is looked at for
them. And settings_watch.py for a change of the guard's settings by a session that does not write them, after every
call, and gate_after.py for a command the send gate was put into: whether it ran with it. All are told together, in one
reply. What the agent has to act on blocks the reply; a look at
an area's folders that was cut off with nothing found is only a note beside the call's result.

The looks of hand_after.py and at the files left for the operator are not made in front of the tab: as a call
returns, what cannot be told later is kept on a sheet (`noted_sheet`), and a worker apart makes the look (`look`,
after_worker.py, after_queue.py). What it finds is told after the session's next call, as the conversation stops
(the Stop event, `stopping`), or before a call that takes something out (after_settle.py); after_found.py says
who is told. Where no worker can be started or no sheet kept, and with GUARD_LOOK_IN_FRONT set, the call makes
the look itself and waits for it. The other checks named above are made in front, as is area_after.py.

Under a `copies` line a program, a zip or another packed file, a file of an app bundle, or a link, is read by
handed_gate.py (its documents in full, the rest for names and identifiers alone, which is said once it
passes), and a file `scripts/hand-over.sh` placed is not judged while it holds what was looked through
(cleared_files.py). Under a line without `copies`, a zip too large to be read here is not reported; one
that holds zips nested deeper than is opened is, as one not looked at all the way inside.

While destinations.txt cannot be read for a file, what can still be told of it is told once, and it stays held
until the table is mended and it is judged.

A change is recorded as judged once what the look found is kept (after_found.py), so a look that stops
before that judges it again when its sheet is looked at again. A look that fails is named in place of what it
would have found, beside what the other looks found; it takes none of its files for judged, and the next call's
look begins where it did, once. What the look of hand_after.py found is kept before the look at the files left for
the operator starts, which may never come back; and what a look made in front found is kept before area_after.py
runs, which may cut the hook off.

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
import functools
import hashlib
import importlib.util
import json
import math
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scanners/secrets"))
import after_found  # noqa: E402
import after_queue  # noqa: E402
import after_settle  # noqa: E402
import area_after  # noqa: E402
import area_marks  # noqa: E402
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
import session_state  # noqa: E402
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
# The most of a mark that is read: one is some 60 bytes, and one longer than this says nothing.
MARK_BYTES = 1024
# How long after its mark a file may still be the one that arrived: the application marks it when
# the download starts or ends. Over the marked files of a working Downloads folder the longest was
# 13 s. A download that takes longer is judged like any other file.
ARRIVING_S = 60.0
# How long a file that cannot be read must stay unchanged before it is reported. Two sessions saw the
# same PDF change, unreadable each time, 56 s apart before it was renamed; the same bound as
# ARRIVING_S. The variable shortens it for the tests.
SETTLE_S = float(os.environ.get("GUARD_HANDED_SETTLE_S", "60"))
HELD = "held.json"
# How many files are judged together at most (and no more text than handed_gate.TEXT_BATCH_BYTES): the word-list scan
# is given their names in one environment variable.
TEXT_BATCH_FILES = 100
# How long the call waits for this hook, from its start, whatever stage it is at: what is not done by then goes on
# apart from the tab and is told after a later call. A hook whose marks cannot be written is ended then instead.
FRONT_LIMIT_S = float(os.environ.get("GUARD_FRONT_LIMIT_S", "0.8"))
# How long that work goes on before it is given up and told.
FRONT_HARD_S = float(os.environ.get("GUARD_FRONT_HARD_S", "60"))
# How long the hook at a conversation's end takes past its wait for the looks.
STOP_EXTRA_S = 2.0
STARTED = time.monotonic()
# The call is taken to have ended as this hook started: what it takes to get to the records does not count.
ENDED = time.time()
# The name the cut-off walks of the files left for the operator are told under, once each; no area is named so.
LOOK = "*handed"
# What of a call's event a look takes: not what the call wrote or printed.
SHEET_EVENT = ("tool_name", "tool_use_id", "hook_event_name", "cwd", "duration_ms", "transcript_path")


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
    """Keep that this change of the file was judged, once what was found of it is kept (after_found.commit)."""
    after_found.once_kept(functools.partial(_write_judged, record_of(path), mtime_ns))


def _write_judged(record: Path, mtime_ns: int) -> None:
    try:
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(f"{mtime_ns}\n")
    except OSError:
        pass


def arrival_mark(path: Path) -> bytes | None:
    """The file's quarantine attribute, or None where it has none, one too long, or this system keeps none. Read in
    this process: a program started for each file of a folder took longer than judging them."""
    if sys.platform != "darwin":
        return None
    import ctypes   # loaded only where there is a file to ask about: most calls leave none
    read = ctypes.CDLL(None).getxattr
    read.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int)
    read.restype = ctypes.c_ssize_t
    mark = ctypes.create_string_buffer(MARK_BYTES)
    size = read(os.fsencode(path), QUARANTINE.encode(), mark, len(mark), 0, 0)
    return mark.raw[:size] if size > 0 else None


def arrived_unchanged(path: Path, mtime_ns: int) -> bool:
    """Whether the file carries an application's quarantine mark (`flags;<hex seconds>;app;id`) and
    has not changed since it arrived. No mark, or one that cannot be read, is False."""
    if (mark := arrival_mark(path)) is None:
        return False
    try:
        marked_s = int(mark.split(b";")[1], 16)
    except (IndexError, ValueError):
        return False
    return mtime_ns / 1e9 <= marked_s + ARRIVING_S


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
                   judged: ModuleType, outgoing: ModuleType) -> str | None:
    """What of a file the gate reads could not be read, or None; what it holds is told by the gate
    once every file is read. Raises Unsettled as refusal does."""
    unread = gate.add(name, path)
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


def handed_note(event: dict, session: str) -> dict | None:
    """What a look at the files left for the operator takes of this call: the folders, from when, until when.
    None where no line of destinations.txt names a file. A call that only reads is kept too: a folder it names goes on
    the list of those walked after each call (handed_folders.py), and no later call may name it."""
    judged = load(SEND_SCAN, "send_scan")
    if not (patterns := judged.file_patterns()):
        return None
    since = call_changes.call_began(event, session, check="handed")
    places = handed_folders.places(patterns, event, judged.file_name, unwalked_folders.load())
    return {"places": [[str(folder), own] for folder, own in places], "since": since, "until": time.time()}


def cut_off_news(session: str, cut: dict[Path, unwalked_folders.Left]) -> list[Path]:
    """The folders a walk was cut off in that the session was not told of yet; they count as told from now."""
    news = []
    for folder in sorted(cut):
        key = area_marks.AreaMark(LOOK, str(folder), "", [(folder, True)], ())
        if not area_marks.cut_off_told(session, key):
            after_found.once_kept(functools.partial(area_marks.remember_cut_off, session, key))
            news.append(folder)
    return news


def handed_reasons(noted: dict, session: str, notes: list[str], *, deadline: float = math.inf,
                   put_off: list[Path] | None = None) -> list[str]:
    """Why each file left for the operator that changed during the call may not be handed on, `noted` being what
    `handed_note` kept of the call. What is to be said of the files that pass is added to `notes`. A file not
    reached by `deadline` (of time.monotonic) is added to `put_off`, and its folder is kept for a later look."""
    judged = load(SEND_SCAN, "send_scan")
    if not (patterns := judged.file_patterns()):
        return []
    outgoing = None
    gate = None
    found: list[str | None] = []    # a file read and not yet judged holds its place with None
    held = held_files()
    still: list[Path] = []
    since, until = noted["since"], noted["until"]
    has_copies = judged.has_copies_lines()
    # Every file changed in any way; a line without `copies` then keeps those whose content changed.
    left = unwalked_folders.load()
    places = [(Path(folder), own) for folder, own in noted["places"]]
    late = {folder for folder, own in places if own is not None}
    starts = {folder: min(since if own is None else min(since, own), left[folder].since if folder in left else since)
              for folder, own in places}
    candidates, cut = changed_in({folder: starts[folder] for folder in unwalked_folders.in_order(list(starts), left)},
                                 moved=has_copies)
    unwalked_folders.keep(left, cut)
    if news := cut_off_news(session, cut):
        notes.append(f"handed: looking for files left for the operator took more than {WALK_S:g} s and was cut off; "
                     f"files changed under {', '.join(map(str, news))} may not have been looked at; they are looked "
                     f"at again after a later call")
    later: dict[Path, unwalked_folders.Left] = {}
    # recorded as judged once the look is through: one that fails part way takes none of its files for judged
    judged_files: list[tuple[Path, int]] = []
    unplaced: set[Path] = set()             # judged while the destination table could not be read for them
    waiting: list[Waiting] = []             # read, and to be judged together
    waiting_size = 0

    def judge_waiting() -> None:
        nonlocal waiting_size
        worded = [one for one in waiting if one.read.text is not None]
        whys = dict(zip((one.path for one in worded),
                        worded_refusals([(one.name, one.read.text, one.path) for one in worded], judged)))
        for one in waiting:
            try:
                found[one.slot] = concluded(one.name, one.path, one.changed_ns, one.read, whys.get(one.path))
            except Unsettled:
                still.append(one.path)
                continue
            judged_files.append((one.path, one.changed_ns))
        waiting.clear()
        waiting_size = 0

    for path in dict.fromkeys([*candidates, *held]):
        if time.monotonic() >= deadline:
            for folder in path.parents:
                if folder in starts:
                    later[folder] = unwalked_folders.Left(starts[folder], begun=True)
            if path in held:
                still.append(path)
            if put_off is not None:
                put_off.append(path)
            continue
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
        if not copies and path not in held and changed_ns / 1e9 < asked_since and not found_late:
            continue
        if judged_before(path, changed_ns):
            continue
        # changed after the call and not made by it: left for the look of the call that changed it, so that it is
        # told to the session that wrote it and not to the one whose look came first
        if path not in held and changed_ns / 1e9 > until \
                and not asked_since <= (left_outside.born(path) or 0) <= until:
            continue
        # a file left outside where it belongs is not handed on, whatever it holds
        if (listed := left_outside.entry(path)) is not None:
            # told once a change, under a record of its own: taken off the list, the file is still unjudged
            told = Path(f"{path}#left-outside")
            if not judged_before(told, changed_ns):
                found.append(f"not sent to {name}: it was left outside the folder it belongs to; "
                             f"{left_outside.remedy(listed)}")
                judged_files.append((told, changed_ns))
            continue
        # what a table that cannot be read lets be told of a file is told once a change; the file itself stays held,
        # and is judged once the table is mended
        try:
            judged.placed(name)
        except judged.Broken:
            still.append(path)
            if judged_before(Path(f"{path}#unplaced"), changed_ns):
                continue
            unplaced.add(path)
        # a link put where a file was cleared has a path of its own to judge
        if copies and not path.is_symlink() and cleared_files.matches(path):
            judged_files.append((path, changed_ns))
            continue
        outgoing = outgoing or load(OUTGOING, "outgoing")
        try:
            if copies and handed_contents.takes(path):
                # a file is told once: none may be left to a count
                gate = gate or handed_gate.HandedGate(judged, outgoing, every_name=True)
                why = packed_refusal(name, path, changed_ns, gate, judged, outgoing)
            elif path.is_symlink():
                why = link_refusal(name, path, changed_ns, judged, outgoing)
            else:
                if (read := read_to_judge(name, path, changed_ns, copies, judged, outgoing)) is None:
                    judged_files.append((path, changed_ns))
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
        judged_files.append((path, changed_ns))
    if waiting:
        judge_waiting()
    found = [why for why in found if why]
    if later:
        unwalked_folders.keep({}, later)
    if held or still:
        keep_held(held, still)
    if gate is not None:
        with gate:
            held_back = gate.judge()
        found += held_back
        passed = [name for name in gate.looked if not any(name in why for why in found)]
        if passed:
            more = f" and {len(passed) - 1} more" if len(passed) > 1 else ""
            notes.append(f"handed: inside {passed[0]}{more}, only names and part numbers were looked for in "
                         f"what is no document")
    for path, changed_ns in judged_files:
        remember(Path(f"{path}#unplaced") if path in unplaced else path, changed_ns)
    if not found:
        return []
    return ["handed: a file left for the operator to hand to people carries what may not reach them. "
            "It stays where it is until it is rewritten or removed:\n" + "\n".join(f"  {why}" for why in found)]


def noted_sheet(event: dict, session: str) -> tuple[dict | None, list[str]]:
    """(the sheet of the looks this call calls for, what could not be kept for them): None where it calls for
    none."""
    hand, failed = None, []
    if hand_after.active():
        try:
            hand = hand_after.note(event, session, ended=event.get("ended_at", ENDED))
        except Exception as error:  # noqa: BLE001 -- what cannot be kept is told, and the other checks still run
            failed.append(hand_after.failed(error))
    handed = handed_note(event, session)
    if hand is None and handed is None:
        return None, failed
    variables = after_queue.environment()
    return {"key": after_queue.key(variables), "env": variables, "session": session,
            "event": {name: event.get(name) for name in SHEET_EVENT},
            "marks": session_state.load(guard_places.marks_folder(), session)["areas"],
            "hand": hand, "handed": handed}, failed


def failed(what: str, error: Exception) -> str:
    """What is said in place of a look that failed: the error, and the guard's own file it came out of."""
    root, part, step = Path(__file__).resolve().parents[2], "", error.__traceback__
    while step is not None:
        source = Path(step.tb_frame.f_code.co_filename).resolve()
        part = f" in {source.name}" if source.is_relative_to(root) else part
        step = step.tb_next
    return (f"handed: the look at {what} failed ({type(error).__name__}){part}: {error}, "
            f"so it is not known to be clean")


def look(sheet: dict, *, limit_s: float = math.inf) -> tuple[list[str], list[str], int]:
    """(what the agent has to act on, notes, how many files were put off) of the looks a sheet asks for. Past
    `limit_s` what was not reached is put off to a later look. A look at the files left for the operator that fails
    is told beside what the other look found, and the next call's begins where it did."""
    session = sheet["session"]
    if sheet.get("front"):      # its process died: the whole check is made again (after_queue.give_back)
        return *front(sheet["event"], session), 0
    refused, notes, passed, reasons = [], [], [], []
    deadline, put_off, count = time.monotonic() + limit_s, [], 0
    if sheet["hand"] is not None:
        # looked at first: what it lists as left outside, handed_reasons does not hand on
        refused, notes, count = hand_after.look(sheet["hand"], sheet["event"], session, sheet["marks"],
                                                deadline=deadline)
        if sheet["handed"] is not None:     # the look below may not come back
            refused, notes = kept_first(session, refused, notes, sheet["env"])
    if sheet["handed"] is not None:
        try:
            with hand_after.timed("handed"):
                reasons = handed_reasons(sheet["handed"], session, passed, deadline=deadline, put_off=put_off)
            call_changes.got_through(session, check="handed")
        except Exception as error:  # noqa: BLE001 -- what the look before found is still told
            reasons = [failed("the files left for the operator (handed)", error)]
            call_changes.begin_again(session, check="handed", began=sheet["handed"]["since"])
    return reasons + refused, passed + notes, count + len(put_off)


def queued(sheet: dict) -> bool:
    """Leave the sheet to a worker. False where the call has to make its look itself."""
    if os.environ.get(after_queue.IN_FRONT):
        return False
    try:
        name = after_queue.put(sheet)
    except OSError:
        return False
    if after_queue.ensure_worker():
        return True
    if (opened := after_queue.claim(name)) is None:
        return True
    after_queue.done(name)
    os.close(opened)
    return False


def rescue(session: str) -> None:
    """Put back the sheets whose looker died, and look here at one of the session that no worker has taken for
    STUCK_S: a worker that cannot run must not leave a call unlooked at."""
    waiting = after_queue.names(after_queue.JOBS)
    if not waiting and not after_queue.names(after_queue.TAKEN):
        return
    if lost := after_queue.abandoned():
        import after_worker
        for sheet in lost:
            after_worker.not_looked_at(sheet)
    if after_queue.kinds_running():
        return
    for name in waiting:
        if time.time_ns() - int(name.partition("-")[0]) < after_queue.STUCK_S * 1e9:
            continue
        sheet = after_queue.read(after_queue.JOBS / name)
        if sheet is None or sheet["session"] != session or (opened := after_queue.claim(name)) is None:
            continue
        import after_worker
        try:
            after_worker.finish(name, sheet, wide=False)
        finally:
            os.close(opened)
    if after_queue.names(after_queue.JOBS):
        after_queue.ensure_worker()


class _Late(BaseException):
    """The time of what runs in front of the tab is over. No Exception, so that no part of the hook that goes on
    past a failure goes on past this."""


def _late(signum: int, frame: object) -> None:
    raise _Late


@contextlib.contextmanager
def ended_after(seconds: float) -> Iterator[None]:
    """Raise _Late in this process where the block has not ended after `seconds`."""
    signal.signal(signal.SIGALRM, _late)
    signal.setitimer(signal.ITIMER_REAL, max(seconds, 0.05))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)


def stopping(event: dict, session: str) -> int:
    """The conversation is about to stop: wait a little for its looks, and hold it once for what there is to act
    on. Not again while it goes on because of this."""
    if event.get("stop_hook_active") or not after_queue.any_waiting():
        return 0
    with contextlib.suppress(_Late), ended_after(after_settle.WAIT_S + STOP_EXTRA_S):
        after_settle.wait_for_session(session)
        with after_found.telling(session, only_refused=True, others=False) as (refused, notes):
            if refused:
                print(json.dumps({"decision": "block", "reason": "\n\n".join(refused + notes)}, ensure_ascii=False))
                sys.stdout.flush()
    return 0


def kept_first(session: str, found: list[str], notes: list[str],
               variables: dict[str, str]) -> tuple[list[str], list[str]]:
    """Keep what a look found, for `tell` to hand over, before a check that may not come back runs; what is still
    to be told from here where it cannot be kept."""
    try:
        after_found.keep(session, found, notes, variables)
    except OSError:
        return found, notes
    after_found.commit()
    return [], []


def front(event: dict, session: str) -> tuple[list[str], list[str]]:
    """(what the agent has to act on, notes) of what is done as the call returns: the checks of what the call was
    let do, what is kept of it for its looks, and, where none can make them apart, the looks."""
    rescue(session)
    # the search's result first: its marks are kept even if looking at the files fails
    reasons = narrowed_after.reasons(event, session)
    reasons += settings_watch.reasons(event, session)   # whatever the session read and the settings say
    reasons += gate_after.reasons(event, session)
    notes: list[str] = []
    try:
        sheet, refused = noted_sheet(event, session)
        if sheet is not None and not queued(sheet):
            found, notes, _ = look(sheet)
            if not hand_after.active():     # the look into area folders follows, and may be cut off with the hook
                found, notes = kept_first(session, found, notes, sheet["env"])
            reasons += found
    finally:
        # What was kept of the call is with the sheet now, looked at, or given up. Only a process that is killed
        # leaves it, for the check made again.
        if hand_after.active():
            hand_after.forget(event, session)
    reasons += refused
    if not hand_after.active():
        # when the call began is read only by a check that has files to look at, and written down only for one
        # that got through: one that failed begins again where it did
        keeps: list[Callable[[], None]] = []
        area_began = functools.cache(lambda: call_changes.call_began(event, session, check="area", keeps=keeps))
        try:
            refused, said = area_after.reasons(event, session, area_began)
        except Exception as error:  # noqa: BLE001 -- what the checks before found is still told
            reasons.append(failed("the files this call wrote into area folders (area_after)", error))
        else:
            reasons += refused
            notes += said
            for keep in keeps:
                keep()
    return reasons, notes


def tell(event: dict, session: str, reasons: list[str], notes: list[str]) -> None:
    """Answer the hook: what was found before this call and not yet told, then `reasons` and `notes`."""
    with after_found.telling(session) as (earlier, earlier_notes):
        reasons = earlier + reasons
        notes = earlier_notes + notes
        if reasons:
            print(json.dumps({"decision": "block", "reason": "\n\n".join(reasons + notes)}, ensure_ascii=False))
        elif notes:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event.get("hook_event_name", "PostToolUse"),
                                                     "additionalContext": "\n\n".join(notes)}}, ensure_ascii=False))
        sys.stdout.flush()


def not_looked_at(why: str) -> str:
    return f"handed: the check after this call {why}, so what the call wrote is not known to be clean"


def apart(event: dict, session: str) -> None:
    """Run `front` in a process of its own and answer within FRONT_LIMIT_S of the hook's start: with what it found
    where it is done, else with nothing of this call, which is then told after a later one."""
    variables = after_queue.environment()
    # the call without its result, which may be long, and when it returned
    call = {**{key: value for key, value in event.items() if key != "tool_response"}, "ended_at": ENDED}
    try:
        name, held = after_queue.front_mark(session, call, variables)
    except OSError:
        return bounded(event, session)      # no sheet can be kept, so nothing can be handed over
    done, ending = os.pipe()
    try:
        child = os.fork()
    except OSError:
        after_queue.done(name)
        for opened in (held, done, ending):
            os.close(opened)
        return bounded(event, session)
    if child:
        os.close(ending)
        os.close(held)
        select.select([done], [], [], max(STARTED + FRONT_LIMIT_S - time.monotonic(), 0))
        with contextlib.suppress(_Late), ended_after(STARTED + FRONT_LIMIT_S - time.monotonic() + 0.1):
            tell(event, session, [], [])
        return None
    try:
        # nothing of the call's pipes stays open here, or Claude Code waits for this process too
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for stream in (0, 1, 2):
            os.dup2(null, stream)
        low, high = sorted((held, ending))
        os.closerange(3, low)
        os.closerange(low + 1, high)
        os.closerange(high + 1, high + 64)
        try:
            with ended_after(FRONT_HARD_S):
                reasons, notes = front(event, session)
                after_found.keep(session, reasons, notes, variables)
                after_found.commit()
        except _Late:
            after_found.keep(session, [not_looked_at(f"ran past {FRONT_HARD_S:g} s")], [], variables)
        except BaseException as error:  # noqa: BLE001 -- nobody sees this process end in an error
            after_found.keep(session, [not_looked_at(f"broke ({type(error).__name__}: {error})")], [], variables)
        after_queue.done(name)
    finally:
        os._exit(0)


def bounded(event: dict, session: str) -> None:
    """`front` here, ended at FRONT_LIMIT_S and then told as not done: where nothing can be handed over."""
    try:
        with ended_after(STARTED + FRONT_LIMIT_S - time.monotonic()):
            reasons, notes = front(event, session)
    except _Late:
        reasons, notes = [not_looked_at(f"ran past {FRONT_LIMIT_S:g} s and no sheet could be kept for it")], []
    tell(event, session, reasons, notes)
    after_found.commit()


def main() -> int:
    event = json.load(sys.stdin)
    if OFF.exists():
        return 0
    session = event.get("session_id") or "unknown"
    if event.get("hook_event_name") == "Stop":
        return stopping(event, session)
    if os.environ.get(after_queue.IN_FRONT):
        reasons, notes = front(event, session)
        tell(event, session, reasons, notes)
        after_found.commit()
    else:
        apart(event, session)
    return 0


if __name__ == "__main__":
    sys.exit(main())
