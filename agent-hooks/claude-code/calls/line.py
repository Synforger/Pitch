"""The command line being judged: what it writes and feeds, which every reading of a file it runs adds.

One call of a hook judges one command line (`judging`, from the hook's main). A command line inside it
(a `bash -c` string, a script it runs) is read beside the same writes: a file the line writes and then
runs is read once as the disk holds it and once with what the line writes there.
"""

from __future__ import annotations

import contextlib
import functools
import os
from collections.abc import Callable, Iterator
from typing import TypeVar

from calls import line_writes
from shell_commands import with_inner_first

#: The text of each shell script and `-c` string a line runs, from a line and the folder it stands in. area-guard.py
#: puts its reading here, since it is the one that follows where a line stands; a hook without it reads none.
scripts_run: Callable[[str, str], tuple[str, ...]] = lambda command, here: ()
Answer = TypeVar("Answer")


class Line:
    """A command line and the folder it stands in; what it writes is read the first time it is asked."""

    def __init__(self, command: str, here: str) -> None:
        self.command = command
        self.here = here
        #: What was asked once while this line is judged (once_for_the_line), by what was asked.
        self.kept: dict[tuple, object] = {}

    @functools.cached_property
    def writes(self) -> line_writes.Writes:
        """What the line writes and feeds, from `here`, with what the shells it starts write; a shell handed
        `<( ... )` as its script is fed what the substitution prints, and a pipe inside a substitution feeds as one
        outside it does."""
        # here, not above: substituted_scripts asks program_runs, which asks this module for the line judged
        from calls import substituted_scripts
        return line_writes.of(substituted_scripts.with_scripts_piped(with_inner_first(self.command)), self.here,
                              shells=line_writes.SHELL_DEPTH)

    @functools.cached_property
    def python_puts(self) -> tuple[tuple, ...]:
        """(the folder it runs in, what it puts into files) of each Python code the line holds that writes one
        (code_writes.python_texts.Puts); a file of code the line runs is not read so, its strings being of all its
        functions, most of which the run never reaches. A file the code reads is what the disk holds there, or, where it holds
        nothing, what the shell of the line writes there."""
        if not self.writes.codes:
            return ()
        from calls import texts
        from code_writes import python_texts    # a line that starts no Python loads none of it

        def held(name: str, here: str) -> str | None:
            if "\0" in name:
                return None
            path = texts.resolved(name, here)
            found = texts.disk_text(path)
            return found if found is not None else "\n".join(self.writes.texts.get(os.path.realpath(path), ())) or None

        found = [(code.here, python_texts.puts(code.text, code.words, functools.partial(held, here=code.here)))
                 for code in self.writes.codes if code.of_the_line and python_texts.may_write(code.text)]
        return tuple((here, puts) for here, puts in found if puts is not None)

    @functools.cached_property
    def scripts(self) -> tuple[str, ...]:
        """The text of each shell script and `-c` string the line runs (scripts_run)."""
        return scripts_run(self.command, self.here)


_judged: Line | None = None


def judging(command: str, here: str) -> None:
    """Judge the command line `command`, which stands in `here`: what it writes and feeds is read with
    the files it runs. One call of a hook judges one command line."""
    global _judged
    _judged = Line(command, here)


@contextlib.contextmanager
def judged_as(command: str, here: str) -> Iterator[None]:
    """Judge `command` for a while, in the place of the line that is being judged: another reading of that line."""
    global _judged
    before = _judged
    _judged = Line(command, here)
    try:
        yield
    finally:
        _judged = before


def once_for_the_line(asked: tuple, ask: Callable[[], Answer]) -> Answer:
    """The answer of `ask`, asked once for `asked` while a command line is judged and every time where none is: for a
    question whose answer may hang on the line judged or on what stands on the disk, which one judgement does not
    change. An answer is never None."""
    if _judged is None:
        return ask()
    found = _judged.kept.get(asked)
    if found is None:
        found = _judged.kept[asked] = ask()
    return found


def current() -> Line | None:
    """The command line being judged, or None when none is."""
    return _judged
