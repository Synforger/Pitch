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

What cannot be read is left out and the rest goes on: a record or a folder of records that does not let itself be
read, and an earlier day whose result.json cannot be read (the day before it is compared with). The line names
them, the run ends red, and result.json keeps what was left out as `skipped`, so that such a record still counts
as there on that day. Once a folder that could not be read is read again, what lies in it is compared with the
newest kept day that read it; a folder no kept day read is named.

One run copies at a time: the others say so and end 0 without waiting.
"""

from __future__ import annotations

import argparse
import contextlib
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
#: How many of the names of what was left out the line holds; result.json holds them all.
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
    """Every file and link under `folder`, as paths relative to it. A folder that cannot be listed is added to
    `shut`, as such a path with a `/` at its end, empty for `folder` itself."""
    def not_listed(error: OSError) -> None:
        if shut is not None and isinstance(error, PermissionError):
            within = Path(error.filename).relative_to(folder).as_posix()
            shut.append("" if within == "." else f"{within}/")

    found = []
    for current, folders, files in os.walk(folder, onerror=not_listed):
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
        return False
    return False


def clone(source: Path, target: Path) -> tuple[list[str], str | None]:
    """Clone the folder `source` to `target`. Returns (what could not be read and so is not in `target`: files as
    paths in `source`, folders with a `/` at their end; what `cp` said where a file that can be read did not arrive,
    else None). A file that went away while it was copied is neither."""
    shut: list[str] = []
    before = files_under(source, shut)
    target.mkdir(parents=True)
    how = ["cp", "-c", "-R", "-p"] if sys.platform == "darwin" else ["cp", "-a", "--reflink=auto"]
    said = subprocess.run([*how, f"{source}/.", str(target)], capture_output=True, text=True, check=False)
    lost = [name for name in before if not os.path.lexists(target / name)
            and (os.path.lexists(source / name) or unreadable(source / name))]
    closed = [name for name in lost if unreadable(source / name)]
    if len(closed) < len(lost):
        return [], f"{len(lost)} files of {source} were not copied: {said.stderr.strip()[:200]}"
    return [*shut, *closed], None


def left_out(place: str, source: Path, name: str) -> dict:
    """What result.json keeps of one thing that was not copied, with the time a record was last written."""
    try:
        written = (source / name).lstat().st_mtime
    except OSError:
        written = time.time()
    return {"place": place, "name": name, "mtime": written}


def is_folder(name: str) -> bool:
    """Whether a name of `skipped` is that of a folder."""
    return not name or name.endswith("/")


def cleanup_days(home: Path, place: str) -> int:
    """The days Claude Code keeps the records of the config folder a copied folder belongs to."""
    settings = home / Path(place).parts[0] / "settings.json"
    try:
        days = json.loads(settings.read_text(encoding="utf-8")).get("cleanupPeriodDays", CLEANUP_DAYS)
    except (OSError, ValueError, AttributeError):
        return CLEANUP_DAYS
    return days if isinstance(days, int) and days >= 1 else CLEANUP_DAYS


def counted(day: Path, result: dict) -> dict[str, tuple[str, str, float]]:
    """The records of a day, each by what names it wherever it lies (from its session's id on), with the copied
    folder it is in, its path there and when it was last written. Those `result` says were left out as unreadable
    are among them: they were there that day."""
    records_there = [(place, name, None) for place in result["folders"] for name in files_under(day / place)]
    records_there += [(left["place"], left["name"], left["mtime"]) for left in result.get("skipped", [])
                      if not is_folder(left["name"])]
    found = {}
    for place, name, written in records_there:
        parts = name.split("/")
        if RECORD_NAME not in parts[-1] or (len(parts) > 2 and parts[1] == MEMORY):
            continue
        start = next((at for at, part in enumerate(parts) if SESSION.match(part)), 0)
        if written is None:
            written = (day / place / name).lstat().st_mtime
        found["/".join(parts[start:])] = (place, name, written)
    return found


def read_result(day: Path) -> dict | None:
    """What the day's result.json says, or None where it cannot be read as one."""
    try:
        result = json.loads((day / RESULT_FILE).read_text(encoding="utf-8"))
        well_formed = all(isinstance(place, str) for place in result["folders"]) and all(
            isinstance(left["place"], str) and isinstance(left["name"], str) and isinstance(left["mtime"], float)
            for left in result.get("skipped", []))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return result if well_formed else None


def shut_in(result: dict) -> list[tuple[str, str]]:
    """The folders `result` says could not be read, as (the copied folder, the path in it)."""
    return [(left["place"], left["name"]) for left in result.get("skipped", []) if is_folder(left["name"])]


def lies_in(shut: list[tuple[str, str]], place: str, within: str) -> bool:
    """Whether the path `within` the copied folder `place` is, or lies below, one of the folders of `shut`."""
    return any(place == closed and within.startswith(folder) for closed, folder in shut)


def last_read(compared: dict, older: list[Path], now: dict) -> tuple[dict[str, tuple[str, str, float]], list[str]]:
    """For the folders that could not be read on the day compared with, and can be now: (the records the newest
    of the `older` days that read each holds there, as `counted` gives them; the folders none of them read)."""
    unknown = [(place, folder) for place, folder in shut_in(compared) if not lies_in(shut_in(now), place, folder)]
    found: dict[str, tuple[str, str, float]] = {}
    for day in reversed(older):
        if not unknown:
            break
        if (result := read_result(day)) is None:
            continue
        shut, records_there = shut_in(result), counted(day, result)
        still_unknown = []
        for place, folder in unknown:
            if place not in result["folders"] or lies_in(shut, place, folder) or not (day / place / folder).is_dir():
                still_unknown.append((place, folder))
                continue
            for name, (there, within, written) in records_there.items():
                if there == place and within.startswith(folder):
                    found.setdefault(name, (there, within, written))
            still_unknown += [(place, below) for closed, below in shut if closed == place and below.startswith(folder)]
        unknown = still_unknown
    return found, [f"{place}/{folder}" for place, folder in unknown]


def gone_since(earlier: tuple[Path, dict], now: tuple[Path, dict], home: Path,
               read_before: dict[str, tuple[str, str, float]]) -> dict[str, int]:
    """How the records of the day `earlier` that are not where they were went: `removed`, `aged` out, `moved`. A
    day is given as (its folder, its result); `read_before` are records `earlier` could not read (`last_read`). Of a
    record below a folder that could not be read on the later day, nothing is known."""
    before, after = {**read_before, **counted(*earlier)}, counted(*now)
    shut = shut_in(now[1])
    tally = {"removed": 0, "aged": 0, "moved": 0}
    moment = time.time()
    for name, (place, within, written) in before.items():
        if name in after:
            tally["moved"] += after[name][0] != place
            continue
        if lies_in(shut, place, within):
            continue
        age_days = (moment - written) / SECONDS_PER_DAY
        tally["aged" if age_days >= cleanup_days(home, place) else "removed"] += 1
    return tally


def days_of(copies: Path) -> list[Path]:
    """The folders of the days that are whole, oldest first."""
    return sorted(day for day in copies.iterdir() if DAY.fullmatch(day.name) and (day / RESULT_FILE).is_file())


def named(names: list[str]) -> str:
    """The first names, and how many more there are."""
    more = [f"and {len(names) - SHOWN_NAMES} more"] if len(names) > SHOWN_NAMES else []
    return ", ".join([*names[:SHOWN_NAMES], *more])


def remove(folder: Path) -> None:
    """Remove a copy. A folder in it arrives with the mode of its original, and one its owner may not write or
    search would keep the whole copy."""
    for current, folders, _ in os.walk(folder):
        for name in folders:    # before the walk goes into them
            path = os.path.join(current, name)
            if not os.path.islink(path):
                with contextlib.suppress(OSError):
                    os.chmod(path, os.stat(path).st_mode | stat.S_IRWXU)
    shutil.rmtree(folder)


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
        unread, failed = clone(source, partial / place)
        if failed:
            remove(partial)
            return 1, f"record-copies: no copy today: {failed}"
        skipped += [left_out(place, source, name) for name in unread]
    count = len(counted(partial, {"folders": list(folders)}))
    result = {"folders": list(folders), "skipped": skipped}
    status, gone, passed_over, not_compared = 0, "no earlier copy to compare with", [], []
    for at, day in reversed(list(enumerate(earlier))):
        if (before := read_result(day)) is None:
            passed_over.insert(0, day.name)
            continue
        read_before, not_compared = last_read(before, earlier[:at], result)
        tally = gone_since((day, before), (partial, result), home, read_before)
        status = 1 if tally["removed"] else 0
        gone = (f"gone since {day.name}: {tally['removed']} removed, {tally['aged']} aged out "
                f"(Claude Code's own cleanup), {tally['moved']} moved")
        break
    line = f"record-copies: {today}: {count} records of {len(folders)} folders copied; {gone}"
    missed = []
    if skipped:
        names = [f"{left['place']}/{left['name']}" for left in skipped]
        missed.append(f"{len(names)} left out as unreadable: {named(names)}")
    if passed_over:
        missed.append(f"{len(passed_over)} days passed over as their result cannot be read: {named(passed_over)}")
    if not_compared:
        missed.append(f"{len(not_compared)} folders not compared, as no kept day read them: {named(not_compared)}")
    if missed:
        status, line = 1, f"{line}; NOT all: {'; '.join(missed)}"
    (partial / RESULT_FILE).write_text(json.dumps({**result, "status": status, "line": line}), encoding="utf-8")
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
    if (copies / today / RESULT_FILE).is_file():
        kept = read_result(copies / today)
        if kept is None or not isinstance(kept.get("status"), int) or not isinstance(kept.get("line"), str):
            return 1, (f"record-copies: today's copy is there, but {copies / today / RESULT_FILE} cannot be read, so "
                       f"what was said of today is not known")
        return kept["status"], f"{kept['line']} (already made today)"
    return copy_today(copies, home, today)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
