"""The list of files a session left where they do not belong (the "left outside" list).

hand_after.py puts a file here when a session that read inside a boundary wrote it outside that
boundary: into another boundary, or into a repository that publishes outside every boundary. What is
listed is not committed (git-hooks, `--check`), not pushed (git-hooks, `--check-sent`), not handed on
(handed.py) and not read by another session that names it (area-guard.py). A file is the own of the tab that
left it, which may then remove and read it, only where one of that tab's calls made it: a file that was there
before is to be put back as it was, not removed.

    python3 left_outside.py --check <path>...   exit 1 when any of them is listed, else 0
    python3 left_outside.py --check-sent <rev>...   the same of the files the commits of `git log <rev>...` touch,
        in the work tree it is run in; exit 1 as well where git cannot say which they are
    python3 left_outside.py --clear <path>      take a wrong entry off; the guard's own tab only

A record goes when its file is gone, or when the file is back to what git holds: tracked, neither
the work tree nor the index differs from HEAD, and its content is not the content that was listed (a
listed file that was committed stays listed). The records sit under the marks folder, which no
session writes. Imported by the entry guard on every call, so what only a listed file asks for (hashlib, subprocess) is
imported where it is used.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Iterable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402
from path_forms import resolved  # noqa: E402

LEDGER = guard_places.marks_folder() / "left-outside"
# The tab a conversation runs in, where a client says it.
TAB = "PWA_SID"
USAGE = "usage: left_outside.py --check <path>... | --check-sent <rev>... | --clear <path>"
# What git sets for a hook. With them a `git -C <folder>` takes that folder for the top of the work tree.
HOOK_VARIABLES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR")
# statx(2): "relative to the current folder", the mask bit of the creation time, the size of its answer and where
# the creation time lies in it.
AT_FDCWD = -100
STATX_BTIME = 0x800
STATX_BYTES = 256
STATX_BTIME_AT = 80


def note(path: str | os.PathLike, session: str, marks: Iterable[str], *, born_here: bool, was_there: bool,
         untold: bool) -> bool:
    """List the file as left outside by `session`, which had read inside `marks`. `born_here`: the file was
    created during a call of the session; `was_there`: the path held a file before this call; `untold`: the
    change lies in no call of the session, so who made it cannot be told. Listed already by another tab, it
    holds both and is nobody's own from here on. A file in an agent's own folder or in the guard's and the
    platform's settings is never listed, nor is what is no file. Returns whether the record keeps the file as
    one the writer made."""
    real = resolved(path)
    digest = _digest(real)
    if digest is None or guard_places.in_own_folder(real) or _in_settings(real):
        return False
    before = _read(_record(real))
    mixed = before is not None and (bool(before.get("mixed")) or not _same_writer(before, session))
    created = born(real)
    if before is None:
        made = born_here and not was_there and not untold
    else:
        # once not the writer's own it never becomes so while listed; made by it, it stays so while it is
        # the same file or another call of the writer makes it anew (an edit that renames over it)
        made = bool(before.get("made")) and not mixed and not untold \
            and (born_here or created == before.get("born"))
    _save(real, {"path": str(real), "session": session, "tab": os.environ.get(TAB),
                 "marks": sorted(set(marks) | set(before["marks"] if mixed else ())), "digest": digest,
                 "mixed": mixed, "made": made, "born": created, "at": time.time()})
    return made


def changed_by(path: str | os.PathLike, session: str) -> None:
    """A call of `session` changed the file: listed by another tab, it is nobody's own from here on."""
    real = resolved(path)
    found = _read(_record(real))
    if found is not None and not found.get("mixed") and not _same_writer(found, session) \
            and _digest(real) != found.get("digest"):
        _save(real, {**found, "mixed": True})


def born(path: Path) -> float | None:
    """When the file at `path` was created, in seconds, or None where the system does not say."""
    try:
        stat = path.stat()
    except OSError:
        return None
    at = getattr(stat, "st_birthtime", None)
    return at if at is not None else _statx_born(path)


def empty() -> bool:
    """Whether nothing is listed."""
    try:
        with os.scandir(LEDGER) as records:
            return next(records, None) is None
    except FileNotFoundError:
        return True
    except OSError:
        return False


def entry(path: str | os.PathLike) -> dict | None:
    """The record of the file (`path`, `session`, `tab`, `marks`, `digest`, `mixed`, `made`, `born`, `at`), or
    None when it is not listed. A record whose file is gone or back to what git holds is removed here."""
    real = resolved(path)
    record = _record(real)
    if (found := _read(record)) is None:
        return None
    if not real.is_file() or _back_in_git(real, found.get("digest")):
        record.unlink(missing_ok=True)
        return None
    return found


def own(path: str | os.PathLike, session: str) -> bool:
    """Whether the file is listed, `session` or its tab is the one that left it and made it, and it holds what
    that one put there: not changed since it was listed, and never by another."""
    found = entry(path)
    return found is not None and bool(found.get("made")) and not found.get("mixed") \
        and _same_writer(found, session) and _digest(resolved(path)) == found.get("digest")


def remedy(found: dict) -> str:
    """What the writer of a listed file is to do with it, from its record."""
    if found.get("made"):
        return "remove it, or move it into the folder of the work it belongs to"
    return "put back what it held before, and do not remove it: it is not known to be a file its writer made"


