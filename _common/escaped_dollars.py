"""A `$` or a backtick behind a backslash in a word of a shell line. Inside double quotes bash takes the backslash out
before a shell the line starts reads the word; shlex leaves it, and the value then filled in behind it reads as a path
that is nowhere (a backslash ahead of an absolute path). A call in which one text holds such a word, and names
something that takes code, is judged once more with the backslashes out (area-guard.py): every splitter reads its line
through as_split, which also stands ahead of writing `$HOME` out (spell_home). The first judgement reads as ever, so
the second only adds refusals. A file a call imports may not be split again, its readings being kept (text_reads), so
the strings it holds are looked at instead, each by itself (imported)."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from later import later_pattern

#: Set in the process of the second judgement.
AGAIN = "AREA_GUARD_ESCAPED_OUT"
#: The backslashes ahead of a `$` or a backtick, one for each shell the word is still to pass.
ESCAPED = re.compile(r"\\+(?=[$`])")
#: A word that names what takes a line of code.
TAKES_CODE = later_pattern(
    r"(?<![\w.-])(?:bash|sh|zsh|dash|ksh|eval|source|trap|su|ssh|env|watch|script|parallel|xargs|tmux|screen)"
    r"(?![\w.-])|(?:^|[;&|({\n])[ \t]*\.[ \t]")
#: One that a shell expands once the backslash is out: a backtick, or a `$` that something can follow. A `$` that
#: ends a word, as a pattern's end does (`\)\$"`, `\\$/`), expands nothing whatever shell reads it.
EXPANDS = re.compile(r"""\\+(?=`|\$(?!$|[\s)/|;&.,:^+=%\]}<>~]|["'](?:$|[\s;&|)<>])))""")

_asked = False


def judging() -> None:
    """Forget what the texts of an earlier call held."""
    global _asked
    _asked = False


def as_split(line: str) -> str:
    """The line a splitter is to split: as it is; in the second judgement, with the backslashes out. A script or a
    command line handed here whole is one text, so a value set on one line and handed to a shell on another counts."""
    global _asked
    if os.environ.get(AGAIN):
        return ESCAPED.sub("", line)
    _asked = _asked or _holds_both(line)
    return line


def imported(text: str, strings: Callable[[], Iterable[str]]) -> None:
    """Note a file a call imports where one of its `strings` holds both: a string that hands a shell a word with a
    backslash names what takes it. A docstring, a comment or two strings apart hand none, and a second judgement
    for them only costs the call its time again. `strings` is asked only where the whole `text` holds both."""
    global _asked
    _asked = _asked or (_holds_both(text) and any(map(_holds_both, strings())))


def _holds_both(text: str) -> bool:
    return EXPANDS.search(text) is not None and TAKES_CODE.search(text) is not None


def found() -> bool:
    """Whether a text read for this call asks for the second judgement."""
    return _asked
