"""Copy the folders of Claude Code's conversation records once a day, keep the newest days, and say which records
are gone since the day before. scripts/record-copies.sh runs it.

A copy is a clone of the files on the same disk (`cp -c` on macOS), so it costs space only for what the originals
lose or rewrite later. The records' own words are never read: files are listed, cloned and dated.

Where: `<platform root>/state/guard/record-copies/<YYYY-MM-DD>/` (records.copies_folder; under the home where
there is no platform). Each folder it copies keeps its place under the home (`.claude-work/projects/...`), so the
entry guard reads a copy as the record it is. The folders: every `~/.claude*/projects`, that of
`CLAUDE_CONFIG_DIR`, and each line of `record-folders.txt` in the guard's settings folder.

A record that was in the day before and is nowhere now is counted by how it went: older than the days Claude Code
keeps records (`cleanupPeriodDays` of its config folder, 30 when unset) it went by Claude Code's own cleanup,
younger someone removed it, and the run ends red. One found under another folder has moved.

One thing that cannot be read stops nothing else, and the run names it and ends red. A record, or a folder of
records, that may not be read stands in the day's copy as the day before had it (a record no day had stands as
an empty file), so what was there still counts as there. An earlier day whose result.json cannot be read is
passed over for the day before it. A copy keeps no folder its owner may not write, so that it can be removed.

One run copies at a time: the others say so and end 0 without waiting.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

GUARD_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(GUARD_ROOT / "_common"))
sys.path.insert(0, str(GUARD_ROOT / "agent-hooks/claude-code"))
import guard_places  # noqa: E402
import records  # noqa: E402

#: The days of copies kept: the newest of the folders that are there, so a machine that was off loses none.
KEPT_DAYS = 14
#: The days Claude Code keeps a record when its settings name none (code.claude.com/docs/en/claude-directory).
CLEANUP_DAYS = 30
SECONDS_PER_DAY = 86400
FOLDERS_SETTING = "record-folders.txt"
RESULT_FILE = "result.json"
#: Held by the run that copies. The kernel lets it go when that process ends, however it ends.
LOCK_FILE = ".lock"
PARTIAL_PREFIX = ".partial-"
#: Where a folder outside the home goes in a day's copy.
OUTSIDE_HOME = "_outside_home"
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
SESSION = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
#: A conversation record by its name, the ones Claude Code set aside included.
RECORD_NAME = f".{records.RECORD_ENDING}"
#: A project's own notes among its records, which a session removes as its work: copied, never counted.
MEMORY = "memory"
#: How many names of what was not read the line holds.
SHOWN_NAMES = 8


def record_folders(home: Path) -> dict[str, Path]:
    """The folders to copy, by the place each takes in a day's copy: the followed folder of each, once."""
    named = records.record_folders(home)
    if config := os.environ.get("CLAUDE_CONFIG_DIR"):
        named.append(Path(config).expanduser() / records.PROJECTS)
    setting = guard_places.settings_folder() / FOLDERS_SETTING
    if setting.is_file():
        lines = (line.strip() for line in setting.read_text(encoding="utf-8").splitlines())
        named += [Path(line).expanduser() for line in lines if line and not line.startswith("#")]
    found: dict[str, Path] = {}
    seen: set[Path] = set()
    for folder in named:
        followed = folder.resolve()
        if not followed.is_dir() or followed in seen:
            continue
        seen.add(followed)
        place = folder.relative_to(home) if folder.is_relative_to(home) else Path(OUTSIDE_HOME, *folder.parts[1:])
        found[place.as_posix()] = followed
    return found


def files_under(folder: Path, shut: list[str] | None = None) -> list[str]:
    """Every file and link under `folder`, as paths relative to it. A folder that may not be listed or entered is
    added to `shut` and not gone into: its path, `.` for `folder` itself."""
    def not_listed(error: OSError) -> None:
        if shut is not None and isinstance(error, PermissionError):
            shut.append(Path(error.filename).relative_to(folder).as_posix())

    found = []
    for current, folders, files in os.walk(folder, onerror=not_listed):
        if shut is not None and not os.access(current, os.X_OK):
            shut.append(Path(current).relative_to(folder).as_posix())
            folders.clear()
            continue
        links = [name for name in folders if os.path.islink(os.path.join(current, name))]
        found += [Path(current, name).relative_to(folder).as_posix() for name in [*files, *links]]
    return found


