"""Which places a Bash command names only to ask where their boundary lies, or who may read it. area-guard.py
(bash_marks) leaves them out of what the command reads: the programs asked open nothing inside such a place.

A line is read so only where nothing else can be in it: every command is such a question, a `cd` or an `echo`,
with no redirect but to /dev/null or another stream, no substitution and no assignment (read_only's reader), and
the program asked is the guard's own as its deployment placed it. A form of a program that opens a file or writes
out what an area keeps (`peers.py --roles`, `corpus-scan.py --status`) is none of the forms below."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    import read_only

PYTHONS = frozenset({"python", "python3"})
#: The interpreter's own options a question may be run with: they bring in no code.
PYTHON_OPTIONS = frozenset({"-I", "-B"})


class Form(NamedTuple):
    """One way of calling a program that only asks: the options it must hold, those it may hold besides, and
    those whose value is the place asked about. Every other value is read as any word of a command is."""

    required: frozenset[str]
    optional: frozenset[str]
    asked: frozenset[str]


def _form(required: str, optional: str = "", asked: str = "") -> Form:
    return Form(*(frozenset(words.split()) for words in (required, optional, asked)))


#: The forms of each program, by its path in the clone.
FORMS = {
    "scanners/corpus/corpus-scan.py": (_form("--where", "--repo --dest --gh-argv --dest-area", "--repo"),),
    "scanners/destinations/send-scan.py": (_form("--where", asked="--where"),),
    "agent-hooks/claude-code/peers.py": (
        _form("--to --covers-place", "--folder", "--covers-place --folder"),
        _form("--to --covers", "--folder", "--folder"),
        _form("--to --text", "--folder", "--folder"),
        _form("--to-place --text", "--typed-in", "--to-place"),
        _form("--place-for", "--typed-in --folder", "--folder"),
    ),
}
#: The options that take no value.
FLAGS = {"scanners/corpus/corpus-scan.py": frozenset({"--where"})}
#: What may stand before the path in the value of an option (`send-scan.py --where file:<path>`).
FILE_HEAD = "file:"


def asked_places(command: str, cwd: str, program: Callable[[str], str | None]) -> set[str]:
    """The paths, as absolute names, that `command` names only as the place a question is about. `program` gives
    the path in the clone of a script the deployment placed, None for any other file. Empty for any line this
    does not follow, so that what it names is read as before."""
    # The reader is the file a guard that cannot judge falls back on: it is loaded here, and where it cannot be,
    # nothing is taken for a question and the guard judges on without it.
    try:
        import read_only

        commands = read_only.simple_commands(command)
    except Exception:  # noqa: BLE001 -- a broken or half written file
        return set()
    if not commands:
        return set()
    moves = any(words[0].text == "cd" for words in commands)
    asked: set[str] = set()
    kept: set[str] = set()      # named by some other part of the line, which reads it as any command does
    for words in commands:
        if not words[0].open and words[0].text in ("cd", "echo"):
            # a `cd` by a relative name is read from a folder not followed here, so what it names cannot be told
            if words[0].text == "cd" and not all(os.path.isabs(os.path.expanduser(word.text)) for word in words[1:]):
                return set()
            kept.update(_absolute(word.text) for word in words[1:])
            continue
        found = _question(words, cwd, moves, program)
        if found is None:
            return set()
        asked.update(found[0])
        kept.update(found[1])
    return asked - kept


def _question(words: list[read_only.Word], cwd: str, moves: bool,
              program: Callable[[str], str | None]) -> tuple[list[str], list[str]] | None:
    """(the places one command asks about, the other values it hands), or None when it is no question. After a
    `cd` the script is named by an absolute path: a relative one is read from a folder not followed here."""
    if any(word.open for word in words):
        return None
    texts = [word.text for word in words]
    if texts[0] in PYTHONS:
        texts = texts[1:]
        while texts and texts[0] in PYTHON_OPTIONS:
            texts = texts[1:]
    if not texts:
        return None
    script = os.path.expanduser(texts[0])
    if moves and not os.path.isabs(script):
        return None
    name = program(os.path.join(cwd, script))
    if name not in FORMS:
        return None
    options = _options(texts[1:], FLAGS.get(name, frozenset()))
    if options is None:
        return None
    given = frozenset(option for option, _ in options)
    form = next((each for each in FORMS[name]
                 if each.required <= given <= each.required | each.optional), None)
    if form is None:
        return None
    asked = [_absolute(value) for option, value in options if value is not None and option in form.asked]
    other = [_absolute(value) for option, value in options if value is not None and option not in form.asked]
    return asked, other


def _options(words: list[str], flags: frozenset[str]) -> list[tuple[str, str | None]] | None:
    """Each option with its value, written `--name value` or `--name=value`; None where a word is neither an
    option in full nor the value of one."""
    found: list[tuple[str, str | None]] = []
    at = 0
    while at < len(words):
        option, equals, value = words[at].partition("=")
        if not option.startswith("--"):
            return None
        at += 1
        if option in flags:
            if equals:
                return None
            found.append((option, None))
        elif equals:
            found.append((option, value))
        elif at < len(words):
            found.append((option, words[at]))
            at += 1
        else:
            return None
    return found


def _absolute(value: str) -> str:
    """A value as an absolute path, resolved; a relative one stays as written, and so matches no place named."""
    path = os.path.expanduser(value.removeprefix(FILE_HEAD))
    return str(Path(path).resolve()) if os.path.isabs(path) else value
