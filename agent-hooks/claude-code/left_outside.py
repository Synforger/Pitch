"""The list of files a session left where they do not belong (the "left outside" list).

hand_after.py puts a file here when a session that read inside a boundary wrote it outside that
boundary: into another boundary, or into a repository that publishes outside every boundary. What is
listed is not committed (git-hooks, `--check`), not pushed (git-hooks, `--check-sent`), not handed on
(handed.py) and not read by another session that names it (area-guard.py). A file is the own of the tab that
left it, which may then remove and read it, only where one of that tab's calls made it: a file that was there
before is to be put back as it was, not removed.

    python3 left_outside.py --check <path>...   exit 1 when any of them is listed, else 0
    python3 left_outside.py --check-sent <rev>...   exit 1 when what the commits of <rev>... send holds a listed
        content of this repository, from any of its work trees, or touches a listed file of the one it is run in;
        and where git cannot say
    python3 left_outside.py --clear <path>      take a wrong entry off; the guard's own tab only

A file is no longer listed when it is gone, or back to what git holds: tracked, neither the work tree nor the
index differs from HEAD, and its content is none that was listed (a listed file that was committed stays
listed). Its record goes then, unless the repository it lies in holds a blob of a listed content, staged or
committed: the record then stays asleep, so that no push sends that content. An asleep record lists nothing, but
for its own file holding a listed content again; a push drops it once git holds none of its blobs, or the
repository is gone. The records sit under the marks folder, which no session writes. Imported by the entry guard
on every call, so what only a listed file asks for (hashlib, subprocess) is imported where it is used.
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
GIT_LIMIT_S = 10
# The blob of no bytes, by sha1 and by sha256: any empty file is that blob, so it stands for no content.
EMPTY_BLOBS = frozenset({"e69de29bb2d1d6434b8b29ae775ad8c2e48c5391",
                         "473a0f4c3be8a93681a267e3b1e9a7dcda1185436fe141f7749120a303721813"})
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
    held = _read(_record(real))
    # an asleep record lists nothing: the file is listed anew, unless it holds a listed content again
    before = None if held is None or held.get("asleep") and not _holds_listed(real, held) else held
    repository = _repository_of(real)
    # where git does not answer, what was kept of the file stays
    common = repository[0] if repository else held.get("common") if held is not None else None
    blobs = list(held.get("blobs", [])) if held is not None and held.get("common") == common else []
    if repository and repository[1] and repository[1] not in EMPTY_BLOBS and repository[1] not in blobs:
        blobs.append(repository[1])
    # what was read before the content an asleep record stands for stays with it
    kept_marks = set(held["marks"]) if held is not None and before is None else set()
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
                 "marks": sorted(set(marks) | kept_marks | set(before["marks"] if mixed else ())), "digest": digest,
                 "mixed": mixed, "made": made, "born": created, "at": time.time(), "common": common,
                 "blobs": blobs})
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


def entry(path: str | os.PathLike, *, hook_index: tuple[Path, str] | None = None) -> dict | None:
    """The record of the file (`path`, `session`, `tab`, `marks`, `digest`, `mixed`, `made`, `born`, `at`,
    `common`, `blobs`, `asleep`), or None when it is not listed. A record whose file is gone or back to what git
    holds is put to sleep here where git holds a listed content, and removed where it holds none. A commit hook
    gives `hook_index` (`_hook_index`): the files of its repository are then asked of the index being committed."""
    real = resolved(path)
    record = _record(real)
    if (found := _read(record)) is None:
        return None
    if found.get("asleep"):
        if not (real.is_file() and _holds_listed(real, found)):
            return None
        _save(real, found := {**found, "asleep": False})
        return found
    if real.is_file() and not _back_in_git(real, found, hook_index):
        return found
    if found.get("blobs") and _holds(found["common"], found["blobs"]) is not False:
        _save(real, {**found, "asleep": True})
    else:
        record.unlink(missing_ok=True)
    return None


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


def _git(*words: str, fed: str | None = None, limit_s: float | None = GIT_LIMIT_S,
         hook_variables: bool = False, index: str | None = None) -> str | None:
    """What git prints, or None where it cannot say. What git sets for a hook is passed on only with
    `hook_variables`, so that without it a `-C` or `--git-dir` alone names the repository; `index` is the index
    file to read in place of that repository's own."""
    import subprocess
    env = {name: value for name, value in os.environ.items() if hook_variables or name not in HOOK_VARIABLES}
    if index is not None:
        env["GIT_INDEX_FILE"] = index
    try:
        r = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *words], env=env,
                           input=None if fed is None else os.fsencode(fed), capture_output=True, timeout=limit_s)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return os.fsdecode(r.stdout) if r.returncode == 0 else None


