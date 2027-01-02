"""Keeps one copy of each folder in sys.path, for a process that loads many parts of the guard (area-guard.py).

Most parts put the folder they import from at the head of sys.path as they load, so a judgement held one folder some
thirty times, and every module loaded later was looked for in each copy.
"""

from __future__ import annotations

import sys


class _OneOfEach:
    """Asked ahead of the finders of Python at each import, and finds nothing itself: it only takes the later copies
    of a folder out of sys.path. The first copy of each stays where it is, so the same module is found as before."""

    def find_spec(self, name: str, path: object = None, target: object = None) -> None:
        if len(set(sys.path)) < len(sys.path):
            sys.path[:] = dict.fromkeys(sys.path)


def keep_one_of_each_folder() -> None:
    """From the next import on, sys.path holds each folder once as a module is looked for."""
    if not any(isinstance(finder, _OneOfEach) for finder in sys.meta_path):
        sys.meta_path.insert(0, _OneOfEach())
