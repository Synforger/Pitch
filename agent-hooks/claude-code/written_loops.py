"""A command line with each `for` loop over words written out put as its body once a word, for reading what the
line sends (outgoing.sends): `for f in a.cpp b.cpp; do ssh h "cat > $f" < $f; done` names its two files.

A loop is opened only where every round can be told from the words of the line. Its list is plain words (no
variable, pattern, quote or substitution), MOST_WORDS of them at most; the body uses the name only as `$name` or
`${name}`, holds no heredoc, and runs nothing that may set the name or leave a round (UNTOLD). The loop stands by
itself: inside no group, fed by no pipe or file, since what is fed to a loop is read by the commands in it. The name
is used nowhere else, as it keeps its last value after the loop. Any other loop leaves the line as it was typed. The
name is written out within single quotes too, where the shell leaves it: what is sent then reads with the word.

opened_loops.py opens loops for area-guard.py's walk reading, and stays apart: it works on steps already cut and
opens a loop wherever it stands, where this gives back a line of text and leaves the loops a send may read wrong.
"""

from __future__ import annotations

import os
import re
from typing import NamedTuple

from shell_commands import PIPES, _tokens
from later import later_pattern

MOST_WORDS = 16
MOST_CHARACTERS = 200_000
PLAIN_LIST = re.compile(r"[\w./+@%:,~-]+(?:[ \t]+[\w./+@%:,~-]+)*")
#: The same with settings among the words (`a.b=c`), for a reading that only adds a refusal.
SETTING_LIST = re.compile(r"[\w./+@%:,~=-]+(?:[ \t]+[\w./+@%:,~=-]+)*")
OPENS_LOOP = frozenset({"for", "while", "until", "select"})
#: What opens and closes a group whose commands share what the group is fed.
OPENS_GROUP = OPENS_LOOP | {"if", "case", "{"}
CLOSES_GROUP = frozenset({"done", "fi", "esac", "}"})
#: The words a command may follow within its own step.
LEADS = frozenset({"do", "then", "else", "elif", "!", "{", "if", "while", "until", "time"})
#: Names the shell itself reads: a loop that sets one changes what the commands in it are.
READ_BY_SHELL = later_pattern(r"PATH|IFS|CDPATH|HOME|ENV|BASH\w*|ZDOTDIR|FPATH|path|fpath|cdpath|LD_\w+|DYLD_\w+|GIT_\w+")
#: What may set a name without writing it, change what a loop is fed, or leave a round early.
UNTOLD = later_pattern(r"(?<![\w./$-])(?:eval|source|exec|break|continue|return|exit|function|trap|alias)(?![\w./=-])"
                    r"|(?:^|[;&|\s])\.\s|\w\s*\(\s*\)")


class _Loop(NamedTuple):
    start: int          # where `for` is written in the line
    end: int            # where the line goes on after `done`
    name: str
    values: list[str]
    body: str


def opened(line: str, *, every: bool = False) -> str:
    """The line with its loops opened, or as it was typed when one that would be cannot be told.

    With `every`, for a judgement that only adds a refusal to what the line as typed gets: each word of a loop is
    shown in the body once, whatever may leave a round or set the name elsewhere, a word may be a setting
    (`core.x=y`) and one beside the home folder is written out, as the shell does to the list."""
    if "for" not in line or not every and UNTOLD.search(line):
        return line
    names, text = set(), line
    try:
        while loop := _first(text, SETTING_LIST if every else PLAIN_LIST):
            names.add(loop.name)
            values = [os.path.expanduser(value) for value in loop.values] if every else loop.values
            rounds = [opened(_filled(loop.body, loop.name, value), every=every) for value in values]
            text = text[:loop.start] + "{\n" + "\n".join(rounds) + "\n}" + text[loop.end:]
            if len(text) > MOST_CHARACTERS:
                return line
    except ValueError:
        return line
    return line if not every and any(_uses(name).search(text) for name in names) else text