def unreadable(file: Path) -> bool:
    """Whether the file may not be opened. It is not read."""
    try:
        os.close(os.open(file, os.O_RDONLY | os.O_NONBLOCK))
    except PermissionError:
        return True
    except OSError:
        pass
    return False


def let_owner_write(folder: Path) -> None:
    """Give the owner every right on `folder` and the folders below it. A copy keeps the modes of its originals, and
    a folder its owner may not write can be neither filled nor removed."""
    waiting = [str(folder)]
    while waiting:
        current = waiting.pop()
        os.chmod(current, os.stat(current).st_mode | stat.S_IRWXU)
        with os.scandir(current) as entries:
            waiting += [entry.path for entry in entries if entry.is_dir(follow_symlinks=False)]


def remove(copy: Path) -> None:
    """Remove a copy, one made with folders its owner may not write too."""
    let_owner_write(copy)
    shutil.rmtree(copy)


def cp(source: str | Path, target: Path) -> str:
    """Clone `source` to `target`, the folders of the copy open to their owner. Returns what `cp` said."""
    how = ["cp", "-c", "-R", "-p"] if sys.platform == "darwin" else ["cp", "-a", "--reflink=auto"]
    said = subprocess.run([*how, str(source), str(target)], capture_output=True, text=True, check=False)
    if target.is_dir() and not target.is_symlink():
        let_owner_write(target)
    return said.stderr.strip()


def stand_in(source: Path, target: Path, previous: Path | None, name: str) -> None:
    """Put at `target / name`, for `source / name` that may not be read, what `previous` (the newest earlier copy of
    `source`) has there. A file it has none of stands empty. A file has the time of its original either way."""
    at, is_folder = target / name, (source / name).is_dir()
    if previous is not None and os.path.lexists(previous / name):
        if is_folder and at.is_dir():
            remove(at)
        at.parent.mkdir(parents=True, exist_ok=True)
        cp(previous / name, at)
    if not is_folder:
        kept = (source / name).stat()
        at.parent.mkdir(parents=True, exist_ok=True)
        at.touch()
        os.utime(at, ns=(kept.st_atime_ns, kept.st_mtime_ns))


def clone(source: Path, target: Path, previous: Path | None) -> tuple[list[str], str | None]:
    """Clone the folder `source` to `target`. Returns (what may not be read, as paths in `source`, a folder with a
    `/` at its end, each stood in `target` by `stand_in`; what `cp` said where another file that stayed in `source`
    is not in `target`, else None). A file that went away while it was copied is neither."""
    shut: list[str] = []
    before = files_under(source, shut)
    target.mkdir(parents=True)
    said = cp(f"{source}/.", target)
    lost = [name for name in before
            if not os.path.lexists(target / name) and os.path.lexists(source / name)]
    unread = [name for name in lost if unreadable(source / name)]
    if len(unread) < len(lost):
        return [], f"{len(lost)} files of {source} were not copied: {said[:200]}"
    for name in [*shut, *unread]:
        stand_in(source, target, previous, name)
    return [*("" if name == "." else f"{name}/" for name in shut), *unread], None


def cleanup_days(home: Path, place: str) -> int:
    """The days Claude Code keeps the records of the config folder a copied folder belongs to."""
    settings = home / Path(place).parts[0] / "settings.json"
    try:
        days = json.loads(settings.read_text(encoding="utf-8")).get("cleanupPeriodDays", CLEANUP_DAYS)
    except (OSError, ValueError, AttributeError):
        return CLEANUP_DAYS
    return days if isinstance(days, int) and days >= 1 else CLEANUP_DAYS


def counted(day: Path) -> dict[str, tuple[str, Path]]:
    """The records of a day's copy, each by what names it wherever it lies (from its session's id on), with the
    copied folder it is in and its file."""
    found = {}
    places = json.loads((day / RESULT_FILE).read_text(encoding="utf-8"))["folders"]
    for place in places:
        for name in files_under(day / place):
            parts = name.split("/")
            if RECORD_NAME not in parts[-1] or (len(parts) > 2 and parts[1] == MEMORY):
                continue
            start = next((at for at, part in enumerate(parts) if SESSION.match(part)), 0)
            found["/".join(parts[start:])] = (place, day / place / name)
    return found


