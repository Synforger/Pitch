"""The list of files a session left where they do not belong (the "left outside" list).

hand_after.py puts a file here when a session that read inside a boundary wrote it outside that
boundary: into another boundary, or into a repository that publishes outside every boundary. What is
listed is not committed (git-hooks, `--before-commit`), not pushed (git-hooks, `--check-sent`), not handed on
(handed.py) and not read by another session that names it (area-guard.py). A file is the own of the tab that
left it, which may then remove and read it, only where one of that tab's calls made it: a file that was there
before is to be put back as it was, not removed.

    python3 left_outside.py --check <path>...   exit 1 when any of them is listed, else 0
    python3 left_outside.py --before-commit <path>...
                                                the same for the files of a commit, run where the repository stands:
                                                the looks that may yet list one are waited for (after_settle.py)
    python3 left_outside.py --check-sent <rev>...
                                                the same for the commits `git rev-list <rev>...` names: exit 1 too
                                                when they hold a content that was listed in this repository, and
                                                where git cannot say
    python3 left_outside.py --clear <path>      take a wrong entry off; the guard's own tab only

A record goes when its file is gone, or when the file is back to what git holds: tracked, neither
the work tree nor the index differs from HEAD, and its content is not the content that was listed (a
listed file that was committed stays listed). The id git stores a listed content under is kept apart and
stays when the record goes, as removing a file or putting it back takes it out of no commit; `--clear` takes
both off. Both sit under the marks folder, which no session writes. Imported by the entry guard on every call,
so what only a listed file asks for (hashlib, subprocess) is imported where it is used.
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
import judging_git  # noqa: E402
from path_forms import resolved  # noqa: E402

LEDGER = guard_places.marks_folder() / "left-outside"
# The ids git stores listed contents under, a file `<id>-<name of the record>` each, which holds the path of the file
# and the git folder all work trees of its repository share. `untold` stands for the id where it cannot be told.
CONTENTS = LEDGER.with_name("left-outside-content")
# The blob of no bytes, by sha1 and by sha256: any empty file is that blob, so it stands for no content.
EMPTY_BLOBS = frozenset({"e69de29bb2d1d6434b8b29ae775ad8c2e48c5391",
                         "473a0f4c3be8a93681a267e3b1e9a7dcda1185436fe141f7749120a303721813"})
GIT_LIMIT_S = 10
# How many files one `git hash-object` is handed: far below what a command line holds.
HASHED_AT_ONCE = 500
#: In the place of the id, where what git stores of a listed file cannot be told: a filter of the repository's own,
#: which the guard does not run, applies to it.
UNTOLD = "untold"
# The tab a conversation runs in, where a client says it.
TAB = "PWA_SID"
USAGE = ("usage: left_outside.py --check <path>... | --before-commit <path>... | --check-sent <rev>... | "
         "--clear <path>")
# statx(2): "relative to the current folder", the mask bit of the creation time, the size of its answer and where
# the creation time lies in it.
AT_FDCWD = -100
STATX_BTIME = 0x800
STATX_BYTES = 256
STATX_BTIME_AT = 80


def note(path: str | os.PathLike, session: str, marks: Iterable[str], *, born_here: bool, was_there: bool,
         untold: bool, held: list[Path] | None = None) -> bool:
    """List the file as left outside by `session`, which had read inside `marks`. `born_here`: the file was
    created during a call of the session; `was_there`: the path held a file before this call; `untold`: the
    change lies in no call of the session, so who made it cannot be told. Listed already by another tab, it
    holds both and is nobody's own from here on. A file in an agent's own folder or in the guard's and the
    platform's settings is never listed, nor is what is no file. Returns whether the record keeps the file as
    one the writer made. With `held`, the file is added to it for one `keep_contents` over all of them."""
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
    _save(_record(real), {"path": str(real), "session": session, "tab": os.environ.get(TAB),
                          "marks": sorted(set(marks) | set(before["marks"] if mixed else ())), "digest": digest,
                          "mixed": mixed, "made": made, "born": created, "at": time.time()})
    if held is None:
        keep_contents([real])
    else:
        held.append(real)
    return made


def changed_by(path: str | os.PathLike, session: str) -> None:
    """A call of `session` changed the file: listed by another tab, it is nobody's own from here on."""
    real = resolved(path)
    found = _read(_record(real))
    if found is not None and not found.get("mixed") and not _same_writer(found, session) \
            and _digest(real) != found.get("digest"):
        _save(_record(real), {**found, "mixed": True})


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
    if empty():     # the name of a record takes hashlib, which a call that passes does without
        return None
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


