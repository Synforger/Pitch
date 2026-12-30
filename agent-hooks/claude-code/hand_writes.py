"""What the entry guard does with a write on this machine: refuse it before the call, or let it run and have what
it changed looked at afterwards. Called by area-guard.py, which reads the writes out of a call, answers what this
file asks of it (Guard) and writes the refusal.

`hand-writes.txt`, among the guard's entry settings, holds one line. `stop`, or no file: every write a session that
read inside an area may not make is refused before the call. `tell`: only what cannot be taken back is (decide),
and the rest runs and is handed to the check after the call. A file that says neither is read as `stop`.

The setting's one line is read here, beside the judgement it switches between; the judgement itself writes nothing
and asks the guard for all it knows of the areas but the area lines.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import area_roles
from path_forms import holds, resolved

#: What the setting says, and what decide answers.
STOP = "stop"
TELL = "tell"

#: What a write does to a path. OVERWRITE may go over what is there; the last two take away what is there.
WRITE = "write"
OVERWRITE = "overwrite"
REMOVE = "remove"
TRASH = "trash"
TAKING_AWAY = frozenset({REMOVE, TRASH})

#: The folders under the home folder whose files leave this machine as they are written.
LEAVING_FOLDERS = ("Library/Mobile Documents", "Library/CloudStorage", "Dropbox")

#: Why a write is refused under `tell` (why_stopped), and what the refusal says of it.
OTHER_BOUNDARY = ", which lies in a boundary this session has not read and does not work in"
OUTSIDE_BOXES = ", a common folder outside the intake boxes"
BETWEEN_TWO = ", the folder of one boundary, while it read two that do not hold each other"
LEAVES_MACHINE = ", which leaves this machine as it is written"
TAKES_ANOTHERS = ", which lies in another area: what is taken away there does not come back"


class Write(NamedTuple):
    """One place a call writes or takes away. `certain`: the call itself says the place (a file tool's path, a
    word of the command line); else it was read out of code, a script or a value the line does not show.
    `may_take`: code whose removals are not read names it, so the write may as well take it away."""

    path: Path
    kind: str
    certain: bool
    may_take: bool = False


class Guard(NamedTuple):
    """What the judgement asks of the guard, for one session."""

    working_in: frozenset[str]                  # the areas its work folder lies in, none with no work folder named
    may_write: Callable[[Path], bool]           # area-guard.py may_write, for the session's marks
    may_remove: Callable[[Path], bool]          # area-guard.py may_remove, for the session's marks
    held_to_intake: Callable[[Path], bool]      # whether the intake boxes hold the session back there
    shut: Callable[[Path], bool]                # whether the line of the innermost marks closes the folder there
    put_there: Callable[[Path], bool]           # whether the session itself left the file there (left_outside)


def load_mode(table: Path) -> tuple[str, str | None]:
    """What `table` (hand-writes.txt) says, and why it could not be taken as written (None when it could, or when
    there is no table). One line that is `stop` or `tell`; blank lines and lines that start with `#` count for none."""
    if not (table.exists() or table.is_symlink()):
        return STOP, None
    try:
        text = table.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return STOP, f"({table} cannot be read ({type(error).__name__}), so hand writes are judged as `{STOP}`)"
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
    if lines in ([STOP], [TELL]):
        return lines[0], None
    return STOP, f"({table} does not hold one line that is `{STOP}` or `{TELL}`, so hand writes are judged as `{STOP}`)"


def leaves_machine(path: Path) -> bool:
    """Whether a file written at `path` (a real path) is carried off the machine by a synced folder."""
    homes = {Path.home(), resolved(Path.home())}
    spelled = {home / folder for home in homes for folder in LEAVING_FOLDERS}
    return any(holds(root, path) for root in spelled | {resolved(root) for root in spelled})


def in_git_folder(path: Path) -> bool:
    """Whether `path` lies in a repository's `.git`, or in a folder named `<name>.git` as a bare repository is:
    a config or a hook written there runs before any check after the call looks at it."""
    return any(part.casefold().endswith(".git") for part in path.parts)


def in_another_area(path: Path, read: set[str], areas: area_roles.Areas, guard: Guard) -> bool:
    """Whether `path` lies in an area that a session which read `read` has not read, that is not around what it
    read and that its work folder does not lie in. What a declaration opens (may_write) is not another area's."""
    owners = area_roles.innermost(path, areas)
    # Not all the work folder may read: what was read here would be shown to the tabs of a folder it only reads.
    around = {name for name, _ in areas for mark in read if area_roles.outer(name, mark, areas)}
    return bool(owners - read - around - guard.working_in) and not guard.may_write(path)


def why_stopped(write: Write, marks: set[str], areas: area_roles.Areas, guard: Guard) -> str | None:
    """Why a session with these marks may not make this write under `tell`, or None where it runs and is looked at
    afterwards. A session that read no area is held to nothing here.

    Taking away: refused where the guard refuses the removal, however the place was read, but for a file the
    session itself left there. Writing: refused where the call itself says the place, and that place leaves
    the machine, is a common folder outside the intake boxes, lies in one of two areas it read side by side, or
    lies in another area (in_another_area). A guessed place is refused in another area alone, and only where the
    write may not be taken back: it may go over what is there, code whose removals are not read names it, or
    it lies in a repository's git folder there (in_git_folder). A file the session itself left there passes."""
    read = marks - {area_roles.EXEMPT, area_roles.NO_AREA}
    if not read:
        return None
    if write.kind in TAKING_AWAY:
        return None if guard.put_there(write.path) or guard.may_remove(write.path) else TAKES_ANOTHERS
    if not write.certain:
        kept_by_nothing = write.kind == OVERWRITE or write.may_take or in_git_folder(write.path)
        if not kept_by_nothing or guard.put_there(write.path):
            return None
        return OTHER_BOUNDARY if in_another_area(write.path, read, areas, guard) else None
    if leaves_machine(write.path):
        return LEAVES_MACHINE
    if guard.held_to_intake(write.path):
        return OUTSIDE_BOXES
    owners = area_roles.innermost(write.path, areas)
    if not owners:
        return None
    if len(area_roles.innermost_marks_for_write(read, areas)) > 1 and guard.shut(write.path):
        return BETWEEN_TWO
    return OTHER_BOUNDARY if in_another_area(write.path, read, areas, guard) else None


def decide(write: Write, marks: set[str], areas: area_roles.Areas, guard: Guard) -> str:
    """STOP or TELL for one write of a session with these marks (see why_stopped)."""
    return STOP if why_stopped(write, marks, areas, guard) else TELL
