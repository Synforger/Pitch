"""The conversations after-notices replays: the calls of each record, what the record kept of each file before it was
changed, and which writes are counted.

Used by `after_notices.py`. The records are read with new_stops_records.py, which never opens a marked session's
record for `unmarked`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import new_stops_records  # noqa: E402
from after_notices_edits import PLACE_ARGUMENTS  # noqa: E402
from new_stops_records import Call  # noqa: E402

#: The tools that run a command: what such a call wrote is in no record, so it cannot be written again.
SHELL_TOOLS = ("Bash", "Monitor")
#: Where the result of a call keeps what the file held before, by the tool that wrote it.
BEFORE_KEYS = ("originalFile", "originalFileContents", "original_file")
AFTER_KEY = "updated_file"


class Result(NamedTuple):
    """What the record says of one call once it ran: whether it failed, and the file before and after when kept."""

    failed: bool
    before: str | None
    after: str | None


class Conversation(NamedTuple):
    """One record's calls up to the last counted write, the results by call id, the positions of the counted writes,
    whether the calls that write nothing are judged too (they mark the session with what it reads), and the work
    folder the session had."""

    calls: list[Call]
    results: dict[str, Result]
    counted: set[int]
    replays_reads: bool
    work_folder: str | None


class Picked(NamedTuple):
    """The conversations that hold a write to count, and what the records hold of the days."""

    conversations: list[Conversation]
    record_count: int
    call_count: int
    shell_count: int


def results_of(record: Path) -> dict[str, Result]:
    """The results of a record by the id of their call; a record that cannot be read gives none."""
    found: dict[str, Result] = {}
    try:
        handle = record.open(encoding="utf-8", errors="replace")
    except OSError:
        return found
    with handle:
        for line in handle:
            if '"tool_result"' not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            message = row.get("message") if isinstance(row, dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            kept = row.get("toolUseResult") if isinstance(row, dict) else None
            kept = kept if isinstance(kept, dict) else {}
            before = next((kept[key] for key in BEFORE_KEYS if isinstance(kept.get(key), str)), None)
            after = kept.get(AFTER_KEY) if isinstance(kept.get(AFTER_KEY), str) else None
            for part in content if isinstance(content, list) else ():
                if isinstance(part, dict) and part.get("type") == "tool_result":
                    found[str(part.get("tool_use_id") or "")] = Result(bool(part.get("is_error")), before, after)
    return found


def picked(wanted: list[str], days: float) -> Picked:
    """The conversations of the records named (`unmarked`, folders, files) that wrote a file in the last days."""
    files = new_stops_records.record_files(wanted, days)
    # A session no mark names has read no area: only its writes are judged.
    unmarked = ({path.resolve() for path in new_stops_records.unmarked_records(days)}
                if new_stops_records.UNMARKED in wanted else set())
    conversations = []
    call_count = shell_count = 0
    for record, calls, recent in new_stops_records.calls_of_days(files, days):
        call_count += len(recent)
        shell_count += sum(calls[position].tool in SHELL_TOOLS for position in recent)
        counted = {position for position in recent if calls[position].tool in PLACE_ARGUMENTS}
        if counted:
            conversations.append(Conversation(
                calls[:max(counted) + 1], results_of(record), counted, record.resolve() not in unmarked,
                new_stops_records.work_folder_of(record.stem)))
    return Picked(conversations, len(files), call_count, shell_count)
