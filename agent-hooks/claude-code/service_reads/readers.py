"""Whether the folder a session works in may make a reading call that the areas hand to groups of
sessions (`readers.txt`, read by the private-document scan, `kept_readers`).

Called by area-guard.py before the call is judged against `reads.txt`. It only refuses: it marks no
session and opens nothing that `reads.txt` keeps closed. The lines are matched as those of
`reads.txt` are (rules.py), each line standing where an area stands there, so that every line a call
meets comes back, and the folder has to be in a group of each of them.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType

from path_forms import holds_as_written
from service_reads import list_files, rules
from service_reads.drive_lists import DriveLists

#: A line as the scan reads it (`kept_readers`): (file, destination pattern, conditions, {group: folders}).
ReaderLine = tuple[Path, str, tuple[tuple[str, str], ...], dict[str, list[Path]]]
#: (destination, arguments) of each thing a call reads from a service.
Calls = list[tuple[str, dict]]


def refusal(corpus: ModuleType, areas_file: Path, calls: Callable[[], Calls], folder: Path | None,
            ask: Callable[[set[Path]], str]) -> str | None:
    """Why the session working in `folder` may not make this call, or None when it may, as every session
    with no work folder may. `corpus` is corpus-scan.py, `calls` gives what the call reads (asked only
    when there is a line to hold it to) and `ask(folders)` whom to ask among the sessions of those
    folders. When the lines cannot be read, a call that reads a service raises: it cannot be told who
    may make it, so it is refused."""
    if folder is None:
        return None
    try:
        if not corpus.readers_kept():
            return None
        areas = corpus.load_areas(areas_file)
        lines = corpus.kept_readers(areas)
    except Exception:
        if calls():
            raise
        return None
    if not lines:
        return None
    lists = DriveLists()
    met = {index for destination, arguments in calls() for index in lines_met(lines, destination, arguments, lists)}
    refusing = [lines[index][3] for index in sorted(met) if not _admits(lines[index][3], folder)]
    if not refusing:
        return None
    names = _readers_of(refusing)
    # A group whose name holds that of an area would tell where the area is to a session outside it.
    unsayable = corpus.outward_name_refusals(names, areas) if names else {}
    shown = [name for name in names if name not in unsayable]
    reason = "area-guard: this read is not handed to a group of this session's folder."
    if not names:
        reason += " No group may read it (`corpus-scan.py --settings` names the lines that are not read)."
    elif shown:
        reason += f" Groups that may read it: {', '.join(shown)}."
    if lists.unverified:
        reason += f" (it cannot be checked: {'; '.join(lists.unverified)})"
    asked = ask({each for groups in refusing for name in shown for each in groups.get(name, [])})
    return f"{reason} {asked}" if asked else reason


def lines_met(lines: list[ReaderLine], destination: str, arguments: dict, lists: DriveLists) -> set[int]:
    """The places in `lines` of those a reading call to `destination` meets, as rules.py meets the lines
    of `reads.txt`: each line goes in with its own place where an area would stand."""
    numbered = [(pattern, str(index), conditions) for index, (_, pattern, conditions, _) in enumerate(lines)]
    # list_files finds the file of each `@<list>` by the line as its own settings file spells it.
    spelled = [("", file, " ".join([pattern, str(index), *(f"{key}={shape}" for key, shape in conditions)]))
               for index, (file, pattern, conditions, _) in enumerate(lines)]
    located = list_files.located(numbered, spelled)
    return {int(index) for index in rules.areas_read(located, destination, arguments, lists)}


def _admits(groups: dict[str, list[Path]], folder: Path) -> bool:
    """Whether `folder` is in one of the groups. Letter for letter, as this widens what is read."""
    return any(holds_as_written(each, folder) for folders in groups.values() for each in folders)


def _readers_of(refusing: list[dict[str, list[Path]]]) -> list[str]:
    """The groups to name for the lines that refused: those every one of them lists, else all they list."""
    shared = [name for name in refusing[0] if all(name in groups for groups in refusing)]
    return shared or list(dict.fromkeys(name for groups in refusing for name in groups))
