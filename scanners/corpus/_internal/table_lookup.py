"""Which of many prints some table holds: corpus-scan.py asks once for all the lines of what is sent.

A table is sorted and holds up to millions of prints, so what this costs must follow what is sent
and not what the areas hold.
"""

from __future__ import annotations

from array import array
from bisect import bisect_left
from itertools import repeat

#: A table of at most this many times the prints asked for is walked whole, a larger one is searched
#: a print at a time: a walk costs about 75 ns an element of the table, a search about 500 ns a print.
WALKED_RATIO = 6


def held(wanted: set[int], tables: list[array]) -> set[int]:
    """The prints of `wanted` that one of `tables` holds. Each table is sorted."""
    found: set[int] = set()
    ordered: list[int] | None = None
    for table in tables:
        if len(table) <= WALKED_RATIO * len(wanted):
            found |= wanted.intersection(table)
            continue
        if ordered is None:
            ordered = sorted(wanted)     # neighbours in the order asked lie near each other in the table
        # The search stops at the last element, so every place it gives is one of the table: what
        # lies there is in the table, and is kept when it was asked for.
        places = map(bisect_left, repeat(table), ordered, repeat(0), repeat(len(table) - 1))
        found |= wanted.intersection(map(table.__getitem__, places))
    return found
