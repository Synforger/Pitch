"""The intake boxes of the boundaries, as the machine's intake.txt lists them: the folders of a boundary's
common place that take in files from the work of the areas inside it, where what goes in is compared with
the private documents. Called by area-guard.py, which holds a write to a box and refuses a table that cannot
be used as written, and by send-scan.py, which asks whether a file goes into a box.

One box a line, `<boundary> <folder>`: the boundary's name as areas.txt has it, then a folder from `/` or
`~/` that lies in that boundary and in no other one inside it, a `#` after a blank starting a comment. A
boundary may have several. With no table, or no line for a boundary, nothing changes.

Reads the table and where the links of its lines lead; it writes nothing.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import area_roles
from path_forms import resolved

COMMENT = re.compile(r"(?:^|\s)#")


class IntakeBroken(Exception):
    """The table is there and cannot be used as written, so which places are held is not known."""


class Box(NamedTuple):
    """One line of the table: the boundary, its box, and the line's number."""
    boundary: str
    folder: Path
    line: int


class IntakeBoxes:
    """The boxes the table lists, asked which of them a write is held to and whether a file goes into one."""

    @classmethod
    def load(cls, table: Path) -> IntakeBoxes:
        """The table's boxes, none when the machine keeps no table. Raises IntakeBroken for a table that
        cannot be read or a line that is not a box."""
        if not (table.exists() or table.is_symlink()):
            return cls(table, [])
        try:
            text = table.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise IntakeBroken(f"{table} cannot be read ({type(error).__name__})") from error
        boxes = []
        for number, line in enumerate(text.splitlines(), 1):
            words = COMMENT.split(line, maxsplit=1)[0].strip().split(maxsplit=1)
            if not words:
                continue
            if len(words) != 2 or not words[1].startswith(("/", "~/")):
                raise IntakeBroken(f"{table}:{number} is not `<boundary> <folder>` with a folder from `/` or `~/`")
            boxes.append(Box(words[0], resolved(os.path.expanduser(words[1])), number))
        return cls(table, boxes)

    def __init__(self, table: Path, boxes: list[Box]) -> None:
        self._table = table
        self._boxes = boxes

    def require_usable(self, areas: area_roles.Areas, is_compared: Callable[[Box], bool]) -> None:
        """Raises IntakeBroken for a box that does not lie in its boundary alone, or whose files would not
        be compared (`is_compared`): no box takes files in unlooked at."""
        for box in self._boxes:
            where = f"{self._table}:{box.line}: {box.folder}"
            if area_roles.innermost(box.folder, areas) != {box.boundary}:
                raise IntakeBroken(f"{where} is not a folder of {box.boundary} alone: a box lies in its boundary "
                                   f"and in no other one inside it")
            if not is_compared(box):
                raise IntakeBroken(f"{where} is held by no `file:{box.folder}/* @here copies` line of "
                                   f"destinations.txt, so what goes in would not be compared: give "
                                   f"destinations.txt that line, or take this one out")

    def held_at(self, place: Path, marks: set[str], areas: area_roles.Areas) -> list[Path]:
        """The boxes a session with these marks is held to where it writes `place`: those of the boundary
        the place lies in most closely, when one of the marks a write is held to is an area that boundary
        is around. None for a session that read the boundary alone, or nothing, and for a place of another
        boundary inside it."""
        owners = area_roles.innermost(place, areas)
        here = [box for box in self._boxes if box.boundary in owners]
        if not here:
            return []
        inner = area_roles.innermost_marks_for_write(marks, areas)
        if not any(mark != box.boundary and area_roles.wraps_for_write(box.boundary, mark, areas)
                   for box in here for mark in inner):
            return []
        return [box.folder for box in here]

    def takes(self, place: Path, boundary: str) -> bool:
        """Whether `place` lies inside a box of `boundary`."""
        inside = resolved(place).parents
        return any(box.boundary == boundary and box.folder in inside for box in self._boxes)
