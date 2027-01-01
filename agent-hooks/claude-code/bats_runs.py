"""Which folders of bats runs going on now are another conversation's, as the environment of the processes says.

hand_after.py asks it before it tells a session of what only a temporary folder led to: what the tests of another
conversation make in the folder of their run is not this session's writing. A run is another's only where a process
names its folder with another conversation and none with this one or its tab; a process whose environment cannot be
read says nothing. Of what is read, only the values of VARIABLES are kept, and nothing is written anywhere.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

#: The folder of the run a process is part of (bats sets it), its conversation, and the tab of the client it runs for.
RUN_FOLDER, CONVERSATION, TAB = VARIABLES = ("BATS_RUN_TMPDIR", "CLAUDE_CODE_SESSION_ID", "PWA_SID")
#: What bats puts first in the name of the folder it makes for a run. A folder of another name is no run's, whatever a
#: process says: a variable set by hand may name any folder.
RUN_NAME = "bats-run-"
#: One of VARIABLES in a line of `ps -E`, which gives the environment after the words of the command.
IN_A_LINE = re.compile(rf"(?:^| )({'|'.join(VARIABLES)})=(\S*)")
#: `ps` over the whole machine measured 0.1 to 0.24 s at a load of 60: ten times that.
PS_LIMIT_S = 2.5


def of_others(conversation: str) -> set[Path]:
    """The run folders, as their links lead, that only other conversations than `conversation` have a process in."""
    return sorted_out(_environments(), conversation, os.environ.get(TAB), os.environ.get(RUN_FOLDER))


def sorted_out(processes: Iterable[Mapping[str, str]], conversation: str, tab: str | None,
               own_run: str | None) -> set[Path]:
    """`of_others` of the `processes` given, each as the values of VARIABLES it has. `own_run` is the run the one who
    asks is part of, which is not another's; a run below one of this conversation's is this conversation's."""
    mine: set[Path] = set()
    others: set[Path] = set()
    for named in processes:
        if not (folder := named.get(RUN_FOLDER)):
            continue
        if named.get(CONVERSATION) == conversation or tab and named.get(TAB) == tab:
            mine.add(_as_led(folder))
        elif named.get(CONVERSATION):
            others.add(_as_led(folder))
    if own_run:
        others.discard(_as_led(own_run))
    return {folder for folder in others
            if folder.name.startswith(RUN_NAME) and not any(folder.is_relative_to(own) for own in mine)}


def _as_led(folder: str) -> Path:
    return Path(os.path.realpath(folder))


def _environments() -> Iterator[dict[str, str]]:
    """The values of VARIABLES of each process whose environment this user can read: from /proc where there is one,
    else from `ps -E` (macOS, which shows none of the programs of the system)."""
    if os.path.isdir("/proc/self"):
        for environ in Path("/proc").glob("[0-9]*/environ"):
            try:
                pairs = environ.read_bytes().decode("utf-8", "surrogateescape").split("\0")
            except OSError:
                continue
            yield {name: value for name, _, value in (pair.partition("=") for pair in pairs) if name in VARIABLES}
        return
    try:
        listed = subprocess.run(["/bin/ps", "-axEwwo", "command="], capture_output=True, text=True, errors="replace",
                                timeout=PS_LIMIT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return
    for line in listed.stdout.splitlines():
        # the last of a name is the one of the environment, behind whatever the command's words spell
        yield dict(IN_A_LINE.findall(line))
