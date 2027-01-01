"""The folders no session puts anything into, as the machine's no-put.txt lists them: a session reads what
lies there and takes it out, and writes, makes or copies nothing there, whatever it has read and wherever it
works. Called by area-guard.py, which reads the places a command writes and asks here for the refusal, and,
while it reads them, what a `mkdir` or a `git` makes and what Python code is known to write.

The table is written as closed.txt is and read by the same reader (closed_files.ClosedFiles): one folder a
line, from `/` or `~/`, a `#` after a blank starting a comment. A place is told by where its links lead.

A command's places come in two lists. The known ones are what a command is read to write for certain: they
are refused in a listed folder. The others are what code names to a call the guard does not know (a library
that may read the file or save one): they are refused only where nothing is there yet, a new name handed to
such a call being taken for something put there.

Reads the table, where links lead and whether a place is there; it writes nothing.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from pathlib import Path

import closed_files
import code_writes
import new_repositories
from later import later_pattern

REFUSAL = ("area-guard: no session puts anything into {folder}: it is listed in {table}, and this call writes "
           "{place}. Put it in a folder of your own work; reading what is there and moving it out pass")
BROKEN = "area-guard: {why}, so every call is refused until it is fixed (a Read or an Edit of it passes)"

MKDIR_VALUED = {"-m", "--mode"}
CLONE_VALUED = new_repositories.CLONE_VALUED | {
    "-c", "--config", "-j", "--jobs", "-u", "--upload-pack", "--filter", "--reference", "--reference-if-able",
    "--separate-git-dir", "--server-option", "--shallow-exclude", "--shallow-since", "--template"}
INIT_VALUED = new_repositories.INIT_VALUED | {"--separate-git-dir", "--template"}
WORKTREE_VALUED = new_repositories.WORKTREE_VALUED | {"--reason"}
#: A copy by `shutil`, which the program table reads as writing both names it is handed: as it is called, and
#: the names a `from shutil import ...` takes.
COPY_CALL = re.compile(r"\bshutil\.copy(?:2|file|tree)?\b")
FROM_SHUTIL = re.compile(r"(?<=\bfrom shutil import )[\w \t,]+")
COPY_NAME = later_pattern(r"\b(copy(?:2|file|tree)?)\b(\s+as\s+\w+)?")
#: The name of a program that copies or moves, where it begins a command code runs (`['cp', ...]`, `'cp a b'`).
RUN_COPIER = re.compile(r"""(["'])(?:cp|mv|ditto|rsync)(?=\1|\s)""")
#: How a name begins whose value is known only as the command runs.
ONLY_AS_IT_RUNS = ("$", "`")

#: The places a command writes: (command, cwd, whether a path lies in a listed folder) -> (known, others).
CommandPlaces = Callable[[str, str, Callable[[Path], bool]], tuple[Iterable[Path], Iterable[Path]]]


def refusal(table: Path, tool: str, args: dict, cwd: str, *, file_tools: set[str], mends: bool,
            resolve: Callable[[str, str], Path], command_places: CommandPlaces) -> str | None:
    """Why a call is refused for the folders nothing is put into, or None. `file_tools` are the tools that
    write the file they name; `mends` is whether this call reads or edits the table itself, which is all that
    passes while the table cannot be read."""
    try:
        listed = closed_files.ClosedFiles.load(table)
    except closed_files.ClosedFilesBroken as broken:
        return None if mends else BROKEN.format(why=broken)
    if listed is None:
        return None
    others: Iterable[Path] = ()
    if tool == "Bash":
        known, others = command_places(args.get("command", ""), cwd, listed.closes)
    elif tool in file_tools:
        known = [resolve(args[key], cwd) for key in ("file_path", "notebook_path") if args.get(key)]
    else:
        return None
    place = next((place for place in known if listed.closes(place)), None) or next(
        (place for place in others
         if listed.closes(place) and not holds_run_value(place) and not os.path.exists(place)), None)
    if place is None:
        return None
    return REFUSAL.format(folder=_listed_folder(listed, place), table=table, place=place)


def made(tool: str, args: list[str], operands: Callable[[list[str], set[str]], list[str]],
         git_valued: frozenset[str]) -> list[str]:
    """The names a `mkdir`, a `git init`, a `git clone` or a `git worktree add` makes, from the folder the
    command stands in. `operands` gives the words that are no option and no option's value; `git_valued` are
    git's options that take a value before the subcommand."""
    if tool == "mkdir":
        return operands(args, MKDIR_VALUED)
    if tool != "git":
        return []
    folder, at = "", 0
    while at < len(args) and args[at].startswith("-"):
        if args[at] == "-C" and at + 1 < len(args):
            folder = os.path.join(folder, os.path.expanduser(args[at + 1]))
        at += 2 if args[at] in git_valued else 1
    sub, rest = args[at:at + 1], args[at + 1:]
    names: list[str] = []
    if sub == ["init"]:
        names = operands(rest, INIT_VALUED)[:1] or ["."]
    elif sub == ["clone"] and (found := operands(rest, CLONE_VALUED)):
        names = [found[-1] if len(found) > 1 else re.split(r"[/:]", found[0].rstrip("/"))[-1].removesuffix(".git")]
    elif sub == ["worktree"] and rest[:1] == ["add"]:
        names = operands(rest[1:], WORKTREE_VALUED)[:1]
    return [os.path.join(folder, os.path.expanduser(name)) for name in names]


def python_writes(code: str, paths_of: Callable[[str], Iterable[str]]) -> list[str]:
    """The paths Python code is known to write, but for those it only carries away: the source of a move or
    a removal, and of a `shutil` copy, which is asked about as the move it would be. A `cp` or `mv` the code
    runs is left to the reading of that command line, which tells its source from where it puts it, so its
    words count for nothing here. `paths_of` gives the paths a piece of source names."""
    known = code_writes.python.written_code(RUN_COPIER.sub(r"\1cat", code), known_writes_only=True, operands=False)
    carried = set(paths_of(code_writes.python.taken_away_code(_copies_as_moves(code))))
    return [path for path in paths_of(known) if path not in carried]


def _copies_as_moves(code: str) -> str:
    """`code` with each `shutil` copy written as the move, whose source the reading of code tells apart."""
    return FROM_SHUTIL.sub(
        lambda names: COPY_NAME.sub(lambda name: "move" + (name[2] or f" as {name[1]}"), names[0]),
        COPY_CALL.sub("shutil.move", code))


def begins_as_it_runs(name: str) -> bool:
    """Whether a name, as written, begins with a value known only as the command runs (`"$out"`, `"$d/f"`):
    that value may be a path from anywhere, so where it is put is not told."""
    return name.startswith(ONLY_AS_IT_RUNS)


def holds_run_value(place: Path) -> bool:
    """Whether a name of a path is, or begins with, a value known only as the command runs."""
    return any(part.startswith(ONLY_AS_IT_RUNS) for part in place.parts)


def _listed_folder(listed: closed_files.ClosedFiles, place: Path) -> Path:
    """The outermost folder of a held place that the table lists."""
    return next(folder for folder in (*reversed(place.parents), place) if listed.closes(folder))
