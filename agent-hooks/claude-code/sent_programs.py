"""The commands of a line as the shell runs them, for reading what they send (`outgoing.py`).

Two spellings hide which program runs: a variable in the program's place (`PY=python3; $PY send.py`), and a
folder put in front of PATH (`PATH=$PWD/bin:$PATH cat notes.md` runs `bin/cat`). Where the line settles either
one, the command is given the program it runs. Only what is sent is read this way: what a command writes on
this machine is read from the line as it stands. A shell handed `<( ... )` as its script is read here as the
pipe that runs the same code too (calls.substituted_scripts).
"""

from __future__ import annotations

import os
import re

import destination_words
import given_variables
from calls.substituted_scripts import with_scripts_piped
from shell_commands import Command, Input, simple_commands

#: A word that is one variable and nothing else.
ONE_VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)\})")
#: Folders the machine's own programs sit in: a PATH that leads with one changes no program's meaning here.
SYSTEM_FOLDERS = ("/bin", "/sbin", "/usr", "/opt/homebrew", "/Library")


def commands_of(command: str, cwd: str, fed: Input | None = None) -> list[Command]:
    """simple_commands of the line, each followed by the command a variable in its program's place stands for.
    What is typed is always kept: a resolved command is one more to read. Raises ValueError as simple_commands
    does."""
    commands = simple_commands(with_scripts_piped(command), fed=fed)
    if "$" not in command:
        return commands
    values = destination_words.known_values(command)
    out = []
    for one in commands:
        out.append(one)
        found = ONE_VARIABLE.fullmatch(one[0][0])
        if found and (value := values.get(found.group(1) or found.group(2), "").split()):
            out.append(Command([*value, *one[0][1:]], one[1], in_substitution=one.in_substitution, places=one.places))
    return out


def files_of(command: str, cwd: str, fed: Input | None = None) -> list[Command]:
    """commands_of, and after each bare name a folder put on PATH holds, the command that runs that file:
    for reading it as the code it is."""
    commands = commands_of(command, cwd, fed)
    if "PATH" not in command or not (folders := put_first(command, cwd)):
        return commands
    out = []
    for one in commands:
        out.append(one)
        words, stdin = one
        if os.sep in words[0]:
            continue
        here = next((path for folder in folders if os.path.isfile(path := os.path.join(folder, words[0]))), None)
        if here is not None:
            out.append(Command([here, *words[1:]], stdin, in_substitution=one.in_substitution, places=one.places))
    return out


def put_first(command: str, cwd: str) -> list[str]:
    """The folders the line puts on PATH that are none of the machine's own."""
    folders = []
    for step in given_variables.given(command):
        name, _, value = step.word.partition("=")
        if step.kind != "set" or name.rstrip("+") != "PATH":
            continue
        for part in value.strip("'\"").split(":"):
            part = part.replace("${PWD}", cwd).replace("$PWD", cwd).replace("${HOME}", "~").replace("$HOME", "~")
            if not part or "$" in part:
                continue
            folder = os.path.normpath(os.path.join(cwd, os.path.expanduser(part)))
            if not folder.startswith(SYSTEM_FOLDERS):
                folders.append(folder)
    return list(dict.fromkeys(folders))
