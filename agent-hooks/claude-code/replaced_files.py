"""The files a command line puts under another name before a send may read that name (`cp key a.cpp; ssh h < a.cpp`),
and whether what a file holds by then can be told at all.

A send's files are read from the disk as the hook finds it, which is before the line runs. `reading` says which line
is judged, and `with_sources` adds to the files a send reads those the line puts in their place. `unplaced`,
`made_unknown` and `fed_unknown` say where the disk and the line together still do not tell what is sent or run
(outgoing.py).
"""

from __future__ import annotations

import ast
import contextlib
import contextvars
import functools
import os
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import NamedTuple

import cdpath
import gated_words
import path_checks
from calls import line_writes
from path_forms import holds, real_path
from programs import registry
from shell_commands import _tokens

#: Why what a send reads is not known.
REPLACED = "a file the command line replaces with one that cannot be read"
#: Among the files code writes: it writes where it does not say, which may be any file.
ANY_FILE = "/$any"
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


class _Said(NamedTuple):
    """What the answers here read of one judged line, and all they read of it."""

    unplaced: bool                                   # a name it writes, copies or reads by is not settled
    copies: tuple[tuple[str, tuple[str, ...]], ...]  # (real path, the real paths whose content is put there)
    texts: tuple[tuple[str, bool], ...]              # (real path text is written to, part of it is filled in)
    unread: tuple[tuple[str, str], ...]              # (how it is written, real path)
    fed_filled: tuple[str, ...]                      # the programs fed a text part of which is filled in
    coded: tuple[line_writes.Code, ...]              # the Python code it starts (with `shells`)


def judged() -> tuple[tuple[object, ...], str | None, bool]:
    """What the answers here read beside their arguments: what the lines `reading` judges say, the folder of the
    innermost one, and whether `script` reads a stored one. Part of the key of an answer that is kept: a script
    is reached through many lines that say the same."""
    lines = _lines.get()
    try:
        said: tuple[object, ...] = _said()
    except ValueError:      # a line that cannot be split into its commands: the lines themselves are the key, and
        said = lines        # what asks about them below raises as it reaches that line
    return said, lines[-1][1] if lines else None, _stored.get()


def _said(shells: int = 0) -> tuple[_Said, ...]:
    """What the judged lines say, each thing said once, in the order it is first said."""
    return tuple(dict.fromkeys(_each_said(shells)))


def _each_said(shells: int = 0) -> Iterator[_Said]:
    """What each judged line says, a line read as it is reached. With `shells`, what the shell and Python code it
    starts write is read too, that many starts deep: asked only of a file that is sent, since it reads that code."""
    told = cdpath.judged_line(), os.environ.get(cdpath.OFF)
    for command, here in _lines.get():
        yield from _said_by(command, here, shells, *told)


@functools.lru_cache(maxsize=None)
def _said_by(command: str, here: str, shells: int, *_told: object) -> tuple[_Said, ...]:
    """What the line and each line inside it say, standing in `here`. `_told` is what line_writes.of reads beside
    them: what CDPATH is told."""
    out = []
    for line in lines_of(command):
        writes = line_writes.of(line, here, shells=shells)
        out.append(_Said(
            any(not gated_words.told(name, command) for name in writes.unplaced),
            tuple((made, tuple(sources)) for made, sources in writes.copies.items()),
            tuple((made, any(isinstance(text, line_writes.Untold) for text in texts))
                  for made, texts in writes.texts.items()),
            tuple(writes.unread),
            tuple(program for program, text in writes.fed if isinstance(text, line_writes.Untold)),
            tuple(writes.codes)))
    return tuple(out)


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


@functools.lru_cache(maxsize=None)
def same_file(one: str, other: Path) -> bool:
    """Whether two real paths name one file, however either is spelled. It reads nothing but the two names."""
    return len(Path(one).parts) == len(other.parts) and holds(Path(one), other)


def with_sources(paths: list[Path]) -> tuple[list[Path], str | None]:
    """`paths`, followed by the files the line puts in the place of those that are there; and why what is sent
    cannot be told, where one of those files cannot be read."""
    out, unknown = list(paths), None
    waiting = [Path(os.path.realpath(path)) for path in paths if path_checks.exists(path, untold=True)]
    put, written = _put_there(line_writes.SHELL_DEPTH) if waiting else ({}, set())
    coded = _coded() if waiting else set()
    if ANY_FILE in coded or any(same_file(made, path) for made in coded - set(put) for path in waiting):
        unknown = REPLACED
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


