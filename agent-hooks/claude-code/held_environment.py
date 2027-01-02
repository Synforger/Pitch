"""A path a command line spells with a variable of the environment, written out before the path is put together.

A write to `"$OUT/x"` is a write to where `$OUT` leads. A relative name is joined to the folder the command stands in,
so a name written out only after that was read below the folder, and the write outside it went unseen. area-guard.py
writes the names out here first, for what a line writes, removes and moves to.

A value is written out only where the line leaves the name alone (a value the line sets wins, and one it may set
without spelling it is not known) and the value reads as a path: a variable may hold a key, and what is written out
here is named in a refusal.

Judgement of a word and of the text it stands in: it reads the environment, no file.
"""

from __future__ import annotations

import functools
import os
import re
from collections.abc import Sequence

from calls import shell_assignments
from later import later_pattern

#: A variable read: `${NAME:-x}`, `${NAME-x}`, `${NAME}`, `$NAME`. A default may hold no `$`, so a nested one
#: (`${A:-${B:-x}}`) is read from the inside out. Not `${NAME:+x}`, `${NAME#x}` and the like.
READ = re.compile(r"\$\{([A-Za-z_]\w*)(?:(:?-)([^}$`]*))?\}|\$([A-Za-z_]\w*)")
NESTED_DEFAULTS = 3
#: What stands among the options of `env` before the one looked for: another option, with the word it takes, or an
#: assignment.
_ENV_BEFORE = r"""(?<![\w-])env(?:\s+(?:-[CSP]\s+[^\s;|&]+|-[0v]+|--(?!ignore-environment|unset)[\w=/.-]+""" \
              r"""|[A-Za-z_]\w*=(?:"[^"]*"|'[^']*'|[^\s;|&])*))*\s+"""
#: What runs a program with no environment: `env -i` however its letters are bundled, `env -`, `exec -c`, and an option
#: of `env` the line does not spell.
NO_ENVIRONMENT = later_pattern(_ENV_BEFORE + r"""(?:-(?:[0v]*i[0iv]*|--?ignore-environment)|-(?=\s|$)|"?\$)"""
                            r"|(?<![\w-])exec\s+(?:-l\s+|-a\s+\S+\s+)*-l*c[al]*(?![\w-])"
                            # any `-i` after `env` on its command, that of the program it runs too
                            r"|\benv\b[^;|&\n]*\s(?:-i|--ignore-environment|-)(?=\s)")
#: A name `env` takes out of the environment (`-u X`, `-uX`, `--unset=X`); group 1: the name as written.
UNSET_BY_ENV = later_pattern(_ENV_BEFORE + r"""(?:-[0iv]*u\s*|--unset(?:=|\s+))(["']?[^\s;|&"']+)""")
#: A line continued in the next, and quotes around an option: the shell reads neither.
CONTINUED = re.compile(r"\\\n")
QUOTED_OPTION = re.compile(r"""(["'])(-[^"'\s]*)\1""")
#: `export` and its kin handed a word the line does not spell (`export $(cat f)`): it may set any name.
SETS_UNSPELLED = re.compile(r"(?<![\w.-])(?:export|declare|typeset|local|readonly)(?![\w-])[^;&|\n]*?\s[\"']?(?:\$[({A-Za-z_]|`)")
#: The variables that name a file a shell runs before its own code, which may set any name.
STARTUP = frozenset({"BASH_ENV", "ENV", "ZDOTDIR"})
#: The names whose value here is not the one the line's shell reads: the shell sets them as it runs, and HOME and
#: TMPDIR have readings of their own (spell_home, only_reads_tmpdir). AGENT_PLATFORM_ROOT too (ENVIRONMENT_NAMES).
NOT_OURS = frozenset({"PWD", "OLDPWD", "HOME", "TMPDIR", "AGENT_PLATFORM_ROOT", "BASHPID", "BASH_SOURCE", "EPOCHSECONDS",
                      "EUID", "HOSTNAME", "LINENO", "PPID", "RANDOM", "SECONDS", "UID", "SHLVL", "REPLY", "IFS", "_"})