def _save(record: Path, found: dict) -> None:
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


def _git(*words: str, folder: Path | None = None, limit_s: float | None = GIT_LIMIT_S) -> str | None:
    """What git prints, run in `folder` or where this process stands, or None where it cannot say."""
    import subprocess   # loaded where it is used: most reads meet no record
    try:
        ran = judging_git.run(words, folder=folder, env=_environment_for(folder), capture_output=True, encoding="utf-8",
                              errors="surrogateescape", timeout=limit_s)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return ran.stdout if ran.returncode == 0 else None


def _environment_for(folder: Path | None) -> dict[str, str] | None:
    """The environment a git about `folder` is given; None for this process's own, where it stands."""
    if folder is None:
        return None
    # git sets these for a hook, and with them `-C <folder>` takes the folder for the top of the work tree
    return {name: value for name, value in os.environ.items() if name not in ("GIT_DIR", "GIT_WORK_TREE")}


def _common_folder(folder: Path | None = None) -> str | None:
    """The git folder all work trees of a repository share, or None where git names none."""
    out = _git("rev-parse", "--path-format=absolute", "--git-common-dir", folder=folder)
    return None if out is None else str(resolved(out.rstrip("\n")))


def keep_contents(files: list[Path]) -> None:
    """Keep the ids git would store the contents of listed files under, for `--check-sent`. git is asked once a
    repository, not once a file: a look may list hundreds."""
    repositories: dict[Path, list[Path]] = {}
    for real in files:
        if top := next((folder for folder in real.parents if (folder / ".git").exists()), None):
            repositories.setdefault(top, []).append(real)
    for top, held in repositories.items():
        if (common := _common_folder(top)) is None:
            continue
        untold = _untold(top, held)
        for real in untold:
            _save(CONTENTS / f"{UNTOLD}-{_record(real).stem}", {"common": common, "path": str(real)})
        held = [real for real in held if real not in untold]
        for start in range(0, len(held), HASHED_AT_ONCE):
            batch = held[start:start + HASHED_AT_ONCE]
            names = [str(real.relative_to(top)) for real in batch]
            out = _git("hash-object", "--", *names, folder=top)
            # one that went away fails the whole call: then each is asked alone
            blobs = out.split() if out is not None else [_git("hash-object", "--", name, folder=top) for name in names]
            for real, blob in zip(batch, blobs):
                if blob and blob.strip() not in EMPTY_BLOBS:
                    _save(CONTENTS / f"{blob.strip()}-{_record(real).stem}", {"common": common, "path": str(real)})


def _untold(top: Path, files: list[Path]) -> set[Path]:
    """Those of the files of the repository at `top` whose id cannot be told: a filter set aside applies to them, or
    git does not say which applies. An empty file holds nothing and is none."""
    files = [real for real in files if not real.is_file() or real.stat().st_size]
    aside = judging_git.filters_set_aside(top, env=_environment_for(top), timeout=GIT_LIMIT_S)
    if aside is not None and not aside:
        return set()
    if aside is None:
        return set(files)
    untold: set[Path] = set()
    for start in range(0, len(files), HASHED_AT_ONCE):
        batch = files[start:start + HASHED_AT_ONCE]
        names = [str(real.relative_to(top)) for real in batch]
        out = _git("check-attr", "-z", "filter", "--", *names, folder=top)
        if out is None:
            untold |= set(batch)
            continue
        # `<name>\0filter\0<value>\0` for each
        applied = dict(zip(out.split("\0")[0::3], out.split("\0")[2::3]))
        untold |= {real for real, name in zip(batch, names) if applied.get(name) is None or applied[name] in aside}
    return untold