def _blob(real: Path) -> str | None:
    """The id git would store the content of the file under, the filters of its path applied."""
    out = _git("-C", str(real.parent), "hash-object", "--", real.name)
    return None if out is None else out.strip()


def _repository_of(real: Path) -> tuple[str, str | None] | None:
    """(the git folder all work trees of the file's repository share, the blob of its content), or None for a
    file in no work tree."""
    out = _git("-C", str(real.parent), "rev-parse", "--is-inside-work-tree", "--path-format=absolute",
               "--git-common-dir")
    if out is None or out.splitlines()[0] != "true":
        return None
    return str(resolved(out.splitlines()[1])), _blob(real)


def _present(common: str, blobs: Iterable[str]) -> set[str] | None:
    """Those of the blobs the repository of the git folder `common` has: none where it is gone, None where git
    cannot say."""
    try:
        os.stat(common)
    except (FileNotFoundError, NotADirectoryError):
        return set()
    except OSError:
        return None
    out = _git("--git-dir", common, "cat-file", "--batch-check", fed="".join(f"{blob}\n" for blob in blobs))
    return None if out is None else {line.split()[0] for line in out.splitlines() if not line.endswith(" missing")}


def _holds(common: str, blobs: list[str]) -> bool | None:
    """Whether the repository of the git folder `common` has any of the blobs: False where it is gone, None
    where git cannot say."""
    present = _present(common, blobs)
    return None if present is None else bool(present)


def _holds_listed(real: Path, found: dict) -> bool:
    """Whether the file holds a content the record lists."""
    return _digest(real) == found.get("digest") or bool(found.get("blobs")) and _blob(real) in found["blobs"]


def _holding_listed(records: list[dict]) -> set[str]:
    """The paths of those of the records whose file holds a content the record lists, as `_holds_listed` says of
    one; the files of one folder are asked of git at once."""
    holding: set[str] = set()
    by_folder: dict[Path, list[tuple[Path, dict]]] = {}
    for found in records:
        real = resolved(found["path"])
        if not real.is_file():
            continue
        if _digest(real) == found.get("digest"):
            holding.add(found["path"])
        else:
            by_folder.setdefault(real.parent, []).append((real, found))
    for folder, files in by_folder.items():
        out = _git("-C", str(folder), "hash-object", "--", *(real.name for real, _ in files))
        blobs = out.split() if out is not None else [_blob(real) for real, _ in files]
        holding |= {found["path"] for (_, found), blob in zip(files, blobs) if blob in found["blobs"]}
    return holding


def _hook_index() -> tuple[Path, str] | None:
    """(the git folder, the index file from `/`) of the commit a hook asks about, where git named an index for
    it; else None. A name from the folder the hook runs in means another file below `git -C`."""
    if not (index := os.environ.get("GIT_INDEX_FILE")):
        return None
    if (git_dir := _git("rev-parse", "--absolute-git-dir", hook_variables=True)) is None:
        return None
    return resolved(git_dir.strip()), os.path.abspath(index)


def _back_in_git(real: Path, found: dict, hook_index: tuple[Path, str] | None) -> bool:
    """Whether the file is tracked, clean in the work tree and the index, and holds no listed content. The index
    is that of `hook_index` for a file of its git folder, else the one of the file's own repository."""
    folder, index = str(real.parent), None
    if hook_index is not None:
        git_dir = _git("-C", folder, "rev-parse", "--absolute-git-dir")
        if git_dir is not None and resolved(git_dir.strip()) == hook_index[0]:
            index = hook_index[1]
    status = _git("-C", folder, "status", "--porcelain", "--ignored", "--untracked-files=all", "--", real.name,
                  index=index)
    return status == "" and not _holds_listed(real, found)