#: A value that can stand as a part of a path, beside a `/`.
PATH_PART = re.compile(r"(?:[\w.@+-]+/)*[\w.@+-]+/?")
LONGEST_PATH, LONGEST_PART = 4096, 255


def _as_read(text: str) -> str:
    return QUOTED_OPTION.sub(r"\2", CONTINUED.sub("", text))


def cleared(text: str) -> bool:
    """Whether the text runs a program with no environment (NO_ENVIRONMENT)."""
    return NO_ENVIRONMENT.search(_as_read(text)) is not None


@functools.lru_cache(maxsize=None)
def _set_in(text: str) -> frozenset[str] | None:
    """The names a text of shell code sets or takes away, or None where it may be any."""
    if cleared(text) or SETS_UNSPELLED.search(text):
        return None
    names = {found.group(1).strip("\"'") for found in UNSET_BY_ENV.finditer(_as_read(text))}
    if any("$" in name or "`" in name for name in names):
        return None
    for step in shell_assignments.steps(text):
        if step.kind == "opaque":
            return None
        if step.kind == "set":
            names.add(step.word.partition("=")[0].rstrip("+"))
    return None if names & STARTUP else frozenset(names)


def left_alone(name: str, texts: Sequence[str]) -> bool:
    """Whether none of the texts, the command line and what it is read from, may set `name`."""
    if name in NOT_OURS:
        return False
    return all((names := _set_in(text)) is not None and name not in names for text in texts)


def path_value(name: str, before: str, after: str, texts: Sequence[str]) -> str | None:
    """The value of the environment's `name` where it may be written out: a whole path, or a part of one where the
    word holds a `/` beside it (`before` and `after` are what stands on each side in the word)."""
    value = os.environ.get(name)
    if not value or len(value) > LONGEST_PATH or "\n" in value or not left_alone(name, texts):
        return None
    if value.startswith("/"):
        return value
    beside = before.endswith("/") or after.startswith("/")
    return value if beside and len(value) <= LONGEST_PART and PATH_PART.fullmatch(value) else None


def settled(word: str, values: dict[str, str], unsure: set[str]) -> str:
    """`word` with each default of a name the line is sure of answered: the name's value, or the word spelled."""
    def one(found: re.Match) -> str:
        name, operator, given = found.groups()
        if name not in values or name in unsure:
            return found.group(0)
        stands = bool(values[name]) or not operator.startswith(":")
        if operator.endswith("+"):
            return given if stands else ""
        return values[name] if stands else given

    if "${" not in word:
        return word
    return shell_assignments.SPELLED_DEFAULT.sub(one, word)


def spelled_defaults(word: str) -> list[str]:
    """`word` as the defaults it spells would make it, where that reads otherwise: each taken, and once more with
    the word of each `+` left out."""
    if "${" not in word:
        return []
    found: list[str] = []
    for left_out in (False, True):
        read = word
        for _ in range(NESTED_DEFAULTS):        # a nested one is read from the inside out
            read = shell_assignments.SPELLED_DEFAULT.sub(
                lambda m: "" if left_out and m.group(2).endswith("+") else m.group(3), read)
        if read != word and read not in found:
            found.append(read)
    return found


def written_out(word: str, texts: Sequence[str]) -> str:
    """`word` with each variable of the environment it reads written out as its path (path_value), and the default of
    one the environment does not hold. Every other variable stays as written."""
    def one(found: re.Match) -> str:
        name = found.group(1) or found.group(4)
        operator, default = found.group(2), found.group(3)
        value = os.environ.get(name)
        if value is None or (not value and operator == ":-"):
            return default if operator is not None and left_alone(name, texts) else found.group(0)
        return path_value(name, found.string[:found.start()], found.string[found.end():], texts) or found.group(0)

    for _ in range(NESTED_DEFAULTS):
        if (read := READ.sub(one, word)) == word:
            break
        word = read
    return word