def _back_in_git(real: Path, listed: str | None) -> bool:
    """Whether the file is tracked, clean in the work tree and the index, and not the listed content."""
    status = _git("status", "--porcelain", "--ignored", "--untracked-files=all", "--", real.name, folder=real.parent)
    return status == "" and _digest(real) != listed


def _check_sent(revs: list[str]) -> int:
    """Exit status of `--check-sent`."""
    import after_queue
    if empty() and next(CONTENTS.glob("*"), None) is None and not after_queue.any_waiting():
        return 0
    common, objects = _common_folder(), _git("rev-list", "--objects", *revs, "--", limit_s=None)
    if common is None or objects is None:
        print("left_outside: git could not say what the commits to be sent hold, so nothing says none of it was "
              "left outside", file=sys.stderr)
        return 1
    # the id of each object that goes out, and a path it goes out as
    sent = dict(line.partition(" ")[::2] for line in objects.split("\n") if line)
    top = _git("rev-parse", "--show-toplevel")      # a bare repository has no file to ask about
    files = [path for name in sent.values()
             if top and name and not os.path.isdir(path := os.path.join(top.rstrip("\n"), name))]
    if _unfinished(files):
        print("left_outside: what an earlier call left in this repository is still being looked at, so this push "
              "is not made yet. Run it again in a little while.", file=sys.stderr)
        return 1
    held = {path for path in files if entry(path) is not None}
    untold = set()
    for kept in CONTENTS.glob("*"):
        name = kept.name.partition("-")[0]
        if (name in sent or name == UNTOLD) and (found := _read(kept)) and found["common"] == common:
            (untold if name == UNTOLD else held).add(found["path"])
    if held:
        print("left_outside: the commits to be sent hold what was left outside the folder it belongs to. Take it out "
              "of what is sent; where it is not committed yet, putting the file back as git holds it is enough (the "
              "guard's tab takes a wrong entry off: `left_outside.py --clear <path>`):", *sorted(held), sep="\n  ",
              file=sys.stderr)
    if untold:
        print("left_outside: whether the commits to be sent hold what was left outside cannot be checked: a filter "
              "of this repository's own, which the guard does not run, applies to these files, so the id git stores "
              "them under is not known. Nothing of this repository is pushed until the guard's own tab takes the entry "
              "off (`left_outside.py --clear <path>`):", *sorted(untold), sep="\n  ", file=sys.stderr)
    return 1 if held or untold else 0


def _clear(path: str) -> int:
    import importlib.util
    spec = importlib.util.spec_from_file_location("area_guard", Path(__file__).with_name("area-guard.py"))
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    if why := guard.owner_refusal():
        print(f"left_outside: only the guard's own tab takes an entry off: {why}", file=sys.stderr)
        return 1
    record = _record(resolved(path))
    taken = [each for each in (record, *CONTENTS.glob(f"*-{record.stem}")) if each.exists()]
    if not taken:
        print(f"left_outside: {path} is not listed", file=sys.stderr)
        return 1
    for each in taken:
        each.unlink()
    return 0


def _unfinished(paths: list[str]) -> str | None:
    """Why a commit of these paths of the repository of this folder is to wait, or None."""
    import after_queue
    if not after_queue.any_waiting():
        return None
    import after_settle   # loaded where it is used: the entry guard asks nothing of it here
    return after_settle.before_commit([resolved(path) for path in paths], resolved("."))


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] in ("--check", "--before-commit"):
        if argv[0] == "--before-commit" and (why := _unfinished(argv[1:])):
            print(why, file=sys.stderr)
            return 1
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
