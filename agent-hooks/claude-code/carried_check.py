"""Whether the files a `tabs` send carries may go without waiting for the looks of its own session.

Called for after_settle.py before a call that sends. A look takes all its call changed, which may be thousands of
files the send does not carry, and what the send has to know is only what those looks would find in the files it does
carry. So those are checked here and now, by the checks a look makes (hand_after.finds_nothing), and where none of
them holds a file for anything the sheets are not waited for: they stay, and what they find is told after. Anything
short of that leaves the call to wait: a line that is not plainly a send of files by their own names, a sheet whose
call ran with other settings, a file listed as left outside, a file that changes while it is checked, a check that
does not reach the end or does not run.

A file may still be written between this check and the send, as between the check of what is sent and the send: the
sheets stay, and a look at the call that wrote it finds it.
"""
from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import after_queue

#: The words of `tabs` that send what the files they name hold. `tabs deck` takes files by forms of its own, which are
#: not read here.
SENDS = frozenset({"send", "report", "new"})


def passes(files: list[Path], session: str, sheets: list[dict], *, cwd: str,
           told: Callable[[], tuple[list[list[str]] | None, list[Path]]], marks: Callable[[], set[str]],
           deadline: float) -> bool:
    """Whether a send of `files` need not wait for `sheets`, the waiting sheets of the session that may list one of
    them. `told` gives the words of each command of the line (None where they may not tell all) and the paths the line
    writes; `marks` the areas the session has read by now; `deadline` is of `time.monotonic()`."""
    try:
        files = [path for path in files if str(path) != os.devnull]     # `2>/dev/null` carries nothing
        if not files or not _plain_send(files, cwd, *told()):
            return False
        settings = after_queue.key(after_queue.environment())
        if any(after_queue.key(sheet["env"]) != settings for sheet in sheets):
            return False
        import hand_after   # loaded where they are used: most calls wait for no look
        import left_outside
        if any(left_outside.entry(path) is not None for path in files):
            return False
        stamps = [_stamp(path) for path in files]
        # each look judges with the areas read up to its own call, the send with those read by now
        read = {frozenset(marks())} | {frozenset(sheet["marks"]) | frozenset(sheet["hand"]["marks"])
                                       for sheet in sheets}
        if not all(hand_after.finds_nothing(files, session, set(each), deadline) for each in read):
            return False
        return stamps == [_stamp(path) for path in files]
    except Exception:  # noqa: BLE001 -- a check that does not run leaves the call to wait
        return False


def _plain_send(files: list[Path], cwd: str, commands: list[list[str]] | None, written: list[Path]) -> bool:
    """Whether the line writes no file and runs no git, its `tabs` commands are sends, and each of `files` is a plain
    file a send names by its own path: no link on the way, no folder."""
    if commands is None or any(str(path) != os.devnull for path in written):
        return False
    folder, spelled = cwd, set()
    for words in commands:
        if words[0] == "cd":
            if len(words) != 2:
                return False
            folder = os.path.join(folder, os.path.expanduser(words[1]))
        elif words[0] == "git" or words[0] == "tabs" and (len(words) < 2 or words[1] not in SENDS):
            return False
        elif words[0] == "tabs":
            for word in words[2:]:
                path = os.path.abspath(os.path.join(folder, os.path.expanduser(word.removeprefix("@"))))
                if os.path.isfile(path) and os.path.realpath(path) == path:
                    spelled.add(path)
    return all(str(path) in spelled for path in files)


def _stamp(path: Path) -> tuple[int, int, int, int]:
    """What changes when the file does."""
    held = path.stat()
    return held.st_ino, held.st_size, held.st_mtime_ns, held.st_ctime_ns
