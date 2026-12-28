"""What a file going into an intake box is not compared with: the document that is that very file, where it
already lies. Called by corpus-scan.py when a scan is given `--apart`.

A file made in the folder of one area is a copy of itself, so compared with that area's documents it would
never be let into a box. Left out for such a file, and for it alone:

  - a document that says the same as the file
  - the file a copy takes it from

A run another document holds too is still a hit. So is one on a line no page of the file shows (a title or
an author in its properties, an outline): only what the file's own pages say is its own. A run no document
holds any more is no hit either way.

Reads the manifest and, through what it is handed, the documents that hold a hit; writes nothing.
"""

from __future__ import annotations

import json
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


class Document(NamedTuple):
    """A document of an area and, of the prints asked about, those it holds."""
    path: Path
    prints: set[int]


def load_parts(manifest: Path) -> list[Part]:
    """The parts a manifest lists, each as [first, last, source]."""
    return [Part(*row) for row in json.loads(manifest.read_text(encoding="utf-8"))]


def in_a_part(at: int, parts: list[Part]) -> bool:
    """Whether the line at this index of the payload is a line of one of the files."""
    return any(part.first <= at + 1 <= part.last for part in parts)


def excused(lines: list[str], suspects: dict[int, set[int]], parts: list[Part], holders: list[Document],
            sent_lines: Callable[[Path], list[str] | None],
            shown_lines: Callable[[Path], set[str]]) -> dict[int, set[int]]:
    """For each line of `suspects` (its index in `lines` -> the prints it was hit by), the prints that are
    no hit. `holders` are the documents of one area that hold any of them; `sent_lines` gives what a
    document would carry if it were sent, `shown_lines` what its pages show."""
    found = {}
    anywhere = set().union(*(document.prints for document in holders))
    for part in parts:
        hit = [at for at in suspects if part.first <= at + 1 <= part.last]
        if not hit:
            continue
        wanted = set().union(*(suspects[at] for at in hit))
        itself, shown = _itself(part, _trimmed(lines[part.first - 1:part.last]), wanted, holders,
                                sent_lines, shown_lines)
        elsewhere = set().union(*(document.prints for document in holders if document.path not in itself))
        for at in hit:
            found[at] = suspects[at] - (elsewhere if lines[at] in shown else anywhere)
    return found


def _itself(part: Part, text: list[str], wanted: set[int], holders: list[Document],
            sent_lines: Callable[[Path], list[str] | None],
            shown_lines: Callable[[Path], set[str]]) -> tuple[set[Path], set[str]]:
    """(the documents that are the file of this part, the lines their pages show). Documents that say the
    same hold the same prints, so once one is found only those holding as many are read."""
    itself: set[Path] = set()
    shown: set[str] = set()
    alike = None
    for document in sorted(holders, key=lambda one: len(one.prints & wanted), reverse=True):
        count = len(document.prints & wanted)
        if not count:
            break
        if not (part.source and resolved(document.path) == Path(part.source)):
            if alike not in (None, count):
                continue
            sent = sent_lines(document.path)
            if sent is None or _trimmed(sent) != text:
                continue
            alike = count
        itself.add(document.path)
        shown |= shown_lines(document.path)
    return itself, shown


def _trimmed(lines: list[str]) -> list[str]:
    """`lines` without the empty ones at the end."""
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    return lines[:end]
