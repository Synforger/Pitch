"""Whether the folder a session works in may make a call that the areas hand to groups of sessions:
a reading call (`readers.txt`, here) or a send, a commit or a write (`senders.txt`, senders.py). The
lines of both files are read by the private-document scan (`kept_handed`) and met here.

Called by area-guard.py before the call is judged against `reads.txt` or sent. It only refuses: it
marks no session and opens nothing that `reads.txt`, `destinations.txt` or a mark keeps closed. The
lines are matched as those of `reads.txt` are (rules.py), each line standing where an area stands
there, so that every line a call meets comes back, and the folder has to be in a group of each of
them.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

from later import later_part
from path_forms import holds, holds_as_written
from service_reads import list_files, rules

drive_lists = later_part("service_reads.drive_lists")     # only a line that names a list asks for it

#: A group's folders as the scan reads them: (folder, the folders below it that are no part of the group).
GroupFolders = list[tuple[Path, tuple[Path, ...]]]
#: A line as the scan reads it (`kept_handed`): (file, destination pattern, conditions, {group: folders}).
HandedLine = tuple[Path, str, tuple[tuple[str, str], ...], dict[str, GroupFolders]]
#: (destination, arguments) of each thing a call does that a line may name.
Calls = list[tuple[str, dict]]


def lines_met(lines: list[HandedLine], destination: str, arguments: dict, lists: drive_lists.DriveLists) -> set[int]:
    """The places in `lines` of those a call to `destination` meets, as rules.py meets the lines of
    `reads.txt`: each line goes in with its own place where an area would stand."""
    numbered = [(pattern, str(index), conditions) for index, (_, pattern, conditions, _) in enumerate(lines)]
    # list_files finds the file of each `@<list>` by the line as its own settings file spells it.
    spelled = [("", file, " ".join([pattern, str(index), *(f"{key}={shape}" for key, shape in conditions)]))
               for index, (file, pattern, conditions, _) in enumerate(lines)]
    located = list_files.located(numbered, spelled)
    return {int(index) for index in rules.areas_read(located, destination, arguments, lists)}


class Handing(NamedTuple):
    """What differs between the two files that hand calls to groups."""

    file: str                                   # the file of an area's settings
    subject: str                                # what a refusal says is not handed: "read"
    verb: str                                   # what a group may do with it: "read"
    prepare: Callable[[list[HandedLine]], list[HandedLine]] = lambda lines: lines
    met: Callable[[list[HandedLine], str, dict, drive_lists.DriveLists], set[int]] = lines_met


READING = Handing("readers.txt", "read", "read")


def refusal(corpus: ModuleType, areas_file: Path, calls: Callable[[], Calls], folder: Path | None,
            ask: Callable[[set[Path]], str], handing: Handing = READING) -> str | None:
    """Why the session working in `folder` may not make this call, or None when it may, as every session
    with no work folder may. `corpus` is corpus-scan.py, `calls` gives what the call does (asked only
    when there is a line to hold it to) and `ask(folders)` whom to ask among the sessions of those
    folders. When the lines cannot be read, a call that a line could name raises: it cannot be told who
    may make it, so it is refused."""
    if folder is None:
        return None
    try:
        if not corpus.handed_kept(handing.file):
            return None
        areas = corpus.load_areas(areas_file)
        lines = handing.prepare(corpus.kept_handed(handing.file, areas))
    except Exception:
        if calls():
            raise
        return None
    if not lines:
        return None
    lists = drive_lists.DriveLists()
    met = {index for destination, arguments in calls()
           for index in handing.met(lines, destination, arguments, lists)}
    refusing = [lines[index][3] for index in sorted(met) if not _admits(lines[index][3], folder)]
    if not refusing:
        return None
    names = _groups_of(refusing)
    # A group whose name holds that of an area would tell where the area is to a session outside it.
    unsayable = corpus.outward_name_refusals(names, areas) if names else {}
    shown = [name for name in names if name not in unsayable]
    reason = f"area-guard: this {handing.subject} is not handed to a group of this session's folder."
    if not names:
        reason += (f" No group may {handing.verb} it (`corpus-scan.py --settings` names the lines that are "
                   f"not read).")
    elif shown:
        reason += f" Groups that may {handing.verb} it: {', '.join(shown)}."
    if lists.unverified:
        reason += f" (it cannot be checked: {'; '.join(lists.unverified)})"
    asked = ask({each for groups in refusing for name in shown for each, _ in groups.get(name, [])})
    return f"{reason} {asked}" if asked else reason


def _admits(groups: dict[str, GroupFolders], folder: Path) -> bool:
    """Whether `folder` is in one of the groups. A group's folder is met letter for letter, as that widens
    what is let through, and a folder taken out of it in whatever case it is written."""
    return any(holds_as_written(each, folder) and not any(holds(out, folder) for out in taken)
               for folders in groups.values() for each, taken in folders)


def _groups_of(refusing: list[dict[str, GroupFolders]]) -> list[str]:
    """The groups to name for the lines that refused: those every one of them lists, else all they list."""
    shared = [name for name in refusing[0] if all(name in groups for groups in refusing)]
    return shared or list(dict.fromkeys(name for groups in refusing for name in groups))
