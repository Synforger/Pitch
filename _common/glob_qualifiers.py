"""The code zsh runs out of the qualifiers at the end of a glob (`*(e:'cmd':)`), for the reader of shell_commands
(_split), which holds it as a command line inside a word, as it holds a `$( )`.

zsh runs the string of the qualifiers `e`, `oe` and `Oe` for every file the glob matches (man zshexpn, Glob
Qualifiers). It takes the quotes out first and looks for the delimiters in what is left, so `e':cmd:'` runs too. The
qualifier `+name` runs a function by its name: its body is read where the line defines it.

Judgement of a text: it reads no file and asks no one.
"""

from __future__ import annotations

import re

#: The delimiters that close with another character than the one that opens; any other closes with itself.
PAIRS = {"[": "]", "{": "}", "<": ">"}
#: The qualifiers whose string is code, and those whose string is data and is passed over.
CODE = "e"
DATA_STRING = frozenset("fugP")
#: What `f`, `u` and `g` may be followed by in place of a delimited string: a mode or a number.
NUMBER_STARTS = frozenset("0123456789=+-?")
#: The letters of a unit behind `L`, which are no qualifiers of their own (`Lg`, `LP`).
SIZE_UNITS = frozenset("kKmMpPgGtT")
#: The end of a range of numbers in a pattern (`f<1-9>`), which a `(` may be glued to.
NUMBER_RANGE = re.compile(r"<\d*-\d*>\Z")
#: A flag of extended globbing behind `(#` (`(#q.)`, `(#i)`).
FLAG = re.compile(r"#[qilIbBmMasecuU]")
#: What a `(` is not glued to where it opens qualifiers: a blank or an operator, which open a subshell, and `$` and `=`,
#: which open a substitution or the list of an array.
NOT_GLUED = frozenset(" \t\r\n;&|(<>$=")


def may_open(line: str, at: int) -> bool:
    """Whether the `(` at `at` is glued to a pattern before it, as the one that opens a glob's qualifiers is."""
    if at == 0:
        return False
    return line[at - 1] not in NOT_GLUED or bool(NUMBER_RANGE.search(line, max(0, at - 24), at))


def opens_flags(line: str, at: int) -> bool:
    """Whether the `#` at `at` opens the flags of extended globbing, and so no comment."""
    return at > 0 and line[at - 1] == "(" and may_open(line, at - 1) and bool(FLAG.match(line, at))


def codes(group: str) -> list[str]:
    """The command lines zsh runs out of `group`, what stands between the parentheses with its quotes taken out."""
    found: list[str] = []
    at = 2 if group.startswith("#q") else 0
    while at < len(group):
        char = group[at]
        at += 1
        if char == ":":
            break       # what follows are modifiers (`:e` is the extension)
        if char == CODE or (char in DATA_STRING and group[at:at + 1] not in NUMBER_STARTS):
            closed = group.find(PAIRS.get(group[at:at + 1], group[at:at + 1]), at + 1) if at < len(group) else -1
            if closed < 0:
                continue
            if char == CODE:
                found.append(group[at + 1:closed])
            at = closed + 1
        elif char == "[":
            closed = group.find("]", at)
            at = at if closed < 0 else closed + 1
        elif char == "L":
            at += group[at:at + 1] in SIZE_UNITS and at < len(group)
    return found
