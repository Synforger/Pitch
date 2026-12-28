"""What a file going into an intake box is not compared with: the document that is that very file, where it
already lies. Called by corpus-scan.py when a scan is given `--apart`.

A file made in the folder of one area is a copy of itself, so compared with that area's documents it would
never be let into a box. Left out for such a file, and for it alone:

  - documents that say the same as the file, and the file a copy takes it from, all in one area: the area
    the source lies in most closely; where that is no area compared (a temporary folder, the box itself) or
    no source is known (a file tool's write, a copy that names none, a look after the call), the one area
    of those compared that holds such a document

Nothing is left out for a file when its source, or any document that says the same, is one that is nobody's
own work (a `_not-own` glob of intake.txt: what was received, what is handed on).

A run another document holds too is still a hit. So is one on a line no page of the file shows (a title or
an author in its properties, an outline): only what the file's own pages say is its own. A run no document
holds any more is no hit either way.

Reads the manifest and, through what it is handed, the documents that hold a hit; writes nothing.
"""

from __future__ import annotations

import fnmatch
import json
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from path_forms import resolved


class Part(NamedTuple):
    """One file of the payload: its first and last line, counted from 1, and the file a copy takes it
    from, or ""."""
    first: int
    last: int
    source: str


class Manifest(NamedTuple):
    """The files of the payload that go into a box, and the globs of the documents that are nobody's own."""
    parts: list[Part]
    not_own: list[str]


class Document(NamedTuple):
    """A document, the area it is printed for and, of the prints asked about, those it holds."""
    path: Path
    area: str
    prints: set[int]


class Reading(NamedTuple):
    """What is asked of the documents and the areas: the areas compared, the area a path lies in most
    closely, the roots of the areas, the lines a document would carry if it were sent and those its pages
    show."""
    compared: set[str]
    area_of: Callable[[Path], str | None]
    roots: list[Path]
    sent_lines: Callable[[Path], list[str] | None]
    shown_lines: Callable[[Path], set[str]]


def load_manifest(file: Path) -> Manifest:
    """The manifest as send-scan.py writes it: {"parts": [[first, last, source]], "not_own": [glob]}."""
    written = json.loads(file.read_text(encoding="utf-8"))
    return Manifest([Part(*row) for row in written["parts"]], written["not_own"])


def in_a_part(at: int, parts: list[Part]) -> bool:
    """Whether the line at this index of the payload is a line of one of the files."""
    return any(part.first <= at + 1 <= part.last for part in parts)


def excused(lines: list[str], suspects: dict[str, dict[int, set[int]]], manifest: Manifest,
            holders: list[Document], reading: Reading) -> dict[str, dict[int, set[int]]]:
    """For each area of `suspects` (area -> the index of a line in `lines` -> the prints it was hit by
    there), the prints that are no hit. `holders` are the documents that hold any of them."""
    found: dict[str, dict[int, set[int]]] = {area: {} for area in suspects}
    for part in manifest.parts:
        mine = {area: [at for at in hits if part.first <= at + 1 <= part.last] for area, hits in suspects.items()}
        wanted = set().union(*(suspects[area][at] for area, hit in mine.items() for at in hit))
        if not wanted:
            continue
        itself = _itself(part, _trimmed(lines[part.first - 1:part.last]), wanted, manifest.not_own, holders, reading)
        shown = set().union(*(reading.shown_lines(path) for path in itself))
        for area, hit in mine.items():
            there = [document for document in holders if document.area == area]
            anywhere = set().union(*(document.prints for document in there))
            elsewhere = set().union(*(document.prints for document in there if document.path not in itself))
            for at in hit:
                found[area][at] = suspects[area][at] - (elsewhere if lines[at] in shown else anywhere)
    return found


def _itself(part: Part, text: list[str], wanted: set[int], not_own: list[str], holders: list[Document],
            reading: Reading) -> set[Path]:
    """The documents that are the file of this part and are left out for it."""
    source = resolved(part.source) if part.source else None
    if source and _matches(source, not_own, reading.roots):
        return set()
    alike = [document for document in holders
             if document.prints & wanted and resolved(document.path) != source
             and (sent := reading.sent_lines(document.path)) is not None and _trimmed(sent) == text]
    if any(_matches(resolved(document.path), not_own, reading.roots) for document in alike):
        return set()
    if source and (area := reading.area_of(source)) in reading.compared:
        named = {document.path for document in holders if resolved(document.path) == source}
        return named | {document.path for document in alike if document.area == area}
    areas = {document.area for document in alike} & reading.compared
    return {document.path for document in alike if document.area in areas} if len(areas) == 1 else set()


def _matches(path: Path, globs: list[str], roots: list[Path]) -> bool:
    """Whether one of the globs matches the path, as a `file:` pattern of destinations.txt is matched
    (without case, `*` reaching across folders), spelled from `~`, from `/`, or from the folder of an area
    that holds it."""
    if not globs:
        return False
    home = resolved(Path.home())
    spellings = [path.as_posix()]
    if home in path.parents:
        spellings.append(f"~/{path.relative_to(home).as_posix()}")
    spellings += [path.relative_to(root).as_posix() for root in roots if root in path.parents]
    return any(fnmatch.fnmatchcase(spelled.lower(), unicodedata.normalize("NFC", glob).lower())
               for spelled in spellings for glob in globs)


def _trimmed(lines: list[str]) -> list[str]:
    """`lines` without the empty ones at the end."""
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    return lines[:end]
