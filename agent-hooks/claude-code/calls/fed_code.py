"""The code a command is handed by what feeds it: on its standard input, or by a substitution that is the whole of
its code word.

The write side (area-guard.py) and the send side (outgoing.py) hold a command line each their own way. Each tells what
feeds a command; which files are then read as its code is answered here, once for both.
"""

from __future__ import annotations

import functools
import itertools
import os
import re
from collections.abc import Iterable, Sequence

import code_options
from calls import line_writes, program_runs
from calls.languages import language_of
from calls.line import Line, current
from path_forms import base_name
from programs import registry
from shell_commands import _tokens, program_of

#: The shells, as an alternation for a pattern: the programs that run a `-c` string as a command line.
SHELLS = "|".join(re.escape(name) for name in sorted(registry.names_with("code", shell_option="-c")))
SHELL = re.compile(SHELLS)

#: The types of the words that hold nothing beside their letters (a Word of shell_commands does).
PLAIN_TYPES = frozenset({str})

#: Programs that write their words to their standard output.
ECHOES = frozenset({"echo", "printf"})

#: A substitution that is the whole of a code word and writes what files hold: `$(cat f)`, `$(< f)`, `` `cat f` ``,
#: `$(cat < f)`, `$(head -20 f)`.
FILES_AS_CODE = re.compile(r"\s*(?:\$\(\s*(?:(?:\S*/)?(?:cat|head|tail)\s(?:\s*<)?|<)|`\s*(?:\S*/)?(?:cat|head|tail)\s(?:\s*<)?)"
                           r"([^()`;&|<>$\n]+)[)`]\s*")

#: One that writes words the line holds: `$(echo '…')`, `$(printf '%s' '…')`.
PRINTED_AS_CODE = re.compile(r"\s*\$\(\s*((?:echo|printf)\s[^`]*)\)\s*")


def takes_code_from_input(words: Sequence[str], substituted: bool) -> bool:
    """Whether a command runs an interpreter that takes its code from standard input, `substituted` where that is a
    `<( … )` whose words stand after the program's options.

    Plain words are read once for the line being judged, which may settle what they name (program_runs.settled)."""
    read = _code_from_input if PLAIN_TYPES.issuperset(map(type, words)) else _code_from_input.__wrapped__
    return read(tuple(words), substituted, current())


@functools.lru_cache(maxsize=None)
def _code_from_input(words: tuple[str, ...], substituted: bool, _judged: Line | None) -> bool:
    """takes_code_from_input of one command."""
    rest = program_of(list(words))[0]
    if not rest or language_of(rest[0]) is None:
        return False
    if substituted:
        rest = [rest[0], *itertools.takewhile(lambda word: word.startswith("-"), rest[1:])]
    found = program_runs.run_of(list(rest), ".", None)
    return found is not None and found[1] == program_runs.STDIN


def parses_only(words: Sequence[str]) -> bool:
    """Whether a shell is told to read its code and run none of it (`bash -n`, `zsh -xn`)."""
    rest = program_of(list(words))[0]
    if not rest or not SHELL.fullmatch(base_name(rest[0])):
        return False
    flags = list(itertools.takewhile(lambda word: word.startswith(("-", "+")), rest[1:]))
    return any(re.fullmatch(r"-[A-Za-z]*n[A-Za-z]*", word) for word in flags) \
        and not any(word.startswith("+") and "n" in word for word in flags)


def fed_files(redirected: Sequence[str], previous: Sequence[str] | None, feeding: Sequence[str] | None,
              line_words: Iterable[str], here: str) -> list[str]:
    """The files a command's standard input comes from, where the line names them: those `<` redirects there
    (`redirected`), or those of a plain `cat` piped into it (`previous`, that command's words). For a command that
    takes its code there (`feeding`, the words of what writes into it; else None), also every file on disk from `here`
    that they name, or that the whole line names (`line_words`) where they use a variable or a substitution."""
    files = [str(name) for name in redirected]
    if not files and previous and base_name(previous[0]) == "cat":
        files = [str(word) for word in previous[1:] if not word.startswith("-")]
    if feeding is None:
        return files
    words = line_words if any("$" in word or "`" in word for word in feeding) else feeding
    named = dict.fromkeys(part for word in words for part in re.split(r"[\s$(){}<>;|&\"'`=]+", word) if part)
    return list(dict.fromkeys([*files, *(name for name in named if os.path.isfile(os.path.join(here, name)))]))


def files_handed(words: Sequence[str], lines: Sequence[str]) -> list[str]:
    """The command lines that run what a substitution hands a shell or an interpreter as its code (`words`, from the
    program on, and `lines`, the command lines handed on to be run): `python3 f` for `python3 -c "$(cat f)"`,
    `bash f` for `eval "$(< f)"`, and for a shell what an echo or a printf prints there."""
    tool = base_name(words[0]) if words else ""
    codes = [(line, "bash") for line in lines]
    if tool == "eval":      # an `eval` of a substitution hands on no line of its own
        codes.append((" ".join(words[1:]), "bash"))
    elif tool and (language := language_of(tool)) is not None and not parses_only(words):
        runner = "bash" if language == "shell" else tool
        codes += [(code, runner) for code in code_options.first_code(tool, list(words[1:]))]
    found: list[str] = []
    for code, runner in codes:
        if files := FILES_AS_CODE.fullmatch(code):
            found += [f"{runner} {name}" for name in files[1].split() if not name.startswith("-")]
        elif runner == "bash" and (printed := PRINTED_AS_CODE.fullmatch(code)):
            found += _printed_by(printed[1])
    return found


def _printed_by(command: str) -> list[str]:
    """What one echo or printf of literal words prints, else nothing."""
    try:
        tokens = _tokens(command)
    except ValueError:
        return []
    if any(token[0] != "word" for token in tokens):
        return []
    words = [token[1] for token in tokens]
    return [str(text) for text in line_writes.printed_by(words[0], words[1:], None, {}) or []]
