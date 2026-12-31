"""What the commands of a line read on their standard input, told from its tokens (shell_commands): what a redirection
gives, what a group or a `exec` feeds the commands in it, what the line puts into a descriptor, and which groups are
the bodies of functions, whose calls feed them. Nothing here touches a file.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from shell_commands import Word

# The words a command follows within its own step, and the operators that pipe.
LEADS = frozenset({"if", "then", "else", "elif", "do", "while", "until", "!", "{"})
PIPES = frozenset({"|", "|&"})
# The words after which a command begins within its own step: `{` there opens a group.
HEADS = LEADS | {"time", "-p", "coproc", "always", "]]"}
# What opens a group of commands at the head of one, by the word that closes it: what the group is fed, each command
# in it reads. A `( )` is one too.
GROUPS = {"{": "}", "for": "done", "while": "done", "until": "done", "select": "done", "if": "fi", "case": "esac"}
# The standard input of a command a pipe feeds, and of one that reads a descriptor the line puts nothing into.
A_PIPE = ("unknown", "a pipe")
UNFILLED = ("unknown", "a descriptor the line does not fill")
# The number of a descriptor written before a redirection (`3< f`), where one other than standard input is meant.
NUMBERED = re.compile(r"(?<![^\s;&|()<>])0*[1-9]\d*$")


class Input(tuple):
    """A standard input, the pair a Command holds, with what its line tells of it for a reader that follows what the
    line makes (told_inputs.py): the words of the one command that pipes into it, and the file it is, as written. The
    pair is what bash gives the command; zsh gives it every input written for it, and `also` are the others.
    `inherited` is whether it was written for what the command stands in (a group, the command whose words hold its
    line, a call of its function) and not for the command."""

    fed_by: tuple[Word, ...]
    file: str | None
    also: tuple[Input, ...]
    inherited: bool

    def __new__(cls, kind: str, source: str, *, fed_by: tuple[Word, ...] = (), file: str | None = None,
                also: tuple[Input, ...] = (), inherited: bool = False) -> Input:
        made = super().__new__(cls, (kind, source))
        made.fed_by, made.file, made.also, made.inherited = fed_by, file, also, inherited
        return made


def held_by(read: Input | None) -> tuple | None:
    """All an input holds, for the key of an answer that is kept: an Input is compared by its pair alone, and the words
    piping into it, each with how the shell takes it, its file and the inputs beside it change what is read."""
    if read is None:
        return None
    words = tuple((str(word), *(getattr(word, name, None) for name in ("expands", "globs", "found", "bare")))
                  for word in read.fed_by)
    return tuple(read), words, read.file, tuple(map(held_by, read.also)), read.inherited


def joined(reads: list[Input], *, inherited: bool = False) -> Input:
    """Several inputs of one command as one: the last as the pair, the others beside it."""
    every = [each for read in reads for each in (*read.also, read)]
    *first, last = every
    return Input(*last, fed_by=last.fed_by, file=last.file, also=tuple(first), inherited=inherited)


# --- the inputs of groups ----------------------------------------------------------------------

class FedGroup(NamedTuple):
    first: int      # the token the group begins at
    last: int       # its last token
    reads: list[tuple[tuple[str, str], tuple[Word, ...]]]   # (input, the words piping it in), bash's one last


class Body(NamedTuple):
    first: int      # the token the body of a function begins at
    last: int
    name: str


def program_at(tokens: list[tuple], start: int) -> int:
    """The token of the program of the command that begins at `start`, past the words that lead it."""
    at = start
    while at < len(tokens) and tokens[at][0] == "word" \
            and (tokens[at][1] in HEADS | {"function", "repeat"} or tokens[at:at + 2] == [("word", "}"), ("word", "always")]):
        at += 2 if tokens[at][1] in ("function", "repeat") else 1
    return at


def innermost(spans: list, at: int):
    """The one of `spans` (with `first` and `last`) that holds the token `at` and begins last, or None."""
    return max((span for span in spans if span.first <= at <= span.last), key=lambda span: span.first, default=None)


def piped_from(tokens: list[tuple], at: int) -> int | None:
    """The token of the pipe that stands before the token `at`, or None."""
    before = at - 1
    while before >= 0 and tokens[before][0] == "break":
        before -= 1
    return before if before >= 0 and tokens[before][0] == "control" and tokens[before][1] in PIPES else None


def _pipe_into(tokens: list[tuple], at: int) -> list[tuple[tuple[str, str], tuple[Word, ...]]]:
    """What a pipe before the group that begins at `at` feeds it, with the words of the command that pipes."""
    if (pipe := piped_from(tokens, at)) is None:
        return []
    first = pipe
    while first and tokens[first - 1][0] not in ("control", "break"):
        first -= 1
    words = tuple(tokens[each][1] for each in range(first, pipe)
                  if tokens[each][0] == "word" and not (each and tokens[each - 1][0] == "redirect"))
    return [(A_PIPE, words)]


def _redirected(tokens: list[tuple], at: int, numbered: frozenset[int]) \
        -> tuple[list[tuple[tuple[str, str], tuple[Word, ...]]], int]:
    """The inputs the redirections from the token `at` on give, and the token after them."""
    found = []
    while at < len(tokens) and tokens[at][0] in ("redirect", "inner"):
        target = tokens[at + 1] if at + 1 < len(tokens) else ("break",)
        if tokens[at][0] == "redirect" and target[0] in ("word", "heredoc"):
            if at not in numbered and (read := read_input(tokens[at][1], target)):
                found.append((read, ()))
            at += 1
        at += 1
    return found, at


def descriptors_of(tokens: list[tuple], numbers: dict[int, int]) \
        -> dict[int, list[tuple[tuple[str, str], tuple[Word, ...]]]]:
    """What the line puts into each descriptor but standard input, wherever in it (`3< f`); a descriptor filled from
    another one holds what cannot be told."""
    out: dict[int, list[tuple[tuple[str, str], tuple[Word, ...]]]] = {}
    for at, number in numbers.items():
        operator, target = tokens[at][1], tokens[at + 1] if at + 1 < len(tokens) else ("break",)
        if operator.startswith("<") and target[0] in ("word", "heredoc") and (read := read_input(operator, target)):
            out.setdefault(number, []).append((UNFILLED if read[0] == "descriptor" else read, ()))
    return out


def _function_named(tokens: list[tuple], at: int) -> str | None:
    """The name of the function whose body opens at the token `at` (`name () {`, `function name {`), or None."""
    before = at - 1
    while before >= 0 and tokens[before][0] == "break":
        before -= 1
    if before >= 2 and tokens[before] == ("control", ")") and tokens[before - 1] == ("control", "("):
        before -= 2
    elif not (before >= 1 and tokens[before - 1] == ("word", "function")):
        return None
    return str(tokens[before][1]) if tokens[before][0] == "word" else None


def fed_groups(tokens: list[tuple], numbered: frozenset[int]) -> tuple[list[FedGroup], list[Body]]:
    """Each group of commands that is fed (by redirections written after it closes, by a pipe into it, or, from an
    `exec` that only redirects to the end of its subshell, by that), and each group that is a function's body."""
    out: list[FedGroup] = []
    bodies: list[Body] = []
    opened: list[tuple[str, int, list]] = []      # (what closes it, where it begins, what a pipe feeds it)
    execs: list[tuple[int, list, int]] = []       # (where it takes hold, what it feeds, how many are open there)
    ended: list[tuple[str, int, list]] = []       # the `{ }` closed, in order: a `}` left over closes the last again
    always: int | None = None                     # where the group begins that an `always` follows
    begins = True
    at = 0
    while at < len(tokens):
        kind = tokens[at][0]
        closes = None
        if kind == "redirect":
            at += 2
            continue
        if kind in ("control", "break"):
            operator = tokens[at][1] if kind == "control" else ""
            if operator == "(":
                opened.append((")", at, _pipe_into(tokens, at)))
            elif operator == ")" and opened and opened[-1][0] == ")":
                closes = opened.pop()
            begins = True
        elif kind == "word":
            word = str(tokens[at][1])
            if begins and word in GROUPS:
                # What follows `{ … } always {` is one with the group before it.
                opened.append((GROUPS[word], at if always is None else always, _pipe_into(tokens, at)))
                always = None
            elif begins and opened and word == opened[-1][0]:
                closes = opened.pop()
                if word == "}":
                    ended.append(closes)
                    if tokens[at + 1:at + 2] == [("word", "always")]:
                        always, closes = closes[1], None
            elif begins and word == "}" and ended:
                # bash takes a `}` that is not at a command's head for a word, where zsh closes the group there: the
                # group may then end at this one, so what feeds it here feeds it too.
                closes = ended.pop()
            elif begins and word == "exec":
                reads, after = _redirected(tokens, at + 1, numbered)
                if reads and (after >= len(tokens) or tokens[after][0] in ("control", "break")):
                    execs.append((after, reads, sum(closer == ")" for closer, _, _ in opened)))
            # `time { … }` and `function f { … }` open their group past a word of their own.
            begins = begins and word in HEADS or word == "always" \
                or tokens[at - 1:at] in ([("word", "function")], [("word", "repeat")])
        if closes:
            closer, first, piped = closes
            reads = piped + _redirected(tokens, at + 1, numbered)[0]
            if reads:
                out.append(FedGroup(first, at, reads))
            if name := _function_named(tokens, first):
                bodies.append(Body(first, at, name))
            if closer == ")":
                depth = sum(each == ")" for each, _, _ in opened)
                out += [FedGroup(start, at, held) for start, held, open_there in execs if open_there > depth]
                execs = [each for each in execs if each[2] <= depth]
        at += 1
    return out + [FedGroup(start, len(tokens), held) for start, held, _ in execs], bodies


def read_input(operator: str, target: tuple) -> tuple[str, str] | None:
    """The standard input a redirection gives its command, or None when it gives none."""
    if operator in ("<<", "<<-"):
        body = target[1][0]
        return ("unknown", "a heredoc") if body is None or body.expands else ("text", str(body))
    word = target[1]
    if operator == "<&":
        if word == "-":
            return ("file", "/dev/null")      # closed: it feeds nothing
        if word == "0":
            return None
        return ("descriptor", str(word)) if word.isdigit() else UNFILLED
    if operator == "<<<":
        return ("unknown", "a here-string the shell fills in") if word.expands else ("text", str(word))
    if operator in ("<", "<>"):
        if word.globs:
            return ("unknown", "a file name the shell expands")
        if word.expands and word.startswith(("<(", ">(")):
            return ("unknown", "what a command of the line prints")
        return ("named", str(word)) if word.expands else ("file", str(word))
    return None
