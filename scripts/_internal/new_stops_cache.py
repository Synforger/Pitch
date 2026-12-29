"""A copy of the tables of private documents for each version of a count that swaps a setting they are made with.

Used by new_stops_settings.py and after_notices.py. The scan of private documents makes its tables again when such a
setting is newer than they are, and keeps them in its cache. Each version judges from its own clone of the cache: the tables of the trial
never reach the cache of the machine, nor the other version. Only the one line of each exported tree that says where the
cache is is changed: where the guard knows the cache of the machine by, to keep it from writes, stays as it is.
"""
from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402
import new_stops_clone  # noqa: E402
import new_stops_replay  # noqa: E402
import new_stops_versions  # noqa: E402

#: The scan of private documents of a version, and the one line of it the count changes.
SCAN_FILE = Path("scanners/corpus/corpus-scan.py")
CACHE_LINE = "CACHE = guard_places.corpus_folder()"
#: What brings a copy up to date before anything is judged, in this order: the areas' tables are made less the public
#: one. Left to the judging, a build outlasts the wait of a call, and the call is refused for it.
WARM_UPS = ("--refresh-public", "--walk")
#: How long a process of the trial is given to end when asked, before it is killed; and how often it is looked for.
END_WAIT_S = 5.0
END_POLL_S = 0.1


class CacheError(Exception):
    """A copy of the cache that cannot be made or brought up to date; the message says why."""


def make_copy(copy: Path) -> None:
    """Clone the cache of the machine into `copy`; an empty folder when the machine has none."""
    real = guard_places.corpus_folder()
    if not real.is_dir():
        copy.mkdir()
        return
    try:
        new_stops_clone.clone_tree(real, copy)
    except new_stops_clone.CloneError as error:
        raise CacheError(f"the tables of private documents cannot be copied as clones ({error}), and they are not "
                         "copied whole: nothing is counted") from None


def bring_up_to_date(tree: Path, environment: dict[str, str] | None = None) -> None:
    """Make the tables of the copy a version reads fit the settings it reads, run in `environment` (else the one a
    conversation is judged in)."""
    for flag in WARM_UPS:
        done = subprocess.run([sys.executable, str(tree / SCAN_FILE), flag], stdin=subprocess.DEVNULL,
                              capture_output=True,
                              env=environment or new_stops_replay.trial_environment(None))
        if done.returncode != 0:
            raise CacheError(f"the tables of a copy could not be brought up to date ({flag} ended with "
                             f"{done.returncode}): nothing is counted")


def processes_under(folders: list[str]) -> list[int]:
    """The processes whose command line names a path in one of the folders (each given with its closing separator)."""
    listing = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,args="], capture_output=True, text=True, errors="replace",
                             check=True).stdout
    found = []
    for line in listing.splitlines():
        number, _, command = line.strip().partition(" ")
        if number.isdigit() and int(number) != os.getpid() and any(folder in command for folder in folders):
            found.append(int(number))
    return found


def end_processes_under(trees: list[Path]) -> None:
    """End what still runs from the exported trees: the scan starts walks of its own that outlive the call, and one
    left running would write the copy again after it is removed. The trees are folders of this run alone."""
    folders = sorted({f"{path}{os.sep}" for tree in trees for path in (tree, tree.resolve())})
    deadline = time.monotonic() + END_WAIT_S
    while running := processes_under(folders):
        number = signal.SIGTERM if time.monotonic() < deadline else signal.SIGKILL
        for process in running:
            with contextlib.suppress(ProcessLookupError):
                group = os.getpgid(process)
                # A walk started apart leads a group of its own, with what it runs to read a document.
                if group != os.getpgrp():
                    os.killpg(group, number)
                else:
                    os.kill(process, number)
        time.sleep(END_POLL_S)


@contextmanager
def copied_caches(trees: list[Path], private: Path) -> Iterator[None]:
    """While the block runs, the version in each tree reads and writes its own copy of the cache, under `private`."""
    copies = [private / f"cache-{number}" for number in range(len(trees))]
    # Every line is found before anything is copied or run.
    for tree, copy in zip(trees, copies):
        new_stops_versions.replace_line(tree, SCAN_FILE, CACHE_LINE, f"CACHE = Path({str(copy)!r})")
    try:
        print("new-stops: copying the tables of private documents for each version and bringing them up to date",
              file=sys.stderr)
        for tree, copy in zip(trees, copies):
            make_copy(copy)
            bring_up_to_date(tree)
        yield
    finally:
        end_processes_under(trees)
