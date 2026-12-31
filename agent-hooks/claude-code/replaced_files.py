"""The files a command line puts under another name before a send may read that name (`cp key a.cpp; ssh h < a.cpp`),
and whether what a file holds by then can be told at all.

A send's files are read from the disk as the hook finds it, which is before the line runs. `reading` says which line
is judged, and `with_sources` adds to the files a send reads those the line puts in their place. `unplaced`,
`made_unknown` and `fed_unknown` say where the disk and the line together still do not tell what is sent or run
(outgoing.py).
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import os
from collections.abc import Iterable, Iterator
from pathlib import Path

import gated_words
import path_checks
from calls import line_writes
from path_forms import holds
from programs import registry
from shell_commands import _tokens

#: Why what a send reads is not known.
REPLACED = "a file the command line replaces with one that cannot be read"
#: Words of a line that may run a command again, so that what is written after it comes before it too.
REPEATS = frozenset({"for", "while", "until", "select"})
#: Whether the line that is read is one of a script that lay on the disk before the call.
_stored: contextvars.ContextVar[bool] = contextvars.ContextVar("replaced_stored", default=False)
_lines: contextvars.ContextVar[tuple[tuple[str, str], ...]] = contextvars.ContextVar("replaced_lines", default=())


@contextlib.contextmanager
def reading(command: str, folders: Iterable[str]) -> Iterator[None]:
    """Judge the sends of `command`, which stands in `folders`, and of the lines inside it."""
    token = _lines.set((*_lines.get(), *((command, here) for here in folders)))
    try:
        yield
    finally:
        _lines.reset(token)


@contextlib.contextmanager
def script(files: Iterable[Path]) -> Iterator[None]:
    """Judge the lines of a script read from `files` (none where the line itself holds its text). One that lay on the
    disk and that no judged line writes is a stored one."""
    files = list(files)
    token = _stored.set(bool(files) and not written_by_line(files) and not made_unknown(files))
    try:
        yield
    finally:
        _stored.reset(token)


def judged() -> tuple[tuple[tuple[str, str], ...], bool]:
    """What the answers here read beside their arguments: the lines `reading` judges, and whether `script` reads
    a stored one. Part of the key of an answer that is kept."""
    return _lines.get(), _stored.get()


def lines_of(line: str) -> list[str]:
    """The line and each command line inside it (`$(...)`), whose writes a command beside them reads."""
    return list(_lines_within(line))


@functools.lru_cache(maxsize=None)
def _lines_within(line: str) -> tuple[str, ...]:
    """lines_of, found once a call of the hook for each line: every command of a script asks it of the whole
    script. It reads nothing but the line."""
    return (line, *(each for token in _tokens(line) if token[0] == "inner" for each in _lines_within(token[1])))


def copiers() -> frozenset[str]:
    """The programs that put a file under another name with its content, which with_sources reads."""
    return registry.names_with("writes", copies_content=True)


def same_file(one: str, other: Path) -> bool:
    """Whether two real paths name one file, however either is spelled."""
    return len(Path(one).parts) == len(other.parts) and holds(Path(one), other)


def with_sources(paths: list[Path]) -> tuple[list[Path], str | None]:
    """`paths`, followed by the files the line puts in the place of those that are there; and why what is sent
    cannot be told, where one of those files cannot be read."""
    out, unknown = list(paths), None
    waiting = [Path(os.path.realpath(path)) for path in paths if path_checks.exists(path, untold=True)]
    put, written = _put_there() if waiting else ({}, set())
    if not put:
        return out, unknown
    seen: set[str] = set()
    while waiting:
        made = waiting.pop()
        for source in (source for target, sources in put.items() if same_file(target, made) for source in sources):
            if source is None:
                unknown = REPLACED
            elif source not in seen:
                seen.add(source)
                if any(same_file(target, Path(source)) for target in written):
                    unknown = REPLACED      # the line writes the source too, before the copy or after it
                if path_checks.exists(Path(source), untold=True):
                    out.append(Path(source))
                elif not any(same_file(target, Path(source)) for target in put):
                    unknown = REPLACED
                waiting.append(Path(source))
    return out, unknown


def written_by_line(paths: Iterable[Path]) -> bool:
    """Whether a judged line writes one of `paths` itself: what it holds by then is not what the disk holds now."""
    _, written = _put_there()
    return any(same_file(made, Path(os.path.realpath(path))) for path in paths for made in written)


@functools.lru_cache(maxsize=64)
def _writes(line: str, here: str) -> line_writes.Writes:
    """line_writes.of, read once for all that ask it of a line: a line that runs many scripts asks it for each."""
    return line_writes.of(line, here)


def unplaced() -> bool:
    """Whether a judged line writes, copies or reads a file by a name it does not settle (gated_words.told): it may be
    any of the files a send reads."""
    return any(not gated_words.told(name, command) for command, here in _lines.get()
               for line in lines_of(command) for name in _writes(line, here).unplaced)


def unplaced_before(places: tuple[tuple[str, int], ...]) -> bool:
    """`unplaced`, of what the line of a command runs ahead of it (Command.places). Not asked of a stored script: one
    writes where its own variables say as it runs all the time (`> "${WORK}/out"`), and is judged by the words it is
    handed."""
    if _stored.get() or not places or not _lines.get():
        return False
    line, start = places[-1]
    here = _lines.get()[-1][1]
    if not any(_writes(each, here).unplaced for each in lines_of(line)):
        return False                        # nothing to read the line a second time for
    spots: list[tuple[int, int]] = []
    tokens = _tokens(line, places=spots)
    ahead = line
    if not any(token[0] == "word" and token[1] in REPEATS for token in tokens):
        ahead = line[:spots[start][0]]
    return any(not gated_words.told(name, line) for each in lines_of(ahead)
               for name in _writes(each, here).unplaced)


def made_unknown(paths: Iterable[Path]) -> bool:
    """Whether a judged line may put into one of `paths` what it does not hold itself: a command's output, a text the
    shell fills in, or a file that is made so."""
    written = [_writes(line, here) for command, here in _lines.get() for line in lines_of(command)]
    waiting = [os.path.realpath(path) for path in paths]
    seen = set(waiting)
    while waiting:
        made = Path(waiting.pop())
        for writes in written:
            if any(same_file(target, made) for _, target in writes.unread) \
                    or any(isinstance(text, line_writes.Untold) for target, texts in writes.texts.items()
                           if same_file(target, made) for text in texts):
                return True
            for target, sources in writes.copies.items():
                if same_file(target, made):
                    waiting += [source for source in sources if source not in seen]
                    seen.update(sources)
    return False


def fed_unknown(programs: Iterable[str]) -> bool:
    """Whether a judged line feeds one of `programs` a text part of which the shell fills in as it runs."""
    return any(os.path.basename(program) in programs and isinstance(text, line_writes.Untold)
               for command, here in _lines.get() for line in lines_of(command)
               for program, text in _writes(line, here).fed)


def _put_there() -> tuple[dict[str, set[str | None]], set[str]]:
    """(real path -> what the judged lines put there: the files whose content it gets, None for one not named; the
    real paths they write text or a command's output into)."""
    put: dict[str, set[str | None]] = {}
    written: set[str] = set()
    for command, here in _lines.get():
        for line in lines_of(command):
            writes = line_writes.of(line, here)
            for made, sources in writes.copies.items():
                put.setdefault(made, set()).update(sources)
            for how, made in writes.unread:
                if how in copiers():
                    put.setdefault(made, set()).add(None)
                else:
                    written.add(made)
            written.update(writes.texts)
    return put, written