def changed_by_line(paths: Iterable[Path], *, read: bool = True) -> bool:
    """Whether what one of `paths` holds may not, by the time a program reads it, be what the disk holds now: a
    judged line writes it or puts another file in its place or in that of a folder that holds it. With `read`, for
    a file whose text is taken, the code those lines start is read as well, and code that writes where it does not
    say counts."""
    shells = line_writes.SHELL_DEPTH if read else 0
    put, written = _put_there(shells)
    coded = _coded() if read else set()
    if ANY_FILE in coded:
        return True
    made = [*written, *coded, *(target for target, sources in put.items() if sources != {target})]
    reals = [Path(real_path(str(path))) for path in paths]
    return any(same_file(target, here) for real in reals for here in (real, *real.parents) for target in made)


def _coded() -> set[str]:
    """The files the Python code the judged lines start writes itself. Worked out only where a file that is sent
    asks: finding where code writes reads the scripts a line runs, which reads what the line writes."""
    return {made for said in _said(line_writes.SHELL_DEPTH) for code in said.coded for made in _written_by(code)}


@functools.lru_cache(maxsize=None)
def _written_by(code: line_writes.Code) -> tuple[str, ...]:
    """The real paths `code` writes (what the commands it runs write is read off their lines), with ANY_FILE for
    code the line holds that writes somewhere it does not spell, and for code too deep to follow."""
    import code_writes   # loaded only for a send of a file on a line that starts Python
    try:
        filled = code_writes.python.with_arguments(code.text, list(code.words)) if code.words else code.text
        names = [_spelled_target(node) for _, node in code_writes.python.written_nodes(filled)]
        unsettled = code.of_the_line and (None in names or code_writes.python.writes_where_unknown(filled))
    except RecursionError:
        return (ANY_FILE,)
    made = tuple(os.path.realpath(os.path.join(code.here, name)) for name in names if name is not None)
    return (*made, ANY_FILE) if unsettled else made


def _spelled_target(node: ast.AST) -> str | None:
    """The name a write goes to where the code spells it (`"a.txt"`, `Path("a.txt")`), None where it is a
    variable or put together."""
    if isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords \
            and getattr(node.func, "attr", getattr(node.func, "id", "")) in ("Path", "PurePath"):
        node = node.args[0]
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


@functools.lru_cache(maxsize=64)
def _writes(line: str, here: str) -> line_writes.Writes:
    """line_writes.of, read once for all that ask it of a line: a line that runs many scripts asks it for each."""
    return line_writes.of(line, here)


def unplaced() -> bool:
    """Whether a judged line writes, copies or reads a file by a name it does not settle (gated_words.told): it may be
    any of the files a send reads."""
    return any(said.unplaced for said in _each_said())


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
    return _made_unknown(tuple(paths), _said())


@functools.lru_cache(maxsize=None)
def _made_unknown(paths: tuple[Path, ...], said: tuple[_Said, ...]) -> bool:
    """made_unknown, found once a call of the hook: each command of a script asks it of the same files."""
    waiting = [os.path.realpath(path) for path in paths]
    seen = set(waiting)
    while waiting:
        made = Path(waiting.pop())
        for line in said:
            if any(same_file(target, made) for _, target in line.unread) \
                    or any(filled and same_file(target, made) for target, filled in line.texts):
                return True
            for target, sources in line.copies:
                if same_file(target, made):
                    waiting += [source for source in sources if source not in seen]
                    seen.update(sources)
    return False


def fed_unknown(programs: Iterable[str]) -> bool:
    """Whether a judged line feeds one of `programs` a text part of which the shell fills in as it runs."""
    return any(os.path.basename(program) in programs for said in _each_said() for program in said.fed_filled)


def _put_there(shells: int = 0) -> tuple[dict[str, set[str | None]], set[str]]:
    """(real path -> what the judged lines put there: the files whose content it gets, None for one not named; the
    real paths they write text or a command's output into)."""
    put: dict[str, set[str | None]] = {}
    written: set[str] = set()
    for said in _said(shells):
        for made, sources in said.copies:
            put.setdefault(made, set()).update(sources)
        for how, made in said.unread:
            if how in copiers():
                put.setdefault(made, set()).add(None)
            else:
                written.add(made)
        written.update(made for made, _ in said.texts)
    return put, written
