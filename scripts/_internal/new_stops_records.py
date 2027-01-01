"""The tool calls of conversation records: which records to read, the calls of each in order, and the work folder its
session had.

Used by `new_stops.py` and after_notices_calls.py. The records are listed by the names and times of a folder's
entries, never by reading them: a record of a marked session is not opened, since the guard refuses that to a session that may not.
"""
from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402
from tree_parallel import record_folders  # noqa: E402

#: The `--records` word for the records of every session that has no area in its marks.
UNMARKED = "unmarked"
SECONDS_PER_DAY = 86400
RECORD_SUFFIX = ".jsonl"
#: Where, in the folder of marks, the guard keeps each session's work folder (`<session>.work`, call_records.py).
WORK_FOLDER_SUFFIX = ".work"
#: What a line that holds a tool call holds, looked for in the bytes: decoding every line took twice as long as looking.
TOOL_USE = b'"tool_use"'


class Call(NamedTuple):
    """One tool call of a record: the tool, its input, the folder it was made in, when (None when the line does not
    say), and the id the record gives it ('' when it gives none)."""

    tool: str
    arguments: dict
    cwd: str
    called_at: float | None
    identifier: str


def has_areas(mark: Path) -> bool:
    """Whether a session's mark file names an area it has read."""
    try:
        data = json.loads(mark.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and bool(data.get("areas"))


def marked_sessions() -> set[str]:
    """The sessions whose mark file names an area, by the file names of the folder of marks. A session with no mark
    file is not among them: it has read nothing of an area."""
    folder = guard_places.marks_folder()
    names = sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []
    return {name[: -len(".json")] for name in names if name.endswith(".json") and has_areas(folder / name)}


def work_folder_of(session: str) -> str | None:
    """The work folder the guard kept for a session, or None when it kept none."""
    kept = guard_places.marks_folder() / f"{session}{WORK_FOLDER_SUFFIX}"
    try:
        return kept.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def unmarked_records(days: float) -> list[Path]:
    """The records of every session that has no area in its marks and changed within the days, one for each
    session. They are found by the names and times of the entries of the project folders of every account: the record
    of a marked session is never opened, and a session that never had a mark file counts as unmarked."""
    oldest = time.time() - days * SECONDS_PER_DAY
    marked = marked_sessions()
    found: dict[str, Path] = {}
    for folder in record_folders():
        for project in sorted(folder.iterdir()):
            if project.is_dir():
                found.update(unmarked_records_of(project, oldest, marked, found))
    return sorted(found.values())


def unmarked_records_of(project: Path, oldest: float, marked: set[str], seen: dict[str, Path]) -> dict[str, Path]:
    """The records of one project folder that are of an unmarked session not yet in `seen`, and changed since `oldest`."""
    found: dict[str, Path] = {}
    with os.scandir(project) as entries:
        for entry in entries:
            session, suffix = os.path.splitext(entry.name)
            if suffix != RECORD_SUFFIX or session in marked or session in seen or not entry.is_file():
                continue
            if entry.stat().st_mtime >= oldest:
                found[session] = Path(entry.path)
    return found


def calls_of_days(files: list[Path], days: float) -> Iterator[tuple[Path, list[Call], list[int]]]:
    """Each record, all its calls, and the positions of those made in the last days. A call two records carry (a
    conversation written out again under a new session) is one call, of the first of them."""
    since = time.time() - days * SECONDS_PER_DAY
    seen: set[str] = set()
    for record in files:
        calls = list(tool_calls(record))
        recent = []
        for position, call in enumerate(calls):
            if call.called_at is None or call.called_at < since or call.identifier in seen:
                continue
            if call.identifier:
                seen.add(call.identifier)
            recent.append(position)
        yield record, calls, recent


def record_files(wanted: list[str], days: float) -> list[Path]:
    """The records to read, each once: each folder's own `*.jsonl` (not below it), each file, and for `unmarked` those
    of the unmarked sessions."""
    files: list[Path] = []
    for word in wanted:
        path = Path(word).expanduser()
        if word == UNMARKED:
            files.extend(unmarked_records(days))
        elif path.is_dir():
            files.extend(sorted(path.glob("*.jsonl")))
        elif path.is_file():
            files.append(path)
        else:
            sys.exit(f"new-stops: {word} is neither `{UNMARKED}`, a folder nor a file of records")
    return list({file.resolve(): file for file in files}.values())


def called_at(stamp: object) -> float | None:
    """The time of a record line's `timestamp` in seconds, or None when it has none that reads."""
    try:
        moment = datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()


def tool_calls(record: Path) -> Iterator[Call]:
    """Every tool call of a record, in the order written; a record that cannot be read gives none."""
    try:
        handle = record.open("rb")
    except OSError:
        return
    with handle:
        for line in handle:
            if TOOL_USE not in line:
                continue
            try:
                row = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue
            message = row.get("message") if isinstance(row, dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            for part in content if isinstance(content, list) else ():
                if isinstance(part, dict) and part.get("type") == "tool_use" and isinstance(part.get("name"), str):
                    arguments = part.get("input")
                    yield Call(part["name"], arguments if isinstance(arguments, dict) else {}, row.get("cwd") or "",
                               called_at(row.get("timestamp", "")), str(part.get("id") or ""))
