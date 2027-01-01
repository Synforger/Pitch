"""Files that changed in an area's folders during a call, held to that area's word list once the call has run.

Called by handed.py after each tool call. A command that runs code (a script from a file, `python3 -c`,
a heredoc) writes what the code makes of what it reads, and none of that is in the command line:
area-guard.py can judge the words the line and the code hold before the call (area_words_refusal),
not the text a script builds from the agent's notes. The same holds for a copy of a file
(`cat notes > file`, `cp`, `tee`). So when it let such a call through it left a mark
(area_marks.leave) naming the area and the places in its folder the call may write into: the folder
a path names (in full), the folder of a file it names (all that is under it for code, only the files
in it for a copy), or, for code that does not say where it writes (or that was not read), the
session's work folder (in full). A folder inside the area that the session may not read (an area of
its own) is never looked at, and none of its files is named. Here, for a call with a mark only, every
file in those places that changed during the call (call_changes) is read for the words of the area's
own list (`<area>.txt`, the words that area's readers must not meet), and the agent is told which
files hold such words and in which list. The words themselves are not printed. A file that is gone when the scan comes to read it is not told, and
not counted among those that could not be read. The files stay where they are:
the guard only observes, and the agent rewrites or removes them.

Looking takes at most CHECK_LIMIT_S, the walk of the folders at most WALK_LIMIT_S of it. A call with
marks for more than one area has the places of each walked for WALK_LIMIT_S of their own, so that one
large folder does not leave the next unwalked, and the time of each walk after the first is added to
CHECK_LIMIT_S. A folder too large to look at in that time is not called clean: the agent is told that
not all of it was looked at (how many files were looked at, how many of them had changed and were held
to the list, and where the rest is). Where nothing was found in what was looked at, that is a note and
not an error: there is nothing to rewrite, and an error would read like a word that was found. That a
look was cut off is told once to a session for the same places (area_marks.cut_off_told): the next
call there would only say it again. What a command left running writes after its call has ended is
seen by the next call that looks at the same place: the start of the look is this check's own
(call_changes), which the calls it does not look after do not move. The files those calls put in the folders
are not this call's: every call of every session is recorded when it has run, with the session's work
folder (call_records), and a file whose change time is in a call of this session that left no mark (a
library unpacked by it, whatever modification time the archive gave) is left out. A file named in the
notice whose change time is in no call of this session but in a call of another session that works in a
folder that holds the file and lies in the folder of the area looked at (a session that works above it writes
anywhere in it, so its calls say nothing of a file there) is told with a word that says it was changed while
another session working in the area ran a call: nothing is left out for it and the number of files named does
not change. One a command left running put there between two calls is told as before.

A file in an agent's own folder (`<platform root>/agents/`, its notes) or in the platform's settings
(`<platform root>/config/`, read by the tools) is not held to the list, as before a write: those
folders are not walked (guard_places.own_folders). Each change of a file is judged once per
area (area_marks). The `.git` file of a worktree that git's record names back is not held to the list either
(is_worktree_pointer, which hand_after.py asks too).

A binary file of BIG_FILE_BYTES or more whose first bytes name a form that keeps no text in it as it
is (UNREADABLE_FORMS: a video, a sound, an image, a compressed stream; also a NumPy array whose dtype is
a number) is left out before anything is counted or scanned: reading it took the whole look, and the
files of text the same call wrote were left unlooked at. A big binary file of any other form (a tar
archive, a database, a zip, a PDF, an HDF5 file, a NumPy array of strings or objects: each keeps text
in it) is held to the list, but after the files of text and the small files of the call, and alone in
its scan, so that those are looked at first; a file it leaves unlooked at is counted in the notice that
the look was cut off. A file of text is held to the list at any size.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from types import MappingProxyType

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import call_changes  # noqa: E402
import call_records  # noqa: E402
import guard_places  # noqa: E402
from area_marks import (AreaMark, UNNAMED_CALL, cut_off_told, judged_before, keep_unlooked, remember,  # noqa: E402
                        remember_cut_off, take, take_unlooked)
from path_forms import holds, holds_below, resolved  # noqa: E402

ANON_SCAN = Path(__file__).resolve().parents[2] / "scanners/words/anon-scan.sh"
# The names of the files a key scan is given ride on its command line, which the system holds to about a
# megabyte together with the environment.
SCAN_BATCH_CHARS = 100_000
# What the scan prints on stderr, with exit code 2, when it was given paths and none of them was a file.
NOTHING_SCANNED = "anon-scan: nothing scanned"
# One scan starts a process and loads the word list (about 0.1 s) and then reads each file (about
# 4.5 ms: 2,000 small files took 9.2 s). A batch this size takes under half a second, so a look that
# runs out of time wastes at most that much of work in the batch it stops in.
SCAN_BATCH_FILES = 100
SHOWN_FILES = 8
# The two files by which git and a worktree name each other hold one line each, a path. The size is twice the longest
# path of a system.
ONE_LINE = re.compile(rb"[^\r\n]+\n?")
GITDIR = b"gitdir: "
POINTER_BYTES = 8192
# What a file's line says of a file changed while another session working in the area ran a call.
OTHER_SESSION_NOTE = "changed while another session working in this area ran a call"
# How long the places of one mark may be walked, and how long the whole look (the walk and the scan
# of what it found) may take, not counting the walks of a call's further marks. The agent waits for the
# look after every call that left a mark, so it is kept short: 2 s for the walk (46,000 files take
# 0.2 s, so only a far larger folder reaches it) and 2 s more for the scan, which holds some 400
# files. A call returns within about 0.3 s of the whole limit (the hook's start and the last scan's
# stop). The variables shorten them for the tests.
WALK_LIMIT_S = float(os.environ.get("GUARD_AREA_WALK_LIMIT_S", "2"))
CHECK_LIMIT_S = float(os.environ.get("GUARD_AREA_CHECK_LIMIT_S", "4"))
# A file this large or larger is a big one. The scan reads a binary file at some 13 MB/s (64 MB of random
# bytes took 4.9 s on a machine at a load of 25 on 8 cores), so a call that writes a few hundred
# megabytes used the whole look on one file and left the files of text after it unlooked at. 8 MiB is
# 0.6 s of that, under a sixth of the look: a binary file below it is read as before (a path or a name
# a build wrote into it is a run of text in it); a text file is read at any size.
BIG_FILE_BYTES = 8 << 20
# Whether a big file is binary is git's own test (and the one scanners/words/_internal/scan_files.pl
# makes): a NUL in its first BINARY_PROBE_BYTES.
BINARY_PROBE_BYTES = 8000
# The forms of a big file that keep no text in it as it is, from its first bytes: each is (the
# bytes at an offset it holds, ...) and the name of the form. A word of the list is not in them as
# the agent wrote it, so a big file of one is not read. A tar archive, a SQLite database, a zip, a PDF,
# a pickle and an HDF5 file are not here: the text put in one stays in it as it is, and the scan reads
# it. A NumPy array is told by its dtype (NUMPY_MAGIC, NUMERIC_DTYPE), not by its first bytes.
NUMPY_MAGIC = b"\x93NUMPY"
# A NumPy array keeps no text in it as it is when its dtype is a number: `descr` in the ASCII header at
# its start is a byte order (`<`, `>`, `|`, or none) and a kind of number (`f` float, `i` and `u`
# integer, `b` bool, `c` complex) and a width (`<f8`). A dtype `S` or `U` keeps its text, and `O`
# is a pickle; a dtype made of fields (`descr` is a list) or any other kind is read.
NUMERIC_DTYPE = re.compile(rb"'descr':\s*'[<>|=]?[fiubc]\d+'")
UNREADABLE_FORMS: tuple[tuple[tuple[tuple[int, bytes], ...], str], ...] = (
    (((4, b"ftyp"),), "ISO base media: MP4, MOV, M4A, HEIC"),
    (((0, b"\x1a\x45\xdf\xa3"),), "Matroska, WebM"),
    (((0, b"RIFF"), (8, b"AVI ")), "AVI"),
    (((0, b"RIFF"), (8, b"WAVE")), "WAVE"),
    (((0, b"RIFF"), (8, b"WEBP")), "WebP"),
    (((0, b"ID3"),), "MP3 with a tag"),
    (((0, b"fLaC"),), "FLAC"),
    (((0, b"\x89PNG\r\n\x1a\n"),), "PNG"),
    (((0, b"\xff\xd8\xff"),), "JPEG"),
    (((0, b"GIF87a"),), "GIF"),
    (((0, b"GIF89a"),), "GIF"),
    (((0, b"II*\0"),), "TIFF, little endian"),
    (((0, b"MM\0*"),), "TIFF, big endian"),
    (((0, b"\x1f\x8b"),), "gzip"),
    (((0, b"\xfd7zXZ\0"),), "xz"),
    (((0, b"\x28\xb5\x2f\xfd"),), "Zstandard"),
    (((0, b"BZh"),), "bzip2"),
)


def reasons(event: dict, session: str, began: Callable[[], float]) -> tuple[list[str], list[str]]:
    """What to tell the agent about the files that changed in an area's folders during this call: (what
    it has to act on, one paragraph per area where a file holds a word of its list or could not be
    read; the notes, one per area whose places were too large to look at in full and where nothing was
    found). Both are empty when the call left no mark, wrote nothing there, or wrote nothing that
    carries such a word."""
    marks = take(session, event.get("tool_use_id") or UNNAMED_CALL)
    call_records.record(event, session, marked=bool(marks))
    if not marks:
        return [], []
    if not ANON_SCAN.is_file():
        return [], []
    since = began()
    records = call_records.load(session, since=since)
    check_deadline = time.monotonic() + CHECK_LIMIT_S
    unwalked = guard_places.own_folders()
    refused, notes = [], []
    for at, mark in enumerate(marks):
        tally = call_changes.Tally()
        walk_started = time.monotonic()
        changed, walked = call_changes.changed_files_within(
            mark.walks, since, hidden=True, deadline=walk_started + WALK_LIMIT_S, skipping=mark.skips + unwalked,
            stamp=call_changes.change_ns, tally=tally, arrived_since=call_changes.call_started(event),
            earlier_calls=records.earlier)
        if at:
            check_deadline += time.monotonic() - walk_started
        found, cut = _judged(session, mark, changed, walked, tally.files, check_deadline,
                             records.during_other_in(resolved(mark.folder)))
        if found:
            refused.append("\n".join(part for part in (found, cut) if part))
        elif cut:
            notes.append(f"{cut}\nNothing found in what was looked at holds such a word: this is a note, not a finding.")
    return refused, notes


def _judged(session: str, mark: AreaMark, changed: list[tuple[Path, int]], walked: bool, seen_count: int,
            deadline: float, during_other: Callable[[Path], bool]) -> tuple[str, str]:
    """(why the files of `changed` in the mark's places may not stay there; that not all of them
    were looked at: the walk did not reach them all, `walked` False after `seen_count` files, or
    `time.monotonic()` passed `deadline` before the changed ones were all held to the list). Each is
    empty when there is nothing of it to say. A file `during_other` says was changed while another session
    working in the area ran a call is told with a word that says so."""
    carried, unchanged = _carried(session, mark)
    # A file an earlier look left that has not changed since is that call's, though it changed close
    # enough to this call's start to fall in its window; one that has changed since is this call's when
    # its walk found it, and stays carried when it did not.
    mine = {path: changed_ns for path, changed_ns in changed
            if _in_places(path, mark) and path not in unchanged and not judged_before(mark.area, path, changed_ns)}
    # A big file of a form that keeps no text in it as it is is not held to the list: it counts as judged
    # (each change once) and is in none of the numbers of a cut-off notice. A big binary file of another
    # form is held to it last.
    heavy: set[Path] = set()
    for path, changed_ns in {**carried, **mine}.items():
        kind = weight(path)
        if kind == UNREADABLE or is_worktree_pointer(path):
            remember(mark.area, path, changed_ns)
            mine.pop(path, None)
            carried.pop(path, None)
        elif kind == HEAVY:
            heavy.add(path)
    counts, unread, left = (_scan(mark, _in_order(mark, mine, carried, heavy), deadline, heavy)
                            if mine or carried else ({}, set(), set()))
    every = {**carried, **mine}
    for path, changed_ns in every.items():
        if path not in unread and path not in left:
            remember(mark.area, path, changed_ns)
    keep_unlooked(session, mark.area, [(path, every[path]) for path in [*carried, *sorted(mine, key=mine.__getitem__)]
                                       if path in left])
    name = Path(mark.words).name
    lines = [f"{path}: {count} place{'s' if count > 1 else ''} hold a word of {name}{_noted(path, during_other)}"
             for path, count in counts.items()]
    lines += [f"{path}: could not be read for {name}, so it is not known to be clean{_noted(path, during_other)}"
              for path in unread]
    # every file: each is judged once, so one left to a count would not be told again
    found = (f"area-guard: during this call files changed in {mark.folder}, in {mark.area}, and hold a word "
             f"{mark.area}'s readers must not meet ({name}); this call may have written them, or another hand "
             f"changed them at the same time. The file stays where it is until it "
             f"is rewritten or removed:" + "".join(f"\n  {line}" for line in lines)) if lines else ""
    # A walk cut off says the same of the same places at every call, so a session is told it once; a scan
    # cut off before this call's own files were all held is told at every call it happens in. The files an
    # earlier look left are held quietly in the time that remains: a word found in one is told, and
    # running out of time before them is not.
    cut = ""
    own_left = [path for path in mine if path in left]
    if own_left:
        cut = _cut_off_notice(mark, name, walked=walked, seen_count=seen_count, found_count=len(mine), left=own_left)
    elif not walked and not cut_off_told(session, mark):
        remember_cut_off(session, mark)
        cut = _cut_off_notice(mark, name, walked=walked, seen_count=seen_count, found_count=len(mine), left=[])
    return found, cut


def _noted(path: Path, during_other: Callable[[Path], bool]) -> str:
    """The word added to the line of a file that was changed while another session working in the area ran a
    call: its writer may be that session. The session and its folder are not named."""
    return f" ({OTHER_SESSION_NOTE})" if during_other(path) else ""


UNREADABLE, HEAVY, LIGHT = "unreadable", "heavy", "light"


def weight(path: Path) -> str:
    """`UNREADABLE` for a binary file of BIG_FILE_BYTES or more whose first bytes name a form of
    UNREADABLE_FORMS, `HEAVY` for another big binary file, `LIGHT` for every other file (a text file of
    any size, a file below BIG_FILE_BYTES, one that cannot be read: the scan says so of it)."""
    try:
        if path.stat().st_size < BIG_FILE_BYTES:
            return LIGHT
        with path.open("rb") as opened:
            head = opened.read(BINARY_PROBE_BYTES)
    except OSError:
        return LIGHT
    if b"\0" not in head:
        return LIGHT
    if head.startswith(NUMPY_MAGIC):
        return UNREADABLE if _numeric_array(head) else HEAVY
    # a text file that merely starts with the letters of a header (`ID3`, `BZh`) is not of its form
    if any(all(head[at:at + len(magic)] == magic for at, magic in form) for form, _ in UNREADABLE_FORMS):
        return UNREADABLE
    return HEAVY


def is_worktree_pointer(path: Path) -> bool:
    """Whether the file is the `.git` that `git worktree add` leaves at the root of a worktree: a plain file of one
    line, `gitdir: <folder>`, whose folder holds git's record of the worktree, a `gitdir` file that names this `.git`
    back. No commit and no push takes it, and the worktree is broken once it is removed, so no word of a list is
    looked for in it. A `.git` written by hand, a copy of another worktree's and a submodule's are named back by no
    record."""
    if path.name != ".git" or (pointed := _only_line(path)) is None or not pointed.startswith(GITDIR):
        return False
    try:
        record = path.parent / os.fsdecode(pointed[len(GITDIR):])
        named = _only_line(record / "gitdir")
        # git writes either path from where its file stands where it is told to use relative ones
        return named is not None and os.path.realpath(record / os.fsdecode(named)) == os.path.realpath(path)
    except (OSError, ValueError):
        return False


def _only_line(path: Path) -> bytes | None:
    """The line of a plain file that holds one line and no more, without its end; None for any other file."""
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return None
        with path.open("rb") as held:
            content = held.read(POINTER_BYTES + 1)
    except (OSError, ValueError):
        return None
    if len(content) > POINTER_BYTES or ONE_LINE.fullmatch(content) is None:
        return None
    return content.removesuffix(b"\n")


def _numeric_array(head: bytes) -> bool:
    """Whether the header of the NumPy array that starts `head` names a dtype of numbers. The header is
    ASCII and ends with a newline, its length two bytes after the version for version 1 and four for the
    others; one that `head` does not hold whole is not told."""
    if len(head) < 12:
        return False
    length_size = 2 if head[6] == 1 else 4
    end = 8 + length_size + int.from_bytes(head[8:8 + length_size], "little")
    header = head[8 + length_size:end]
    # NumPy reads the header as a dict literal, where a key written twice takes its last value: a
    # header that names `descr` more than once is not told by its first.
    return end <= len(head) and header.count(b"'descr'") == 1 and NUMERIC_DTYPE.search(header) is not None


def _carried(session: str, mark: AreaMark) -> tuple[dict[Path, int], set[Path]]:
    """The files an earlier look of the session in this area did not reach that are still there, still in
    a folder the session may read and not judged since, with their change time now; and which of them
    have not changed since that look found them."""
    carried, unchanged = {}, set()
    for path, kept_ns in take_unlooked(session, mark.area).items():
        try:
            changed_ns = call_changes.change_ns(path.stat())
        except OSError:
            continue
        if not any(holds_below(skipped, path) for skipped in mark.skips) \
                and not guard_places.in_own_folder(path) and not judged_before(mark.area, path, changed_ns):
            carried[path] = changed_ns
            if kept_ns is None or kept_ns == changed_ns:
                unchanged.add(path)
    return carried, unchanged


def _in_order(mark: AreaMark, mine: dict[Path, int], carried: dict[Path, int], heavy: set[Path]) -> list[Path]:
    """The files to hold to the list, in the order a scan cut off by time should reach them: those the
    command names as written, then the rest of this call's, newest first, then those an earlier look left;
    the big binary files of `heavy`, which take the time of many files, after all of the others."""
    named = [path for path in mark.named if path in mine]
    rest = sorted((path for path in mine if path not in named), key=mine.__getitem__, reverse=True)
    ordered = list(dict.fromkeys([*named, *rest, *(path for path in carried if path not in mine)]))
    return [*(path for path in ordered if path not in heavy), *(path for path in ordered if path in heavy)]


def _cut_off_notice(mark: AreaMark, name: str, *, walked: bool, seen_count: int, found_count: int,
                    left: list[Path]) -> str:
    """The paragraph that says looking at the mark's places was cut off: how many files were looked at,
    how many of those that changed were held to the list (all but `left`), and where the rest is: the
    places of a walk that did not finish, and the folders of the files left."""
    if left:
        slow, limit_s = f"holding what changed there to {name}", CHECK_LIMIT_S
        more = "" if walked else ", and looking for the changed files was cut off too, so there may be more"
    else:
        slow, limit_s = "looking for what changed there", WALK_LIMIT_S
        more = ", so there may be more changed files than these"
    # a place inside a folder the session may not read is not named
    places = [] if walked else [folder for folder, _ in mark.walks
                                if not any(holds(skipped, folder) for skipped in mark.skips)]
    # every folder a walk did not finish is named: that it was cut off is told once, and one left to a count would
    # never be. The folders of the files left are looked at again, so those may be counted.
    places = list(dict.fromkeys(map(str, places)))
    parents = [folder for folder in dict.fromkeys(map(str, sorted(path.parent for path in left)))
               if folder not in places]
    shown = places + parents[:SHOWN_FILES] + ([f"... and {len(parents) - SHOWN_FILES} more"]
                                              if len(parents) > SHOWN_FILES else [])
    return (f"area-guard: this call may have changed files in {mark.folder}, in {mark.area}, but {slow} took "
            f"longer than {limit_s:g}s and was cut off. Files looked at: {seen_count}; of the {found_count} files "
            f"that changed there {found_count - len(left)} were held to {name}, the rest were not looked at{more}. "
            f"Check the files it wrote there yourself, or write fewer files into a smaller folder. "
            f"Not looked at in full:" + "".join(f"\n  {place}" for place in shown))


def _in_places(path: Path, mark: AreaMark) -> bool:
    """Whether the file is in one of the mark's places (under a folder looked at in full, or in a folder
    looked at for the files in it) and in no folder the session may not read."""
    return any(path.parent == folder or (deep and folder in path.parents) for folder, deep in mark.walks) \
        and not any(holds_below(skipped, path) for skipped in mark.skips)


def _scan(mark: AreaMark, files: list[Path], deadline: float, heavy: set[Path]) -> tuple[dict[Path, int], set[Path], set[Path]]:
    """(how many places of each file hold a word of the list, the files that could not be read, the
    files not looked at because `time.monotonic()` passed `deadline`)."""
    hits: dict[Path, int] = {}
    unread: set[Path] = set()
    groups = batches(files, heavy)
    for at, batch in enumerate(groups):
        scanned = _scan_batch(mark, batch, deadline - time.monotonic())
        if scanned is None:
            return hits, present(unread), {path for rest in groups[at:] for path in rest}
        found, missed = scanned
        hits.update(found)
        unread |= missed
    return hits, present(unread), set()


def present(files: set[Path], held: Mapping[Path, tuple[int, int]] = MappingProxyType({})) -> set[Path]:
    """The files of `files` that are there now. One that is gone (nor the folder it was in) has nothing left to
    read: taken away while a check was at work, it is not one the check failed to read. One that cannot
    be looked at for another reason (no right to) is there. A file whose (device, inode) `held` gives, as it was
    listed, is gone only where it is nowhere on its volume either: moved, it is there."""
    kept = set()
    for path in files:
        try:
            path.stat()
        except FileNotFoundError:
            if path not in held or _removed(path, *held[path]):
                continue
        except OSError:
            pass
        kept.add(path)
    return kept


#: Where a macOS volume answers for a file by its numbers: `<BY_NUMBER>/<device>/<inode>`.
BY_NUMBER = "/.vol"


def _removed(path: Path, device: int, inode: int) -> bool:
    """Whether the file that was at `path` with these numbers is nowhere on its volume. Only a file system that finds
    a folder still standing above `path`, on the same device, by its numbers is believed to find nothing: one that
    answers for no number would say the same of a file moved away. False wherever that cannot be asked."""
    for folder in path.parents:
        try:
            standing = folder.stat()
            if standing.st_dev != device:
                continue
            if os.stat(f"{BY_NUMBER}/{device}/{standing.st_ino}").st_ino != standing.st_ino:
                return False
            break
        except FileNotFoundError:
            if os.path.lexists(folder):
                return False     # the folder stands and is not found by its numbers
        except OSError:
            return False
    else:
        return False
    try:
        os.stat(f"{BY_NUMBER}/{device}/{inode}")
    except FileNotFoundError:
        return True
    except OSError:
        pass
    return False


def batches(files: list[Path], heavy: set[Path]) -> list[list[Path]]:
    """The files in groups of SCAN_BATCH_FILES at most, whose names fit one command line;
    each file of `heavy` alone in one, since a scan that runs out of time loses all it holds, and the
    files that come before it must not be lost with it."""
    batches: list[list[Path]] = [[]]
    size = 0
    for path in files:
        if batches[-1] and (len(batches[-1]) >= SCAN_BATCH_FILES or size + len(str(path)) > SCAN_BATCH_CHARS
                            or path in heavy or batches[-1][-1] in heavy):
            batches.append([])
            size = 0
        batches[-1].append(path)
        size += len(str(path)) + 1
    return batches


def _scan_batch(mark: AreaMark, files: list[Path], timeout_s: float) -> tuple[dict[Path, int], set[Path]] | None:
    """(how many places of each file hold a word, the files that could not be read), or None when the
    scan did not finish within `timeout_s`. An archive with a word in a file of it counts as one place."""
    if timeout_s <= 0:
        return None
    try:
        r, said = run_scan(mark.words, files, timeout_s)
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return {}, set(files)
    if r.returncode == 0:
        return {}, set()
    # exit 2 and "nothing scanned": every file of the batch was gone (or no file) when the scan came to
    # it; a file taken away before it was read has nothing left to tell, as `present` holds below
    if r.returncode == 2 and NOTHING_SCANNED in r.stderr:
        return {}, set()
    hits = {path: len(at) or 1 for path, (flags, at) in said.items() if "h" in flags or "m" in flags}
    unread = {path for path, (flags, _) in said.items() if "u" in flags or "x" in flags}
    # a scan that failed and says no file: it judged none of them
    return hits, unread or (set() if hits else set(files))


def run_scan(words: str | None, files: list[Path], timeout_s: float,
             cwd: Path | None = None) -> tuple[subprocess.CompletedProcess, dict[Path, tuple[str, list[int]]]]:
    """One run of the word scan over `files`, with the list `words`; with none, the list the scan picks
    for the folder `cwd` (the one the repository there is committed with). The run, and its report
    (read_report)."""
    env = {**os.environ, "ANON_SHOW_MATCH": "1"}
    env.pop("ANON_WORDS_FILE", None)
    if words is not None:
        env["ANON_WORDS_FILE"] = words
    return run_reporting(["bash", str(ANON_SCAN)], files, timeout_s, on_input=True, env=env, cwd=cwd)


def run_reporting(command: list[str], files: list[Path], timeout_s: float, *, on_input: bool = False,
                  env: dict[str, str] | None = None,
                  cwd: Path | None = None) -> tuple[subprocess.CompletedProcess, dict[Path, tuple[str, list[int]]]]:
    """Run a scan of `files` that writes what it says of each to a descriptor (`--report-fd`), the files named
    after the command, or NUL-separated on its standard input where `on_input`. The run, and the report read."""
    import tempfile   # loaded where it is used: most calls scan nothing
    names = [str(path) for path in files]
    with tempfile.TemporaryFile() as report:
        run = subprocess.run([*command, "--report-fd", str(report.fileno()), *([] if on_input else names)],
                             input="".join(f"{name}\0" for name in names) if on_input else None,
                             capture_output=True, text=True, errors="surrogateescape", timeout=timeout_s, env=env,
                             cwd=cwd, pass_fds=(report.fileno(),))
        report.seek(0)
        return run, read_report(report.read().decode("ascii", "replace"), files)


def read_report(report: str, files: list[Path]) -> dict[Path, tuple[str, list[int]]]:
    """What a scan says of the files it was given, from its report: `<number of the file, from 0> <flags> <lines>`
    a line, then `end` (scanners/words/_internal/scan_files.pl, scanners/secrets/secret-scan.py). By file, the
    flags (`h` places were named, `u` it could not be read, `m` places were named in a member of an archive, `x` a
    member could not be read) and the numbers of the lines, 0 for a place that is no line. Empty where the report
    is not whole: it answers for no file."""
    if not report.endswith("\nend\n"):
        return {}
    answers = {}
    for line in report.split("\n")[:-2]:
        number, flags, at = line.split(" ")
        answers[files[int(number)]] = ("" if flags == "-" else flags,
                                       [] if at == "-" else [int(one) for one in at.split(",")])
    return answers