def _first(line: str, listed: re.Pattern[str]) -> _Loop | None:
    """The first loop of the line that can be opened."""
    places: list[tuple[int, int]] = []
    tokens = _tokens(line, places=places)
    depth = 0
    for at, word in _heads(tokens, places, line):
        if word == "for" and depth == 0 and (loop := _loop_at(line, tokens, places, at, listed)):
            return loop
        if word in ("(", *OPENS_GROUP):
            depth += 1
        elif word in (")", *CLOSES_GROUP):
            depth -= 1
    return None


def _heads(tokens: list[tuple], places: list[tuple[int, int]], line: str):
    """(index, word) of each word a command begins with, those a keyword stands before too, and of each parenthesis."""
    begins = True
    for at, token in enumerate(tokens):
        written = line[slice(*places[at])]
        if token[0] == "word" and begins:
            yield at, written
            begins = written in LEADS
        elif token[0] in ("control", "break"):
            if written in ("(", ")"):
                yield at, written
            begins = True


def _loop_at(line: str, tokens: list[tuple], places: list[tuple[int, int]], at: int,
             plain: re.Pattern[str]) -> _Loop | None:
    """The loop whose `for` is the token `at`, when it can be opened."""
    head = [line[slice(*place)] for place in places[at:at + 3]]
    if len(head) < 3 or head[2] != "in" or not re.fullmatch(r"[A-Za-z_]\w*", head[1]) or READ_BY_SHELL.fullmatch(head[1]):
        return None
    before = next((token for token in reversed(tokens[:at]) if token[0] != "break"), ("break",))
    if at and tokens[at - 1][0] == "word" or before[0] == "control" and before[1] in PIPES:
        return None
    listed = at + 3
    while listed < len(tokens) and tokens[listed][0] == "word":
        listed += 1
    opens = listed
    while opens < len(tokens) and (tokens[opens][0] == "break" or tokens[opens][:2] == ("control", ";")):
        opens += 1
    if listed == at + 3 or opens in (listed, len(tokens)) or line[slice(*places[opens])] != "do":
        return None
    values = line[places[at + 3][0]:places[listed - 1][1]]
    closes = _done(tokens, places, line, at)
    if closes is None or not plain.fullmatch(values) or len(values.split()) > MOST_WORDS:
        return None
    after = tokens[closes + 1] if closes + 1 < len(tokens) else ("break",)
    if after[0] not in ("control", "break") or after[0] == "control" and after[1] in PIPES | {"&"}:
        return None
    body = line[places[opens][1]:places[closes][0]]
    within = tokens[opens + 1:closes]
    if any(token[0] == "heredoc" for token in within) or not _told(body, within, head[1]):
        return None
    return _Loop(places[at][0], places[closes][1], head[1], values.split(), body)


def _done(tokens: list[tuple], places: list[tuple[int, int]], line: str, start: int) -> int | None:
    """The token that closes the loop opened at `start`."""
    depth = 0
    for at, word in _heads(tokens, places, line):
        if at < start:
            continue
        depth += (word in OPENS_LOOP) - (word == "done")
        if depth == 0:
            return at
    return None


def _told(body: str, tokens: list[tuple], name: str) -> bool:
    """Whether the body uses the name only as `$name` or `${name}`."""
    bare = re.compile(rf"(?:\+\+|--)?{name}(?:\+\+|--)?|-v{name}")
    given = re.compile(rf"{name}(?:\[[^\]]*\])?\+?=")
    if any(token[0] == "word" and (bare.fullmatch(token[1]) or given.match(token[1])) for token in tokens):
        return False
    rest = _written(name).sub("", body)
    return not re.search(rf"(?<![\w$.-]){name}(?:\[[^\]]*\])?\+?=|\$\{{[^}}]*\b{name}\b|\(\([^)]*\b{name}\b", rest)


def _written(name: str) -> re.Pattern[str]:
    return re.compile(rf"\${name}(?!\w)|\$\{{{name}\}}")


def _uses(name: str) -> re.Pattern[str]:
    """What reads or sets the name in a line."""
    return re.compile(rf"\$\{{?[#!]?{name}(?!\w)|(?<![\w$.-]){name}(?:\[[^\]]*\])?\+?=|\bfor\s+{name}\b|\bread\b[^\n;|&]*\b{name}\b")


def _filled(body: str, name: str, value: str) -> str:
    return _written(name).sub(lambda _: value, body)
