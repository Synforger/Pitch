"""The files a command line writes with every byte of their content in the line: a heredoc with a quoted delimiter
that `cat` or `tee` puts into one file.

Used by after_notices_calls.py and after_notices_replay.py. Nothing here reads a file or runs a command, so a test
calls it as it is. The line is split with the guard's own reader (shell_commands.py).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import shell_commands  # noqa: E402

HEREDOC_OPERATORS = ("<<", "<<-")
#: The redirections that replace a file's content. One that appends leaves content the line does not tell.
REPLACES = (">", ">|")
NOWHERE = "/dev/null"
#: The commands that change the folder a later relative path is read from.
FOLDER_CHANGES = ("cd", "pushd", "popd")
#: What quotes a heredoc's delimiter, so that the shell fills nothing into the body.
QUOTING = "'\"\\"


class Heredoc(NamedTuple):
    """One file a line writes, by its path, and the content it gets."""

    path: str
    content: str


class _Simple(NamedTuple):
    words: list[shell_commands.Word]
    outputs: list[tuple[str, shell_commands.Word]]
    bodies: list[tuple[str, bool]]      # (body, whether its delimiter is quoted)


def _simple_commands(line: str) -> list[tuple[_Simple, str]]:
    """Each simple command of the line with the operator that ends it, in the order written."""
    places: list[tuple[int, int]] = []
    tokens = shell_commands._tokens(line, places=places)
    found: list[tuple[_Simple, str]] = []
    current = _Simple([], [], [])
    at = 0
    while at < len(tokens):
        token = tokens[at]
        if token[0] == "word":
            current.words.append(token[1])
        elif token[0] == "redirect" and at + 1 < len(tokens) and tokens[at + 1][0] in ("word", "heredoc"):
            operator, target = token[1], tokens[at + 1]
            if operator in HEREDOC_OPERATORS:
                start, end = places[at + 1]
                quoted = any(mark in line[start:end] for mark in QUOTING)
                current.bodies.append((str(target[1][0] or ""), quoted))
            else:
                current.outputs.append((operator, target[1]))
            at += 1
        elif token[0] in ("control", "break"):
            operator = token[1] if token[0] == "control" else "\n"
            if current.words or current.outputs or current.bodies or operator in "()":
                found.append((current, operator))
                current = _Simple([], [], [])
        at += 1
    found.append((current, ""))
    return found


def _target(command: _Simple) -> shell_commands.Word | None:
    """The one file a `cat` or `tee` of a heredoc replaces, or None."""
    if len(command.bodies) != 1 or not command.bodies[0][1] or not command.words:
        return None
    name, arguments = command.words[0], command.words[1:]
    written = [(operator, target) for operator, target in command.outputs if target != NOWHERE]
    if name == "cat" and arguments in ([], ["-"]) and len(written) == 1 and written[0][0] in REPLACES:
        return written[0][1]
    if name == "tee" and len(arguments) == 1 and not arguments[0].startswith("-") and not written:
        return arguments[0]
    return None


def heredoc_writes(line: str, cwd: str, home: str) -> list[Heredoc]:
    """The files the line writes whose paths it spells out and whose content it holds. A relative path is read from
    the folder a plain `cd` before it leads to; where the line does not tell that folder, it is left out."""
    if "<<" not in line:
        return []
    try:
        commands = _simple_commands(line)
    except ValueError:
        return []
    folder: str | None = cwd or None
    found = []
    for command, ended_by in commands:
        if command.words and command.words[0] in FOLDER_CHANGES:
            argument = command.words[1] if len(command.words) == 2 else None
            plain = command.words[0] == "cd" and argument is not None and not (argument.expands or argument.globs) \
                and argument != "-" and ended_by not in ("|", "&")
            moved = _placed(argument, folder, home) if plain else None
            folder = moved
        target = _target(command)
        if target is not None and not (target.expands or target.globs):
            path = _placed(target, folder, home)
            if path is not None:
                body = command.bodies[0][0]
                found.append(Heredoc(path, f"{body}\n" if body else ""))
        if ended_by in "()" and ended_by:
            folder = None
    return found


def _placed(word: str, folder: str | None, home: str) -> str | None:
    """The full path a word names from `folder`, or None when it is relative and the folder is not known."""
    if word == "~" or word.startswith("~/"):
        return home + word[1:]
    if word.startswith("~"):
        return None
    if os.path.isabs(word):
        return str(word)
    return os.path.join(folder, word) if folder else None
