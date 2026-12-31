"""The one Python call of the command line being judged: its code and the folders its imports start from.
read_only_imports asks, to read what that code imports as Python would find it.

Only a line in which nothing else can put a file in place is told: its other commands are a `cd` at its head
and programs that only read, nothing is redirected into a file, and nothing stands in a substitution or in a
line handed to another program (`bash -c`). The call is a Python by its name or the machine's own, started by no
other program, with no option that brings in code. So what is on the disk as the line is judged is what the call
imports, from the folders told.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import NamedTuple

from calls import program_runs, python_imports, texts
from calls.line import current
from calls.shell_assignments import steps
from code_writes import python
from shell_commands import ASSIGNMENT, WRITES, Word, _tokens, expands, globs, simple_commands

#: Variables of the line that change neither the program that runs nor where it looks, beyond PYTHONPATH.
PLAIN_PYTHON_VARIABLES = frozenset({"PYTHONPATH", "PYTHONIOENCODING", "PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE"})
#: Variables that change what a program, a folder's spelling or the shell's words stand for.
MOVING_VARIABLES = re.compile(r"HOME|PATH|IFS|CDPATH|BASH_ENV|ENV|PYTHON\w*|LD_\w+|DYLD_\w+")
#: A redirection of both streams or of a descriptor: into a file when its word is neither a number nor `-`.
DESCRIPTOR_REDIRECT = ">&"
#: A `cd` to a folder written out, at the head of the line: the one move that is followed.
LEADING_CD = re.compile(r"\s*cd[ \t]+([\w~./][\w~./+@-]*)[ \t]*(?:&&|;|\n)")
#: The option letters of Python that change neither what code runs nor where it looks, but for `I`, `E` and `P`,
#: which the folders are told by.
PLAIN_FLAGS = frozenset("IEPBuOqs")


class LineCall(NamedTuple):
    """A Python call, as far as its imports need it."""

    code: str
    here: str                       # the folder it stands in
    folders: tuple[Path, ...]       # where it looks before the code adds to `sys.path`
    file: str | None                # `__file__`: the file as the command names it, made absolute, no link followed


def of(command: str, here: str) -> LineCall | None:
    """The Python call of `command`, standing in `here`, or None where the line is not one this can tell."""
    rest = command
    if lead := LEADING_CD.match(command):
        here = os.path.normpath(os.path.join(here, os.path.expanduser(lead[1])))
        if not os.path.isdir(here):
            return None
        rest = command[lead.end():]
    try:
        commands = simple_commands(rest)
        tokens = _tokens(rest)
    except ValueError:
        return None
    if _writes_a_file(tokens) or _moves_things(command):
        return None
    found: tuple[list[Word], tuple[str, str] | None] | None = None
    for each in commands:
        words = each.words
        if each.in_substitution or len(each.places) != 1:
            return None
        if python.PYTHON_PROGRAM.fullmatch(os.path.basename(words[0])):
            if found is not None or not _is_started_alone(words, tokens[each.places[0][1]:]):
                return None
            found = (words, each.stdin)
        elif not python.only_reads([str(word) for word in words], False):
            return None
    return None if found is None else _call(found[0], found[1], command, here)


def _is_started_alone(words: list[Word], from_its_start: list[tuple]) -> bool:
    """Whether the shell starts this Python itself, on words the line spells: no program stands ahead of it (`env -C`
    moves it, `xargs` adds words), and it is named bare or as one of the machine's."""
    if any(expands(word) or globs(word) for word in words) \
            or "/" in words[0] and not python.SYSTEM_PYTHON.fullmatch(words[0]):
        return False
    first = next((token[1] for token in from_its_start
                  if token[0] == "word" and not ASSIGNMENT.fullmatch(token[1])), None)
    return first == words[0]


def _writes_a_file(tokens: list[tuple]) -> bool:
    for token, after in zip(tokens, [*tokens[1:], ("break",)]):
        if token[0] != "redirect" or token[1] not in (*WRITES, DESCRIPTOR_REDIRECT):
            continue
        target = after[1] if after[0] == "word" else ""
        if target != "/dev/null" and not (token[1] == DESCRIPTOR_REDIRECT and (target.isdigit() or target == "-")):
            return True
    return False


def _moves_things(command: str) -> bool:
    names = [step.word.partition("=")[0].rstrip("+") for step in steps(command) if step.kind == "set"]
    return any(MOVING_VARIABLES.fullmatch(name) and name not in PLAIN_PYTHON_VARIABLES for name in names)


def _call(words: list[Word], stdin: tuple[str, str] | None, command: str, here: str) -> LineCall | None:
    called = python_imports.invocation(words)
    if called is None or called.module is not None or called.warnings or not called.flags <= PLAIN_FLAGS \
            or any(word.startswith(("-X", "-W", "--")) and word != "--" for word in words[1:]):
        return None
    code, file, script_folder = called.code, None, here
    if code is None:
        run = program_runs.run_of(list(words), here, current())
        if run is None:
            return None
        if run[1] == program_runs.STDIN:
            code = stdin[1] if stdin is not None and stdin[0] == "text" else None
        else:
            path = texts.resolved(run[1], here)
            named = os.path.expanduser(run[1])
            if ".." in Path(named).parts:        # versions of Python differ in how they write it out
                return None
            # a relative name is joined to the folder the call stands in as the system tells it, links followed
            file = named if os.path.isabs(named) else os.path.join(os.path.realpath(here), named)
            # Python looks beside the file a link leads to, while `__file__` stays the link
            code, script_folder = texts.disk_text(path), os.path.dirname(os.path.realpath(path))
    if code is None:
        return None
    folders = [] if {"I", "P"} & called.flags else [Path(script_folder)]
    if not {"I", "E"} & called.flags:
        if "PYTHONHOME" in os.environ:
            return None
        given = python_imports.startup_variables(command).get("PYTHONPATH", [])
        if any("$" in value or "`" in value or "~" in value for value in given):
            return None
        for value in [*given, *filter(None, [os.environ.get("PYTHONPATH")])]:
            folders += [texts.resolved(entry or ".", here) for entry in value.split(os.pathsep)]
    return LineCall(code, here, tuple(folders), file)
