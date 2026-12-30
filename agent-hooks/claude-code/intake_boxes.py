"""The intake boxes of the boundaries, as the machine's intake.txt lists them: the folders of a boundary's
common place that take in files from the work of the areas inside it, where what goes in is compared with
the private documents. Called by area-guard.py, which holds a write to a box and refuses a table that
cannot be read, and by send-scan.py, which asks whether a file goes into a box.

Two kinds of line, a `#` after a blank starting a comment:

    <boundary> <folder>   a box: the boundary's name as areas.txt has it, then a folder from `/` or `~/` that
                          lies in that boundary and in no other one inside it. A boundary may have several.
    _not-own <glob>       documents that are nobody's own work here (what was received, what is handed on):
                          a file is compared with them though it is one of them. The glob is matched as a
                          `file:` pattern of destinations.txt is (intake_apart).

With no table, or no line for a boundary, nothing changes. A table that cannot be read, or a line of
neither form, is broken. A box that the rest of the settings leave unusable (`fault`) is shut: nothing
goes in, and nothing else changes.

Reads the table and where the links of its lines lead; it writes nothing.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import area_roles
from path_forms import holds, holds_as_written, resolved

COMMENT = re.compile(r"(?:^|\s)#")
NOT_OWN = "_not-own"

#: Whether the files of a box would be compared: (folder, boundary) -> a `copies` line hands them to it.
IsCompared = Callable[[Path, str], bool]


class IntakeBroken(Exception):
    """The table is there and cannot be read as written, so which places are held is not known."""


class Box(NamedTuple):
    """One box of the table: the boundary, its folder, and the line's number."""
    boundary: str
    folder: Path
    line: int


class IntakeBoxes:
    """The boxes the table lists, asked which of them holds a write and whether a file goes into one."""

    @classmethod
    def load(cls, table: Path) -> IntakeBoxes:
        """What the table lists, nothing when the machine keeps no table. Raises IntakeBroken for a table
        that cannot be read or a line of neither form."""
        if not (table.exists() or table.is_symlink()):
            return cls(table, [], [])
        try:
            text = table.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise IntakeBroken(f"{table} cannot be read ({type(error).__name__})") from error
        boxes, not_own = [], []
        for number, line in enumerate(text.splitlines(), 1):
            words = COMMENT.split(line, maxsplit=1)[0].strip().split(maxsplit=1)
            if not words:
                continue
            if words[0] == NOT_OWN:
                if len(words) != 2 or words[1].startswith("file:"):
                    raise IntakeBroken(f"{table}:{number} is not `{NOT_OWN} <glob>` with a path pattern (no `file:`)")
                not_own.append(words[1])
            elif len(words) != 2 or words[0].startswith("_") or not words[1].startswith(("/", "~/")):
                raise IntakeBroken(f"{table}:{number} is not `<boundary> <folder>` with a folder from `/` or `~/`, "
                                   f"nor `{NOT_OWN} <glob>`")
            else:
                boxes.append(Box(words[0], resolved(os.path.expanduser(words[1])), number))
        return cls(table, boxes, not_own)

    def __init__(self, table: Path, boxes: list[Box], not_own: list[str]) -> None:
        self._table = table
        self._boxes = boxes
        self._not_own = not_own

    @property
    def not_own(self) -> list[str]:
        """The globs of the documents that are nobody's own work here."""
        return list(self._not_own)

    def fault(self, box: Box, areas: area_roles.Areas, is_compared: IsCompared) -> str | None:
        """Why the box takes nothing, or None. The line is named by its number alone: a folder may carry
        the name of an area the session reading this has not read."""
        where = f"{self._table}:{box.line} takes nothing"
        if box.boundary not in {name for name, _ in areas}:
            return f"{where}: areas.txt has no boundary {box.boundary}"
        if area_roles.innermost(box.folder, areas) != {box.boundary}:
            return f"{where}: its folder does not lie in {box.boundary} alone"
        if not is_compared(box.folder, box.boundary):
            return (f"{where}: no `file:<its folder>/* @here copies` line of destinations.txt holds it, so what "
                    f"goes in would not be compared")
        return None

    def faults(self, areas: area_roles.Areas, is_compared: IsCompared) -> list[str]:
        """Why, for each box that takes nothing."""
        return [why for box in self._boxes if (why := self.fault(box, areas, is_compared))]

    def held_at(self, place: Path, marks: set[str], areas: area_roles.Areas) -> list[Box]:
        """The boxes whose lines hold a session with these marks where it writes `place`: the boxes of a
        boundary around one of the areas a write is held to, when the place lies in that boundary most
        closely or in one of its boxes. None for a session that read the boundary alone, or nothing, and
        for a place of another boundary inside it."""
        inner = area_roles.innermost_marks_for_write(marks, areas)
        owners = area_roles.innermost(place, areas)
        return [box for box in self._boxes
                if any(mark != box.boundary and area_roles.wraps_for_write(box.boundary, mark, areas)
                       for mark in inner)
                and (box.boundary in owners or self.covers(box, place, areas))]

    def covers(self, box: Box, place: Path, areas: area_roles.Areas) -> bool:
        """Whether `place` is the box's folder or lies in it, in the area that folder lies in: an area
        nested inside the folder is not the box's."""
        spot = resolved(place)
        return holds(box.folder, spot) and area_roles.innermost(spot, areas) == area_roles.innermost(box.folder, areas)

    def takes(self, place: Path, boundary: str, areas: area_roles.Areas, is_compared: IsCompared) -> bool:
        """Whether the file at `place` goes into a box of `boundary` that takes files."""
        spot = resolved(place)
        return any(box.boundary == boundary and spot != box.folder and holds_as_written(box.folder, spot)
                   and self.fault(box, areas, is_compared) is None for box in self._boxes)
