"""Settings text moved into the disposable copy of after-notices: a home folder spelled in full is spelled where the
copy keeps it, and a list of folders names both.

Used by shadow_settings.py. Nothing here reads a file, so a test calls it as it is.
"""
from __future__ import annotations

import re

#: The ways a settings file says the home folder at the head of a path.
HOME_WORD = re.compile(r"""(?<![^\s"'])(?:~|\$HOME|\$\{HOME\})(?=/|$|[\s"'])""", re.MULTILINE)
#: An absolute path at the head of a word, or after `file:`.
ABSOLUTE_HEAD = re.compile(r"""(?:(?<![^\s"'])|(?<=file:))/(?=[^\s"'/])""", re.MULTILINE)
#: A `file:` pattern that spells a path in full.
ABSOLUTE_FILE_PATTERN = re.compile(r"(?<=file:)/(?=[^\s/])")


def home_prefix(homes: list[str]) -> re.Pattern[str]:
    """The home folder spelled in full in any of `homes`, as a whole path or the head of one, not as the start of a
    longer name."""
    spellings = "|".join(map(re.escape, sorted(set(homes), key=len, reverse=True)))
    return re.compile(rf"""(?:{spellings})(?=/|$|[\s"'`)\]:,])""", re.MULTILINE)


def relocated(text: str, homes: list[str], files_root: str) -> str:
    """The text with the home folder (`homes`: its spellings, the resolved one last) spelled where the copy keeps
    it, and so each `file:` pattern that spells a path in full. `~` and `$HOME` stay: the copy's HOME moves them."""
    moved = home_prefix(homes).sub(lambda _: files_root + homes[-1], text)
    return ABSOLUTE_FILE_PATTERN.sub(
        lambda found: "/" if moved.startswith(files_root, found.start()) else f"{files_root}/", moved)


def with_both(text: str, home: str, files_root: str) -> str:
    """A list of folders that names, for each line naming a path, the machine's folder and the copy's: the scan of
    private documents still reads the machine's documents, and a write into the copy is placed as it would be."""
    lines = []
    for line in text.split("\n"):
        real = HOME_WORD.sub(lambda _: home, line)
        if line.lstrip().startswith("#") or not ABSOLUTE_HEAD.search(real):
            lines.append(line)
            continue
        lines.extend([real, ABSOLUTE_HEAD.sub(lambda _: f"{files_root}/", real)])
    return "\n".join(lines)
