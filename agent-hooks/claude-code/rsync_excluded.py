"""Which files under a folder an rsync leaves behind, by the `--exclude` words the command line writes out, so that
outgoing.py reads a folder that is sent without them. A name as written and a `*` are followed, a leading and a
trailing `/` as rsync reads them. Where the line may send them after all (another rule, a list of files), or what it
excludes cannot be told (a variable, a list that cannot be read), nothing is left out."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

import replaced_files
from command_folder import CommandFolder
from shell_commands import expands

#: Options after which an excluded file may still go, or under which its name stands otherwise; a shorter spelling
#: of one counts as it.
UNDOES = ("--include", "--include-from", "--filter", "--files-from", "--from0", "--relative")
UNDOES_LETTERS = frozenset("fFR0")
#: What a pattern holds that is not followed here: it leaves nothing out.
NOT_FOLLOWED = re.compile(r"[?\[\\]|\*\*")


class LeftOut(NamedTuple):
    """The patterns of one rsync, for one of its sources."""
    patterns: tuple[str, ...]
    contents: bool      # the source is written with a `/` after it: its files stand at the root of the transfer

    def __call__(self, folder: Path, parts: tuple[str, ...], is_dir: bool) -> bool:
        """Whether what stands at `parts` under `folder`, the source, stays behind."""
        stands = parts if self.contents else (folder.name, *parts)
        return bool(stands) and any(_matches(pattern, stands, is_dir) for pattern in self.patterns)


def _matches(pattern: str, stands: tuple[str, ...], is_dir: bool) -> bool:
    if pattern.endswith("/") and not is_dir:
        return False
    wanted = pattern.strip("/").split("/")
    if len(stands) < len(wanted) or pattern.startswith("/") and len(stands) != len(wanted):
        return False
    return all(re.fullmatch(".*".join(map(re.escape, want.split("*"))), name, re.S)
               for want, name in zip(wanted, stands[-len(wanted):]))


def patterns(words: Sequence[str], options: Sequence[tuple[str, str | None]], sources: Sequence[str],
             folder: CommandFolder) -> tuple[str, ...]:
    """The patterns an rsync of `words` leaves files out by; `options` and `sources` as split_options cut them."""
    for word in words[:words.index("--") if "--" in words else len(words)]:
        name = word.partition("=")[0]
        if name.startswith("--") and len(name) > 3 and any(long.startswith(name) for long in UNDOES):
            return ()
        if word.startswith("-") and not word.startswith("--") and UNDOES_LETTERS & set(word[1:]):
            return ()
    if any(map(expands, [*sources, *(value for _, value in options if value), *(option for option, _ in options)])):
        return ()
    written: list[str] = []
    for option, value in options:
        name, equals, attached = option.partition("=")
        value = attached if equals else value
        if value is None:
            continue
        if name == "--exclude":
            written.append(value)
        elif name == "--exclude-from":
            if (listed := _listed(value, folder)) is None:
                return ()
            written += listed
    found = []
    for pattern in written:
        if pattern == "!" or pattern.startswith(("+ ", "+_")):
            return ()
        pattern = pattern[2:] if pattern.startswith(("- ", "-_")) else pattern
        if pattern.strip("/") and not NOT_FOLLOWED.search(pattern):
            found.append(pattern)
    return tuple(found)


def _listed(ref: str, folder: CommandFolder) -> list[str] | None:
    """The patterns of an `--exclude-from` file, or None where which file it is, or what it holds as rsync reads it,
    cannot be told."""
    paths = folder.paths_of(ref)
    if ref == "-" or paths is None or len(paths) != 1 or replaced_files.unplaced() \
            or replaced_files.written_by_line(paths) or not os.path.isfile(paths[0]):
        return None
    try:
        with open(paths[0], encoding="utf-8") as listed:
            lines = listed.read().splitlines()
    except (OSError, UnicodeError):
        return None
    return [line for line in lines if line and not line.startswith((";", "#"))]


def for_source(found: tuple[str, ...], source: str) -> LeftOut | None:
    """What stays behind of one source, as the line writes it."""
    return LeftOut(found, os.path.basename(source) in ("", ".", "..")) if found else None