def _pushed() -> tuple[str, str, str | None] | None:
    """(the git folder, the one all its work trees share, the top of the work tree or None in a bare repository)
    of the repository a push is sent from, or None where git cannot say. Asked with what git set for the hook,
    which names that repository also where its git folder lies apart."""
    out = _git("rev-parse", "--is-bare-repository", "--absolute-git-dir", "--path-format=absolute",
               "--git-common-dir", hook_variables=True)
    if out is None:
        return None
    bare, git_dir, common = out.splitlines()
    if bare == "true":
        return git_dir, str(resolved(common)), None
    if (top := _git("rev-parse", "--show-toplevel", hook_variables=True)) is None:
        return None
    return git_dir, str(resolved(common)), top.rstrip("\n")


def _sweep() -> list[dict]:
    """Every record that still stands for something: one whose file is gone falls asleep, an asleep one whose file
    holds a listed content wakes, and an asleep one git holds no blob of is removed. Each repository is asked
    once which of the blobs it has."""
    standing, dormant = [], []
    for record in LEDGER.glob("*.json"):
        if (found := _read(record)) is None:
            continue
        if found.get("asleep") or found.get("blobs") and not os.path.isfile(found["path"]):
            dormant.append((record, found))
        else:
            standing.append(found)
    woken = _holding_listed([found for _, found in dormant if found.get("asleep")])
    wanted: dict[str, set[str]] = {}
    for _, found in dormant:
        wanted.setdefault(found["common"], set()).update(found["blobs"])
    present = {common: _present(common, sorted(blobs)) for common, blobs in wanted.items()}
    for record, found in dormant:
        held = present[found["common"]]
        if found["path"] in woken:
            _save(Path(found["path"]), found := {**found, "asleep": False})
        elif held is not None and not held & set(found["blobs"]):
            record.unlink(missing_ok=True)
            continue
        elif not found.get("asleep"):
            _save(Path(found["path"]), found := {**found, "asleep": True})
        standing.append(found)
    return standing


def _check_sent(revs: list[str]) -> int:
    """Exit status of `--check-sent`. A merge commit is asked for the files that differ from every parent."""
    if empty():
        return 0
    cannot = ("left_outside: git could not say what the commits to be sent hold, so nothing says none of it was "
              "left outside")
    if (pushed := _pushed()) is None:
        print(cannot, file=sys.stderr)
        return 1
    git_dir, common, top = pushed
    names = "" if top is None else _git("--git-dir", git_dir, "log", "--root", "--no-renames", "--no-show-signature",
                                        "--diff-merges=cc", "--name-only", "-z", "--pretty=format:", *revs, "--",
                                        limit_s=None)
    objects = _git("--git-dir", git_dir, "rev-list", "--objects", *revs, "--", limit_s=None)
    if names is None or objects is None:
        print(cannot, file=sys.stderr)
        return 1
    files = [Path(top, name) for name in dict.fromkeys(n.lstrip("\n") for n in names.split("\0")) if name]
    listed = [(path, found) for path in files if (found := entry(path)) is not None]
    for path, found in listed:
        print(f"left_outside: {path}, which the commits to be sent touch, was left outside the folder it belongs to: "
              f"{remedy(found)}. If what is listed is not committed yet, putting the file back as git holds it lets "
              f"the push go; else take what holds it out of those commits", file=sys.stderr)
    said = {found["path"] for _, found in listed}
    held = {blob: found["path"] for found in _sweep() if found.get("common") == common
            for blob in found.get("blobs", [])}
    carried = {held[blob]: sent for blob, _, sent in (line.partition(" ") for line in objects.splitlines())
               if blob in held}
    for path, sent in carried.items():
        if path not in said:
            print(f"left_outside: {sent}, which the commits to be sent hold, carries what was left outside the folder "
                  f"it belongs to as {path}: take the commit that holds it out of what is sent (the guard's tab takes "
                  f"a wrong entry off: `left_outside.py --clear {path}`)", file=sys.stderr)
    return 1 if listed or carried else 0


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
        index = None if empty() else _hook_index()
        listed = [(path, found) for path in argv[1:] if (found := entry(path, hook_index=index)) is not None]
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
