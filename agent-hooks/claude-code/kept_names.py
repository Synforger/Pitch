"""Which name of something the guard keeps a text spells.

area-guard.py asks this of a file it would let run unread (calls/installed.py): it hands in the places and names from
its own tables. Only what the text spells is found: a name put together of pieces as the code runs is not.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from pathlib import Path

#: The spellings that switch a check off or move a conversation's records, as (what is told, what finds it).
SPELLINGS = (("--no-verify", re.compile(r"--no-verify")),
             ("hooksPath", re.compile(r"hookspath", re.IGNORECASE)),
             ("GIT_CONFIG_", re.compile(r"GIT_CONFIG_")),
             ("SKIP=", re.compile(r"(?<![A-Za-z0-9_])SKIP=")),
             ("a folder of Claude's (.claude)", re.compile(r"\.claude(?:-\w+)?(?![\w-])")))


def spelled(text: str, places: Iterable[Path], names: Iterable[str], home: Path) -> tuple[str, int] | None:
    """(the first of these the text spells, its line), or None: a place, written from the root or from the home folder,
    or the name of one (_found_name). Letters are compared without their case, as the file system does."""
    folded = text.casefold()
    for place in places:
        for written in _written(place, home):
            if (at := folded.find(written.casefold())) >= 0:
                return written, folded.count("\n", 0, at) + 1
    for name in names:
        if found := _found_name(name, text):
            return name, text.count("\n", 0, found.start()) + 1
    return None


def switched(text: str) -> str | None:
    """What the first of SPELLINGS the text holds is told as, or None."""
    return next((told for told, pattern in SPELLINGS if pattern.search(text)), None)


def _found_name(name: str, text: str) -> re.Match[str] | None:
    """Where the text writes a name standing alone. One word of English letters is a word of prose too, so it counts
    only as part of a path: a `/` before or after it, or nothing but the name between quotes (`join("org", "…")`)."""
    word = re.escape(name)
    if name.isascii() and name.isalpha():
        shape = rf"(?<=/){word}(?![\w-])|(?<![\w.-]){word}(?=/)|(?<=\"){word}(?=\")|(?<='){word}(?=')"
    else:
        shape = rf"(?<![\w.-]){word}(?![\w-])"
    return re.search(shape, text, re.IGNORECASE)


def _written(place: Path, home: Path) -> Iterator[str]:
    """How a text may write a place. One folder under the home folder is found only as a path from it: its name
    alone is looked for as a name."""
    yield str(place)
    if home not in place.parents:
        return
    under = place.relative_to(home)
    for start in ("~", "$HOME", "${HOME}"):
        yield f"{start}/{under.as_posix()}"
    if len(under.parts) > 1:
        yield under.as_posix()
