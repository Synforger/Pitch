"""One spelling of a path for every comparison the guard makes: the hooks and the scanners import it.

A name with a voiced kana or an accent has two Unicode spellings: composed (NFC, what a person
types and what the settings hold) and decomposed (NFD, what Finder, downloads and synced drives
often store). macOS opens either spelling of the same file, but hands back the stored one from
the working folder and a folder's listing, and a path is compared byte by byte. An area whose
line is written composed would then not hold a folder stored decomposed: a read inside it would
mark nothing. Every path the guard compares is therefore spelled composed, whenever that
spelling still reaches the same file.

Upper and lower case are the same trouble: a file system that takes either (macOS's, as installed)
opens `Org/a` for `org/a`, and hands the path back as it was asked. So whether a path lies under an
area's folder is asked of `holds` and `holds_below`, which compare name by name without case, as
closed_files does. The disk is not asked, and every file system is judged alike: where one tells
the cases apart, a folder that differs only in case counts as the area's too. What takes a place
out of the areas goes the other way, so that no such folder is taken out with it: a line of the
areas is asked of `line_holds`, which holds `_exempt` and `_outside` to the letters.
"""

from __future__ import annotations

import contextlib
import functools
import os
import unicodedata
from collections.abc import Callable, Iterator
from pathlib import Path

#: The names of the lines of the areas that take places out of every area.
TAKING_OUT = ("_exempt", "_outside")
#: How many paths' compared names are kept. The roots and the paths one judgement names are far
#: fewer; a walk of the documents names hundreds of thousands, which are not worth keeping.
NAMES_KEPT = 4096
#: Where macOS mounts the volume that holds what is written. Its folders stand at the root too (`/Users`,
#: `/private`) by firmlinks, which `realpath` does not fold into one spelling as it does a link.
DATA_VOLUME = "/System/Volumes/Data"


@functools.lru_cache(maxsize=None)
def base_name(path: str) -> str:
    """`os.path.basename`, kept: the readers of a command line ask it of the same few words tens of thousands of
    times in one judgement."""
    return os.path.basename(path)


#: How deep a path may lie to be asked for by its folder.
MOST_FOLDERS = 60
#: Where each path from the root was found to lead, while `remembering`; None outside it.
_real_paths: dict[str, str] | None = None
#: What a caller's own question of where a path leads was told, by the words it asked with; None outside `remembering`.
_told: dict[tuple, Path] | None = None


@contextlib.contextmanager
def remembering() -> Iterator[None]:
    """Ask the file system once for where each path from the root leads while the block runs: for one judgement of a
    call, which makes no link and moves nothing it judges, and asks of the same few paths over and over. A path that
    is not from the root hangs on the folder the process stands in and is asked each time, as every path is outside
    the block."""
    global _real_paths, _told
    before = _real_paths, _told
    _real_paths, _told = {}, {}
    try:
        yield
    finally:
        _real_paths, _told = before


def told() -> dict[tuple, Path] | None:
    """Where a caller keeps the answers to a question of its own that is built on where a path leads: emptied with
    the paths as the block of `remembering` ends, and None outside it. Keep only an answer for a path from the
    root."""
    return _told


def real_path(path: str) -> str:
    """os.path.realpath, asked once for a path from the root while `remembering`."""
    if _real_paths is None or not path.startswith("/"):
        return os.path.realpath(path)
    found = _real_paths.get(path)
    if found is None:
        found = _real_paths[path] = _led_from_its_folder(path)
    return found


def _led_from_its_folder(path: str) -> str:
    """os.path.realpath of a path from the root, its folder's taken from what is remembered: a judgement names many
    files of a few folders, and each would be looked at from the root down."""
    folder, name = os.path.split(path)
    if name in ("", ".", "..") or "\0" in path or path.startswith("//") or path.count("/") > MOST_FOLDERS:
        return os.path.realpath(path)
    there = os.path.join(real_path(folder), name)
    return os.path.realpath(there) if os.path.islink(there) else there


def composed(path: str | os.PathLike) -> Path:
    """The path spelled composed (NFC), without touching the disk: for a path to compare that
    came from a folder's listing, beside a root that `resolved` gave."""
    return Path(unicodedata.normalize("NFC", os.fspath(path)))


@functools.lru_cache(maxsize=NAMES_KEPT)
def _compared_names(path: Path) -> tuple[str, ...]:
    """The names of a path from the root down, composed and without their case."""
    return tuple(unicodedata.normalize("NFC", name).casefold() for name in path.parts)


#: A path's names as `holds` compares them, for a caller that keeps many places to ask about.
compared_names = _compared_names


def holds(root: Path, path: Path) -> bool:
    """Whether `path` is the folder `root` or lies under it, in whatever case and composition either
    is written. Both are real paths (`resolved`)."""
    above = _compared_names(root)
    return _compared_names(path)[:len(above)] == above


def holds_below(root: Path, path: Path) -> bool:
    """Whether `path` lies under the folder `root` and is not that folder itself (see `holds`)."""
    return len(path.parts) > len(root.parts) and holds(root, path)


def holds_as_written(root: Path, path: Path) -> bool:
    """Whether `path` is the folder `root` or lies under it, letter for letter."""
    return path == root or root in path.parents


def line_holds(name: str, root: Path, path: Path) -> bool:
    """Whether the line `name root` of the areas holds `path`: a line that puts places in an area in
    whatever case either is written (`holds`), one that takes them out (`TAKING_OUT`) only letter
    for letter. Both ways a doubtful spelling stays guarded."""
    return holds_as_written(root, path) if name in TAKING_OUT else holds(root, path)


def named_by(lines: list[tuple[str, Path]]) -> Callable[[Path], bool]:
    """A test of whether a path is the very folder one of the lines `(name, root)` names, each taken
    as `line_holds` takes it: for a walk, which asks it of every folder it meets."""
    as_written = {root for name, root in lines if name in TAKING_OUT}
    in_either_case = {_compared_names(root) for name, root in lines if name not in TAKING_OUT}
    return lambda path: path in as_written or _compared_names(path) in in_either_case


def from_root(real: str) -> str:
    """A real path spelled from the root, where it is spelled under the data volume and what of it
    is there stands at the root too: for `resolved`, and for a path that came from a folder's listing."""
    if not real.casefold().startswith(f"{DATA_VOLUME.casefold()}/"):
        return real
    short = real[len(DATA_VOLUME):]
    there, at_root = real, short
    while not os.path.lexists(there):
        there, at_root = os.path.dirname(there), os.path.dirname(at_root)
    try:
        return short if os.path.samefile(there, at_root) else real
    except OSError:
        return real


def resolved(path: str | os.PathLike) -> Path:
    """The real path (links followed), spelled composed when the composed spelling reaches a file
    or folder too (a file system that tells the two spellings apart keeps the stored one)."""
    real = from_root(real_path(os.fspath(path)))
    nfc = unicodedata.normalize("NFC", real)
    if nfc == real or os.path.lexists(nfc) or not os.path.lexists(real):
        return Path(nfc)
    return Path(real)
