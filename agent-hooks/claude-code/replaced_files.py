"""The files a command line puts under another name before a send may read that name (`cp key a.cpp; ssh h < a.cpp`).

A send's files are read from the disk as the hook finds it, which is before the line runs. `reading` says which line
is judged, and `with_sources` adds to the files a send reads those the line puts in their place (outgoing.py).
"""

from __future__ import annotations

import contextlib
import contextvars
import os
from collections.abc import Iterable, Iterator
from pathlib import Path

import path_checks
from calls import line_writes
from path_forms import holds
from programs import registry
from shell_commands import _tokens

#: Why what a send reads is not known.
REPLACED = "a file the command line replaces with one that cannot be read"
_lines: contextvars.ContextVar[tuple[tuple[str, str], ...]] = contextvars.ContextVar("replaced_lines", default=())


@contextlib.contextmanager
def reading(command: str, folders: Iterable[str]) -> Iterator[None]:
    """Judge the sends of `command`, which stands in `folders`, and of the lines inside it."""
    token = _lines.set((*_lines.get(), *((command, here) for here in folders)))
    try:
        yield
    finally:
        _lines.reset(token)


def lines_of(line: str) -> list[str]:
    """The line and each command line inside it (`$(...)`), whose writes a command beside them reads."""
    return [line, *(each for token in _tokens(line) if token[0] == "inner" for each in lines_of(token[1]))]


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
