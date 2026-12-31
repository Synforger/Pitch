"""Where each command of a shell text stands in it as written: its words, the names it assigns, and whether it
is sure to run in this shell. Asked by script_roots.py, which gives a name a root or follows a `cd` only where
this shows it sure. The reader that steps through a line (calls.shell_assignments) writes loops and functions
out instead, so it does not say this. Nothing here runs or judges anything."""

from __future__ import annotations

import functools
import re
from typing import NamedTuple

from calls.shell_assignments import DECLARING
from shell_commands import ASSIGNMENT, _tokens

#: The words that open a compound, those that close one, and those that stand before a command.
OPENERS = frozenset({"case", "for", "if", "select", "until", "while", "{"})
CLOSERS = frozenset({"done", "esac", "fi", "}"})
PREFIXES = frozenset({"!", "do", "elif", "else", "then", "time"})
#: The compounds whose commands wait on how another command came out.
WAITING = frozenset({"case", "if", "select", "until", "while"})
#: The operators that put a command in a pipe or behind, and those of a list that goes on to the next line.
APART = frozenset({"|", "|&", "&"})
GOES_TO_NEXT = frozenset({"&&", "||", "|", "|&"})
#: The redirections that write a file.
WRITING = frozenset({">", ">>", ">|", "&>", "&>>", ">&"})


class Command(NamedTuple):
    """One command of a shell text, and where it stands in it."""

    words: tuple[str, ...]      # from its program on; none for assignments alone
    assigned: tuple[str, ...]   # the names it assigns in this shell
    writes: bool                # a redirection of it writes a file
    redirected: bool            # a redirection of it may fail, and then it does not run
    grouped: bool               # inside a compound other than `( )`, or a function
    follows: bool               # runs without waiting on how another came out, and not in a pipe or behind
    sure: bool                  # `follows`, and outside every compound and function, with no `!` or `time`
    level: int                  # the `( )` open around it
    substituted: bool           # inside a `$( )` or `<( )`
    ended: str                  # the operator after it, "" for the last
    defines: bool = False       # `words` names a function the text defines
    prefixed: tuple[str, ...] = ()      # the names it assigns for itself alone (`IFS=/ . f`)


def _names(words: list[str]) -> tuple[str, ...]:
    """The names the assignments among `words` give a value."""
    return tuple(word.partition("=")[0].rstrip("+") for word in words if ASSIGNMENT.fullmatch(word))


@functools.lru_cache(maxsize=None)
def commands_of(text: str) -> tuple[Command, ...]:
    """The commands of a shell text in the order they are written, those of a function's body where it is defined
    and those of a substitution ahead of the command that holds it. None for a text that cannot be cut."""
    try:
        tokens = _tokens(text)
    except ValueError:
        return ()
    found: list[Command] = []
    compounds: list[tuple[str, bool, int]] = []     # (the opener, whether it waits on another, where it starts)
    words: list[str] = []
    writes = redirected = waits = piped = negated = header = pattern = body_next = False
    start = 0           # the first command of the list being read
    last = ""           # the last operator, "" once a word follows it
    at = 0

    def close(ended: str) -> None:
        nonlocal words, writes, redirected, negated, header
        if words or writes or redirected:
            program = 0
            while program < len(words) and ASSIGNMENT.fullmatch(words[program]):
                program += 1
            run = words[program:]
            given = words if not run else run[1:] if run[0] in DECLARING else []
            assigned = _names(given)
            prefixed = _names(words[:program]) if run and run[0] not in DECLARING else ()
            waiting = any(kind in WAITING or held for kind, held, _ in compounds)
            follows = not (waits or piped or waiting or ended in APART)
            grouped = any(kind != "(" for kind, _, _ in compounds)
            level = sum(kind == "(" for kind, _, _ in compounds)
            found.append(Command(tuple(run), assigned, writes, redirected, grouped, follows,
                                 follows and not negated and not grouped, level, False, ended, prefixed=prefixed))
        words, writes, redirected, negated, header = [], False, False, False, False

    def behind(first: int) -> None:
        """What was read since `first` runs in a pipe or behind."""
        found[first:] = [command._replace(follows=False, sure=False) for command in found[first:]]

    while at < len(tokens):
        kind = tokens[at][0]
        value = str(tokens[at][1]) if len(tokens[at]) > 1 else ""
        after = tokens[at + 1] if at + 1 < len(tokens) else ("",)
        at += 1
        if kind == "word":
            last = ""
            if pattern:
                if value == "esac" and compounds:
                    pattern = False
                    compounds.pop()
            elif header:
                if value == "in" and compounds and compounds[-1][0] == "case":
                    header, pattern = False, True
            elif not words and value in OPENERS:
                compounds.append(("function" if body_next else value, waits or piped, len(found)))
                header = value in ("case", "for", "select")
                waits = piped = body_next = False
            elif not words and value in CLOSERS:
                if compounds:
                    compounds.pop()
            elif not words and value in PREFIXES:
                negated = negated or value in ("!", "time")
            elif not words and value == "[[":
                while at < len(tokens) and tokens[at][:2] != ("word", "]]"):
                    at += 1
                at += 1
                words = ["[["]
            elif value.endswith("=") and after[:2] == ("control", "("):
                words.append(value)     # an array: its elements are no command
                while at < len(tokens) and tokens[at][:2] != ("control", ")"):
                    at += 1
                at += 1
            else:
                words.append(value)
        elif kind == "redirect":
            if after[0] in ("word", "heredoc"):
                at += 1
                if after[0] != "word" or not re.fullmatch(r"\d+|-|/dev/null", str(after[1])):
                    redirected = True
                    writes = writes or after[0] == "word" and value in WRITING
        elif kind == "inner":
            found.extend(command._replace(follows=False, sure=False, substituted=True)
                         for command in commands_of(value))
        elif kind in ("break", "control"):
            operator = ";" if kind == "break" else value
            if kind == "break" and last in GOES_TO_NEXT:
                continue
            if pattern:
                pattern = operator != ")"
                continue
            if operator == "(" and after[:2] == ("control", ")") and len(words) == 1:
                found.append(Command((words[0],), (), False, False, False, False, False, 0, False, "", defines=True))
                words, body_next = [], True
                at += 1
                continue
            if operator == "(":
                close("")
                compounds.append(("function" if body_next else "(", waits or piped, len(found)))
                waits = piped = body_next = False
                start = len(found)
            elif operator == ")":
                close("")
                if compounds:
                    _, _, first = compounds.pop()
                    if len(after) > 1 and str(after[1]) in APART:
                        behind(first)
            else:
                close(operator)
                if operator == "&":
                    behind(start)
                if operator in ("&&", "||"):
                    waits, piped = True, False
                elif operator in ("|", "|&"):
                    piped = True
                else:
                    waits = piped = False
                    start = len(found)
                    pattern = operator.startswith(";;") and bool(compounds) and compounds[-1][0] == "case"
            last = operator
    close("")
    return tuple(found)
