"""Whether the folder a session works in may make a send, a commit or a write that the areas hand to
groups of sessions (`senders.txt`): what a call of it meets, by the names the lines use.

Called by area-guard.py, which tells what a call does (`sender_calls`) and asks `refusal` before the
send is judged. A destination is named as a `readers.txt` line names a service (an MCP tool,
`browser:<host>`, `host:<host>`, `rclone:<remote>`), and three more ways:

- `repo:<owner>/<name>`: a commit in a clone with that GitHub remote, or a push to it.
- `repo:<folder>`: a commit or a push in the repository whose root is that folder (a worktree is the
  repository it is a worktree of), the way to name one with no remote.
- `file:<path>`: a write, a copy or a removal of a file the pattern matches.

The lines, their groups and their conditions are read and met as those of `readers.txt` (readers.py).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import guard_places
from later import later_part
from path_forms import holds_as_written, resolved
from service_reads import readers

drive_lists = later_part("service_reads.drive_lists")     # only a line that names a list asks for it

REPO = "repo:"
FILE = "file:"
#: Says of a `file:` destination that the folder it names is taken away, with what lies in it.
TAKES_FOLDER = "takes_folder"
#: How the path of a line opens, where the line names a folder or a file of this machine.
PATH_STARTS = ("/", "~", "$")
GLOB = re.compile(r"[*?\[]")


def rooted(pattern: str) -> str:
    """A `file:` or `repo:` pattern that names a path, with the path as real paths are spelled: `~` and
    variables written out, and the links of the folders before its first wildcard followed. Any other
    pattern as it is."""
    kind, colon, path = pattern.partition(":")
    if f"{kind.lower()}:" not in (FILE, REPO) or not path.startswith(PATH_STARTS):
        return pattern
    parts = os.path.expandvars(os.path.expanduser(path)).split("/")
    fixed = next((at for at, part in enumerate(parts) if GLOB.search(part)), len(parts))
    head = str(resolved(Path("/".join(parts[:fixed]) or "/")))
    tail = parts[fixed:]
    return f"{kind}:{'/'.join([head.rstrip('/'), *tail]) if tail else head}"


def sent(destination: str, arguments: dict) -> readers.Calls:
    """The destinations of one send: its name, and for a copy to a path on a host
    (`host:<host>:<path>`) the host alone, as a line names it."""
    parts = destination.split(":", 2)
    if parts[0] == "host" and len(parts) == 3 and "::" not in destination:
        return [(destination, arguments), (f"host:{parts[1]}", arguments)]
    return [(destination, arguments)]


def repository(root: Path | None, slugs: set[str]) -> readers.Calls:
    """The destinations of a commit or a push: the folder of the repository it is made in (`root`), and
    the `<owner>/<name>` it goes by or goes to (`slugs`)."""
    folders = [(f"{REPO}{root}", {})] if root is not None else []
    return folders + [(f"{REPO}{slug}", {}) for slug in sorted(slugs)]


def files(written: list[Path], removed: list[Path]) -> readers.Calls:
    """The destinations of the paths (real ones) a call writes or removes. A path that is no file is
    also a folder to write into; one that is removed takes along what lines name below it. The guard's
    own settings are left out: who writes them is judged apart, and a `senders.txt` that cannot be read
    must stay mendable."""
    out: readers.Calls = []
    settings = resolved(guard_places.setting("areas"))
    for paths, takes in ((written, False), (removed, True)):
        for path in paths:
            if holds_as_written(settings, path):
                continue
            out.append((f"{FILE}{path}", {}))
            if not os.path.isfile(path):
                out.append((f"{FILE}{str(path).rstrip('/')}/", {TAKES_FOLDER: True} if takes else {}))
    return out


def met(lines: list[readers.HandedLine], destination: str, arguments: dict, lists: drive_lists.DriveLists) -> set[int]:
    """readers.lines_met, and for a folder that is taken away every line whose path lies below it."""
    found = readers.lines_met(lines, destination, arguments, lists)
    if arguments.get(TAKES_FOLDER):
        below = destination.casefold()
        found |= {index for index, (_, pattern, _, _) in enumerate(lines)
                  if GLOB.split(pattern, maxsplit=1)[0].casefold().startswith(below)}
    return found


def _rooted_lines(lines: list[readers.HandedLine]) -> list[readers.HandedLine]:
    return [(file, rooted(pattern), conditions, groups) for file, pattern, conditions, groups in lines]


SENDING = readers.Handing("senders.txt", "write or send", "make", _rooted_lines, met)
