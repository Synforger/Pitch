"""The variables by which the client's `tabs` knows which tab calls it, and what of a command moves one, for the entry
guard (`area-guard.py`, tab_refusal). A `tabs` run under another tab's id acts as that tab, with what the operator
said to it.

A variable is moved where it is given another value than the one this tab has (one the line does not spell is
another), or is taken away. A value or an `env` ahead of a program moves it for that program alone; an assignment, a
declaring builtin or a builtin that writes a name moves it for the commands after.

Judgement of the words of a command against the guard's own environment: it reads no file and asks no one.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable

#: The tab's own id, its parent's, and whether it is a child tab.
NAMES = ("PWA_SID", "PWA_PARENT_SID", "AGENT_CHILD")
_NAME = "|".join(NAMES)
#: A text that may move one: it spells a name, or has `env` drop the whole environment.
MENTIONED = re.compile(rf"(?<!\w)(?:{_NAME})(?!\w)"
                       r"|(?<![\w.-])env(?:[ \t]+[^\s;&|()]+)*?[ \t]+(?:-i|-|--ignore-environment)(?![\w-])")
#: A word that assigns one of them.
ASSIGNED = re.compile(rf"({_NAME})(\+?)=(.*)", re.S)
#: The builtins whose operands are assignments, and those that write the names their operands are.
DECLARING = frozenset({"declare", "export", "local", "readonly", "typeset"})
WRITING = frozenset({"getopts", "mapfile", "read", "readarray", "unset"})
#: A name as code reaches it in an environment (`os.environ["X"]`, `env={"X": …}`, `process.env.X`), or hands it to
#: a call that sets or takes one (`os.putenv("X", …)`, `os.environ.pop("X")`).
IN_CODE = re.compile(
    r"""(?:(?:environ|\benv|\bENV)\s*\[\s*['"]|process\.env\.|\$ENV\{"""
    r"""|\benv\s*[:=]\s*(?:dict\(|\{[^}]*?['"]?)"""
    rf"""|(?P<call>\b(?:putenv|unsetenv|setdefault|environ\.pop|env\.pop)\s*\(\s*['"]))(?P<name>{_NAME})(?!\w)""")
#: What follows a name that is given a value there, and not one that is only read.
WRITTEN_IN_CODE = re.compile(r"""['"]?[\]}]?\s*=(?!=)|['"]?\s*[:,]""")
#: The value that gives a name what it has: the same name read back.
READ_BACK = r"""\s*(?:os\.environ(?:\.get\(|\[)|process\.env\.)\s*['"]?{name}(?!\w)"""
#: What stands ahead of a name code takes away with `del`.
DELETING = re.compile(r"\bdel\s+[\w.]*\Z")

REFUSAL = ("area-guard: this command runs `tabs` with {name} changed from what this tab has, so it would act as "
           "another tab: run `tabs` without setting or removing {name}")


def _same(name: str, value: str) -> bool:
    for each in NAMES:
        value = re.sub(rf"\$\{{{each}\}}|\${each}(?!\w)", lambda _: os.environ.get(each, ""), value)
    return value == os.environ.get(name, "")


def _assigned(word: str, fill: Callable[[str], str]) -> str | None:
    """The name `word` moves as an assignment, or None."""
    found = ASSIGNED.fullmatch(word)
    if not found:
        return None
    name, appended, value = found.groups()
    if appended:
        return name if value else None
    return None if _same(name, value) or _same(name, fill(value)) else name


def _removed(name: str) -> str | None:
    """`name` where taking it away changes what this tab has."""
    return name if name in NAMES and os.environ.get(name) else None


def _env_removes(leading: list[str]) -> str | None:
    """The name an `env` among the words ahead of a program takes away."""
    if "env" not in map(os.path.basename, leading):
        return None
    words = iter(leading[next(at for at, word in enumerate(leading) if os.path.basename(word) == "env") + 1:])
    for word in words:
        if word in ("-", "-i", "--ignore-environment"):
            return next(filter(_removed, NAMES), None)
        if word in ("-u", "--unset"):
            name = next(words, "")
        elif word.startswith("--unset="):
            name = word.partition("=")[2]
        elif word.startswith("-u"):
            name = word[2:]
        else:
            continue
        if _removed(name):
            return name
    return None


def moved(words: list[str], program: list[str], fill: Callable[[str], str]) -> tuple[str | None, str | None]:
    """(the name one simple command moves for the program it runs, the name it moves for the commands after), each
    None where it moves none. `program` is the words from its program on, `fill` a word with the values the line
    spells put in."""
    leading = words[:len(words) - len(program)]
    ahead = next((name for name in (_assigned(word, fill) for word in leading) if name), None)
    looped = next((name for head, name in zip(words, words[1:]) if head in ("for", "select") and name in NAMES), None)
    if not program:
        return None, looped or ahead
    ahead = ahead or _env_removes(leading)
    tool = os.path.basename(program[0])
    after = looped
    if tool in DECLARING:
        after = next((name for name in (_assigned(word, fill) for word in program[1:]) if name), after)
        if tool == "export" and "-n" in program:
            after = next(filter(_removed, program[1:]), after)
    elif tool == "unset":
        after = next(filter(_removed, program[1:]), after)
    elif tool in WRITING:
        after = next((word for word in program[1:] if word in NAMES), after)
    elif tool == "printf" and "-v" in program[1:]:
        named = program[program.index("-v") + 1:][:1]
        after = named[0] if named and named[0] in NAMES else after
    return ahead, after


def moved_in_code(code: str) -> str | None:
    """The name `code` gives another value or takes away in the environment it hands on, or None."""
    for found in IN_CODE.finditer(code):
        name = found["name"]
        if found["call"] or DELETING.search(code, max(0, found.start() - 40), found.start()):
            return name
        written = WRITTEN_IN_CODE.match(code, found.end())
        if written and not re.match(READ_BACK.format(name=name), code[written.end():]):
            return name
    return None