def gone_since(earlier: Path, now: Path, home: Path) -> dict[str, int]:
    """How the records of `earlier` that are not where they were went: `removed`, `aged` out, `moved`."""
    before, after = counted(earlier), counted(now)
    tally = {"removed": 0, "aged": 0, "moved": 0}
    moment = time.time()
    for name, (place, file) in before.items():
        if name in after:
            tally["moved"] += after[name][0] != place
            continue
        age_days = (moment - file.lstat().st_mtime) / SECONDS_PER_DAY
        tally["aged" if age_days >= cleanup_days(home, place) else "removed"] += 1
    return tally


def days_of(copies: Path) -> list[Path]:
    """The folders of the days that are whole, oldest first."""
    return sorted(day for day in copies.iterdir() if DAY.fullmatch(day.name) and (day / RESULT_FILE).is_file())


def named(names: list[str]) -> str:
    """The first names, and how many more there are."""
    more = [f"and {len(names) - SHOWN_NAMES} more"] if len(names) > SHOWN_NAMES else []
    return ", ".join([*names[:SHOWN_NAMES], *more])


def copy_today(copies: Path, home: Path, today: str) -> tuple[int, str]:
    """Make today's copy and drop the days past KEPT_DAYS. Returns (exit status, the line to print)."""
    folders = record_folders(home)
    earlier = [day for day in days_of(copies) if day.name < today]
    if not folders and not earlier:
        return 1, f"record-copies: no folder of conversation records under {home}, so nothing is copied"
    partial = copies / f"{PARTIAL_PREFIX}{os.getpid()}"
    partial.mkdir(mode=0o700)
    skipped = []
    for place, source in folders.items():
        unread, failed = clone(source, partial / place, earlier[-1] / place if earlier else None)
        if failed:
            remove(partial)
            return 1, f"record-copies: no copy today: {failed}"
        skipped += [f"{place}/{name}" for name in unread]
    result = partial / RESULT_FILE
    result.write_text(json.dumps({"folders": list(folders)}), encoding="utf-8")
    count = len(counted(partial))
    status, gone, passed_over = 0, "no earlier copy to compare with", []
    for day in reversed(earlier):
        try:
            tally = gone_since(day, partial, home)
        except (OSError, ValueError, KeyError, TypeError):
            passed_over.insert(0, day.name)
            continue
        status = 1 if tally["removed"] else 0
        gone = (f"gone since {day.name}: {tally['removed']} removed, {tally['aged']} aged out "
                f"(Claude Code's own cleanup), {tally['moved']} moved")
        break
    line = f"record-copies: {today}: {count} records of {len(folders)} folders copied; {gone}"
    missed = []
    if skipped:
        missed.append(f"{len(skipped)} left out as unreadable: {named(skipped)}")
    if passed_over:
        missed.append(f"{len(passed_over)} days passed over as their result cannot be read: {named(passed_over)}")
    if missed:
        status, line = 1, f"{line}; NOT all: {'; '.join(missed)}"
    result.write_text(json.dumps({"folders": list(folders), "status": status, "line": line}), encoding="utf-8")
    partial.rename(copies / today)
    for old in days_of(copies)[:-KEPT_DAYS]:
        remove(old)
    return status, line


def main(arguments: list[str]) -> int:
    argparse.ArgumentParser(prog="record-copies.sh", description=__doc__.split("\n\n")[0]).parse_args(arguments)
    home = Path.home()
    copies = records.copies_folder(home)
    copies.mkdir(parents=True, exist_ok=True)
    copies.chmod(0o700)
    with (copies / LOCK_FILE).open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("record-copies: another run is copying, so this one leaves it to that one")
            return 0
        status, line = run_day(copies, home)
    print(line)
    return status


def run_day(copies: Path, home: Path) -> tuple[int, str]:
    """Today's answer, for the run that holds the lock: what was left half made goes, and today's copy is
    made unless it is there. Returns (exit status, the line to print)."""
    for left in copies.glob(f"{PARTIAL_PREFIX}*"):
        remove(left)
    today = date.today().isoformat()
    if (result := copies / today / RESULT_FILE).is_file():
        try:
            kept = json.loads(result.read_text(encoding="utf-8"))
            return kept["status"], f"{kept['line']} (already made today)"
        except (OSError, ValueError, KeyError, TypeError):
            return 1, f"record-copies: today's copy is there, but {result} cannot be read"
    return copy_today(copies, home, today)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
