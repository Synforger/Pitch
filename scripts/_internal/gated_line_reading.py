"""The ssh, scp, sftp and rsync calls of one Bash line and of the code the line hands on, and how each stands: how
the settings hold the machine it calls, and what feeds its input. Used by count_gated_lines.py.

The reading leans to taking too much: what it takes for a call is read by a person, what it misses is not.
The parts of the version counted (gated_words, shell_commands, send-scan.py) are handed in, never imported here.
"""
from __future__ import annotations

import os
import re
from types import ModuleType
from typing import NamedTuple

#: The most input the gate takes (send_gate.MOST_BYTES). Above it a send to a machine of the settings is stopped.
MOST_BYTES = 8 * 1024 * 1024
#: How deep code within code is followed.
MOST_DEPTH = 4
SHELLS = frozenset({"bash", "zsh", "sh", "dash"})
#: The one-letter options that take a value. sftp has a table of its own.
VALUED = frozenset("bcDEeFIiJLlmOoPpRSWw")
SFTP_VALUED = frozenset("BDFJPRSXbcilos")
STARTS_SENDER = re.compile(r"(?<![\w.-])(?:ssh|scp|sftp|rsync) ")
PLAIN_HOST = re.compile(r"[\w.-]+")


class Use(NamedTuple):
    """One call of ssh, scp, sftp or rsync in a line."""

    program: str
    words: list[str]
    stdin: object
    depth: int      # 0 = written on the line itself, 1 and more = in code the line hands on


class LineReader:
    """Takes the calls of one line, those of the code it hands on included."""

    def __init__(self, gated: ModuleType, shell: ModuleType) -> None:
        self.gated, self.shell = gated, shell
        self.uses: list[Use] = []
        self.is_unread = False

    def read(self, code: str, depth: int = 0, inherited: object = None) -> None:
        """`inherited` is the input the shell running `code` passes on: an ssh in it with no input of its own reads it."""
        if depth > MOST_DEPTH:
            return
        try:
            tokens = self.shell._tokens(code)
            commands = self.shell._commands(tokens)
        except ValueError:
            self.is_unread = True
            return
        for token in tokens:
            if token[0] == "inner":
                self.read(token[1], depth + 1)
        for place, (words, own, *_) in enumerate(commands):
            stdin = inherited if own is None else own
            self._read_values(words, depth)
            fed = stdin[1] if isinstance(stdin, tuple) and len(stdin) == 2 and stdin[0] == "text" else None
            if words and os.path.basename(str(words[0])) == "cat" and isinstance(fed, str):
                self.read(fed, depth + 1)       # a heredoc written to a file that is run afterwards
            if words and str(words[0]) == "eval":
                self.read(" ".join(map(str, words[1:])), depth + 1, stdin)
                continue
            for run in self.gated._runs(words, 0):
                self._read_run([str(word) for word in run], stdin, fed, self.gated.piped_words(commands, place), depth)

    def _read_values(self, words: list[str], depth: int) -> None:
        """A value that may be run later (`C="ssh ..."; eval "$C"`)."""
        for word in map(str, words):
            name, mark, value = word.partition("=")
            if mark and name.isidentifier() and STARTS_SENDER.search(value):
                self.read(value, depth + 1)

    def _read_run(self, run: list[str], stdin: object, fed: str | None, piped: list[str], depth: int) -> None:
        program = os.path.basename(run[0])
        if program in self.gated.GATED:
            if len(run) > 1:
                self.uses.append(Use(program, run[1:], stdin, depth))
        elif program in SHELLS:
            for code in [word for before, word in zip(run, run[1:]) if re.fullmatch(r"-\w*c", before)]:
                self.read(code, depth + 1, stdin)
            for code in [*map(str, piped), *([fed] if fed else [])]:
                self.read(code, depth + 1)


def machines_of(use: Use) -> list[str]:
    """The words of a call that name the other machine."""
    found, at = [], 0
    valued = SFTP_VALUED if use.program == "sftp" else VALUED
    while at < len(use.words):
        word = use.words[at]
        if word.startswith("-"):
            at += 2 if len(word) == 2 and word[1] in valued else 1
            continue
        if use.program in ("ssh", "sftp"):
            return [word.split(":")[0]]
        if ":" in word:
            found.append(word.split(":")[0])
        at += 1
    return found


def standing_of(word: str, places: ModuleType) -> str:
    """How the settings hold the machine a word names."""
    host = word.rsplit("@", 1)[-1]
    if not PLAIN_HOST.fullmatch(host):
        return "variable"
    where, is_ordered = places.find(f"host:{host}")
    if is_ordered:
        return "needs an order"
    return "undeclared" if where == places.UNDECLARED else "declared"


def input_of(use: Use, folder: str) -> str:
    """What feeds a call. Only a pipe and more than the gate takes may be stopped."""
    if use.stdin is None:
        return "none"
    kind, source = use.stdin if isinstance(use.stdin, tuple) and len(use.stdin) == 2 else ("unknown", "")
    if kind == "file" and isinstance(source, str):
        try:
            size = os.path.getsize(os.path.join(folder, os.path.expanduser(source)))
        except (OSError, ValueError):
            return "file (gone now)"
        return "over 8 MB" if size > MOST_BYTES else "file"
    return "text" if kind == "text" else "pipe or unknown"
