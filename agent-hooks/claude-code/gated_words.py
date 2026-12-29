"""A command line with something put ahead of each `ssh`, `scp` and `rsync` it runs, at the very place each is typed.

What such a program is handed is often known only as the line runs (`ssh h "ls $T"`). The guard then puts its gate
(send_gate.py) ahead of the program, so that the gate is handed the words as the shell has filled them in and judges
those. Called by outgoing.py, which asks whether every send it cannot tell can be put behind the gate, and by
area-guard.py, which writes the line that runs. Only the text of the line is read here.

The gate has to be what the shell runs, so a line is given back only where that is certain from its words: the
program is typed plainly, the words ahead of it are the shell's own or of programs that start the next word on this
machine as this user (STARTS_HERE), and the line reads as it did but for the words put in. A program named in a
line inside a quoted word (`bash -c '...'`, `eval`) is not reached: its send stays as it is judged without the gate.
"""

from __future__ import annotations

import os

from programs import registry
from shell_commands import NESTED, Word, _commands, _tokens, program_of

GATED = frozenset({"ssh", "scp", "rsync"})
#: The programs that start the word after their own as this user, on this machine.
STARTS_HERE = frozenset({"caffeinate", "command", "env", "exec", "find", "gtimeout", "nice", "nohup", "stdbuf", "time",
                         "timeout", "xargs"})


class _Unplaced(Exception):
    """A gated program stands where nothing can be put ahead of it for certain."""


def placed(line: str, ahead: tuple[str, ...]) -> str | None:
    """The line with the words `ahead` before each gated program that is handed something; None where it runs none, or
    one of them cannot be placed. The words are put in as they are: they hold nothing a shell reads."""
    try:
        starts = sorted(set(_starts(line, 0, 0)))
        if not starts:
            return None
        put = " ".join(ahead) + " "
        out, done = [], 0
        for start in starts:
            out += [line[done:start], put]
            done = start
        text = "".join(out) + line[done:]
        return text if _read(text, ahead) == _read(line, ()) else None
    except (_Unplaced, ValueError):
        return None


def _starts(line: str, base: int, depth: int) -> list[int]:
    """Where each gated program of the line begins, counted from `base`, those of the lines inside it too."""
    if depth > NESTED:
        return []
    places: list[tuple[int, int]] = []
    tokens = _tokens(line, places=places)
    at_word = {id(token[1]): at for at, token in enumerate(tokens) if token[0] == "word"}
    found = []
    for words, *_ in _commands(tokens):
        for run in _runs(words, 0):
            if os.path.basename(run[0]) not in GATED or len(run) < 2:
                continue        # `case $x in ssh)` reads as the word alone: nothing is handed to it
            at = at_word.get(id(run[0]))
            if at is None or line[slice(*places[at])] not in GATED or _is_listed(tokens, at) \
                    or not _starts_here(words, run[0]):
                raise _Unplaced
            found.append(base + places[at][0])
    for token, (start, end) in zip(tokens, places):
        if token[0] != "inner":
            continue
        if line[start:end].count(token[1]) == 1:
            found += _starts(token[1], base + start + line[start:end].index(token[1]), depth + 1)
        elif _starts(token[1], 0, depth + 1):
            raise _Unplaced
    return found


def _runs(words: list[Word], depth: int) -> list[list[Word]]:
    """The commands these words run, those a program among them runs from its own words too (`find -exec`)."""
    program, _, nested = program_of(words)
    inside = [run for each in (nested if depth < NESTED else []) for run in _runs(each, depth + 1)]
    return [*inside, *([program] if program else [])]


def _is_listed(tokens: list[tuple], at: int) -> bool:
    """Whether the word is the first of an array's list (`A=(ssh h)`) or the name of a function (`ssh () {`)."""
    follows = tokens[at + 1] if at + 1 < len(tokens) else ("break",)
    first = at
    while first and tokens[first - 1][0] in ("word", "inner"):
        first -= 1
    listed = first > 1 and tokens[first - 1][:2] == ("control", "(") and tokens[first - 2][0] == "word" \
        and tokens[first - 2][1].endswith("=")
    return listed or follows[:2] == ("control", "(")


def _starts_here(words: list[Word], program: Word) -> bool:
    """Whether each program that hands on the words up to `program` starts it here, as this user."""
    before = []
    for word in words:
        if word is program:
            break
        before.append(os.path.basename(word))
    runners = registry.names_with("runs_rest", form=None) | registry.names_with("code")
    return not (runners & set(before)) - STARTS_HERE


def _read(line: str, ahead: tuple[str, ...]) -> list[tuple]:
    """The line's tokens in a form two readings are compared in, without the words `ahead` wherever they stand."""
    put = " ".join(ahead) + " " if ahead else ""
    out: list[tuple] = []

    def text_of(word: Word | None) -> tuple:
        text = str(word or "")
        return text.replace(put, "") if put else text, getattr(word, "expands", None), getattr(word, "globs", None)

    for token in _tokens(line):
        if token[0] == "word":
            out.append(("word", *text_of(token[1])))
        elif token[0] == "heredoc":
            out.append(("heredoc", *text_of(token[1][0])))
        elif token[0] == "inner":
            out.append(("inner", tuple(_read(token[1], ahead))))
        else:
            out.append(token)
        if ahead and tuple(each[1] for each in out[-len(ahead):] if each[0] == "word") == ahead:
            del out[-len(ahead):]
    return out