def _same_writer(found: dict, session: str) -> bool:
    """Whether the record is of this conversation, or of this tab, whose conversations follow one another."""
    tab = os.environ.get(TAB)
    return found.get("session") == session or bool(tab) and found.get("tab") == tab


def _read(record: Path) -> dict | None:
    try:
        return json.loads(record.read_text())
    except (OSError, ValueError):
        return None


def _statx_born(path: Path) -> float | None:
    """The creation time where `os.stat` gives none (Linux), asked of statx(2)."""
    import ctypes   # loaded where it is used: only a system with no st_birthtime comes here
    statx = getattr(ctypes.CDLL(None), "statx", None)
    if statx is None:
        return None
    buffer = ctypes.create_string_buffer(STATX_BYTES)
    if statx(AT_FDCWD, os.fsencode(path), 0, STATX_BTIME, buffer) != 0:
        return None
    given = int.from_bytes(buffer.raw[:4], sys.byteorder)
    if not given & STATX_BTIME:
        return None
    seconds = int.from_bytes(buffer.raw[STATX_BTIME_AT:STATX_BTIME_AT + 8], sys.byteorder, signed=True)
    nanoseconds = int.from_bytes(buffer.raw[STATX_BTIME_AT + 8:STATX_BTIME_AT + 12], sys.byteorder)
    return seconds + nanoseconds / 1e9


def _save(real: Path, found: dict) -> None:
    record = _record(real)
    record.parent.mkdir(parents=True, exist_ok=True)
    scratch = record.with_name(f"{record.name}.{os.getpid()}")
    scratch.write_text(json.dumps(found))
    scratch.replace(record)


def _record(real: Path) -> Path:
    import hashlib
    # without case: a file system that takes either spelling opens one file by both
    return LEDGER / f"{hashlib.sha256(str(real).casefold().encode()).hexdigest()[:32]}.json"


def _digest(path: Path) -> str | None:
    import hashlib
    try:
        with path.open("rb") as opened:
            return hashlib.file_digest(opened, "sha256").hexdigest()
    except OSError:
        return None


def _in_settings(real: Path) -> bool:
    folder = resolved(guard_places.settings_folder())
    return folder == real or folder in real.parents


def _back_in_git(real: Path, listed: str | None) -> bool:
    """Whether the file is tracked, clean in the work tree and the index, and not the listed content."""
    import subprocess   # loaded where it is used: most reads meet no record
    try:
        status = subprocess.run(["git", "--no-optional-locks", "-C", str(real.parent), "-c", "core.fsmonitor=false",
                                 "status", "--porcelain", "--ignored", "--untracked-files=all", "--", real.name],
                                capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return status.returncode == 0 and not status.stdout and _digest(real) != listed


def _sent(revs: list[str]) -> list[Path] | None:
    """The files the commits of `revs` touch, where each lies in this work tree (none in a bare repository, which
    has no file of its own to list); None where git cannot say. A merge commit is asked for what differs from
    every parent."""
    import subprocess

    def git(*words: str) -> str | None:
        r = subprocess.run(["git", "-c", "core.fsmonitor=false", *words], capture_output=True)
        return os.fsdecode(r.stdout) if r.returncode == 0 else None

    if (bare := git("rev-parse", "--is-bare-repository")) is None:
        return None
    if bare.strip() == "true":
        return []
    top = git("rev-parse", "--show-toplevel")
    names = git("log", "--root", "--no-renames", "--no-show-signature", "--diff-merges=cc", "--name-only", "-z",
                "--pretty=format:", *revs, "--")
    if top is None or names is None:
        return None
    return [Path(top.rstrip("\n"), name) for name in dict.fromkeys(n.lstrip("\n") for n in names.split("\0")) if name]


def _check_sent(revs: list[str]) -> int:
    if empty():
        return 0
    if (files := _sent(revs)) is None:
        print("left_outside: git could not say which files the commits to be sent touch, so nothing says none of "
              "them was left outside", file=sys.stderr)
        return 1
    for name in HOOK_VARIABLES:
        os.environ.pop(name, None)
    listed = [(path, found) for path in files if (found := entry(path)) is not None]
    for path, found in listed:
        print(f"left_outside: {path}, which the commits to be sent touch, was left outside the folder it belongs to: "
              f"{remedy(found)}; and take what holds it out of those commits", file=sys.stderr)
    return 1 if listed else 0


def _clear(path: str) -> int:
    import importlib.util
    spec = importlib.util.spec_from_file_location("area_guard", Path(__file__).with_name("area-guard.py"))
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    if why := guard.owner_refusal():
        print(f"left_outside: only the guard's own tab takes an entry off: {why}", file=sys.stderr)
        return 1
    record = _record(resolved(path))
    if not record.exists():
        print(f"left_outside: {path} is not listed", file=sys.stderr)
        return 1
    record.unlink()
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "--check":
        listed = [(path, found) for path in argv[1:] if (found := entry(path)) is not None]
        for path, found in listed:
            print(f"left_outside: {path} was left outside the folder it belongs to: {remedy(found)}",
                  file=sys.stderr)
        return 1 if listed else 0
    if len(argv) >= 2 and argv[0] == "--check-sent":
        return _check_sent(argv[1:])
    if len(argv) == 2 and argv[0] == "--clear":
        return _clear(argv[1])
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
