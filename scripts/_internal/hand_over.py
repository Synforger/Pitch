"""Look through a file or folder to the end, whatever its size, and place it in a folder a `copies`
line of destinations.txt holds. The entry of `scripts/hand-over.sh`.

In an agent's session it first asks the entry guard whether the session may write there
(`area-guard.py may-write`): the hook reads the command, not where its words go.

What is placed is a copy taken first and looked through where no line holds it, then renamed into the
folder, so that the folder never holds a part of it, nor anything that was not looked through. The
placed files are recorded (cleared_files.py), so that the check after a call leaves them be.

Exit status: 0 placed; 1 not placed, for what it holds or a change to it meanwhile; 2 it could not be
judged, or was not asked for as it can be done; 130 interrupted."""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "_common"))
sys.path.insert(0, str(ROOT / "agent-hooks/claude-code"))
import cleared_files  # noqa: E402
import handed_gate  # noqa: E402
import outgoing  # noqa: E402
from path_forms import resolved  # noqa: E402

SEND_SCAN = ROOT / "scanners/destinations/send-scan.py"
ENTRY_GUARD = ROOT / "agent-hooks/claude-code/area-guard.py"
# The id of the agent's session a command runs in, as Claude Code hands it to the command.
SESSION_VARIABLE = "CLAUDE_CODE_SESSION_ID"
MAY_WRITE_TIMEOUT_S = 120
STAGING_PREFIX = ".hand-over-"
USAGE = "usage: hand-over.sh <file or folder> <folder a `copies` line holds>"
INTERRUPTIONS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class NotPlaced(Exception):
    """Why nothing was placed, and the status that says so."""

    def __init__(self, why: str, status: int = 1) -> None:
        super().__init__(why)
        self.status = status


def main(arguments: list[str]) -> int:
    for signum in INTERRUPTIONS:
        signal.signal(signum, _stop)
    if len(arguments) != 2:
        print(USAGE, file=sys.stderr)
        return 2
    source, folder = (resolved(os.path.abspath(os.path.expanduser(word))) for word in arguments)
    judged = outgoing.send_scan_module(SEND_SCAN)
    try:
        looked = hand_over(source, folder, judged)
    except NotPlaced as not_placed:
        print(f"hand-over: not placed: {not_placed}", file=sys.stderr)
        return not_placed.status
    except judged.Broken as broken:
        print(f"hand-over: not placed: {broken}; nothing is handed on until it is fixed", file=sys.stderr)
        return 2
    print(f"hand-over: placed {judged.file_name(folder / source.name)}")
    if looked:
        print("hand-over: only names and part numbers were looked for inside what is no document")
    return 0


def hand_over(source: Path, folder: Path, judged: ModuleType) -> bool:
    """Place `source` in `folder`, or raise NotPlaced. Whether something in it was looked through for
    names and part numbers only."""
    patterns = judged.file_patterns()
    final = folder / source.name
    name = judged.file_name(final)
    if not (source.is_file() or source.is_dir()):
        raise NotPlaced(f"{source} is no file and no folder", 2)
    if not (folder.is_dir() and judged.file_matches(name, patterns) and judged.compares_copies(name)):
        raise NotPlaced(f"{folder} is no folder a `copies` line of destinations.txt holds"
                        f"{judged.wrong_place_hint()}", 2)
    if folder == source or source in folder.parents:
        raise NotPlaced("the folder lies inside what would be placed there", 2)
    if os.path.lexists(final):
        raise NotPlaced(f"{name} is already there, and nothing is written over", 2)
    _ask(final)
    before = _state_of(source)
    with _staging(folder, source.name, judged, patterns) as staging:
        staged = staging / source.name
        _copy(source, staged)
        with handed_gate.HandedGate(judged, outgoing, unlimited=True, names_members=True) as gate:
            unread = gate.add(name, staged, source=source if source.is_file() else None)
            held = [f"{gate.shown(name, _label(name, staged, one.name))}: cannot be scanned ({one.why})"
                    for one in outgoing.held_of(judged, name, staged, final, unread)]
            if held := held + gate.judge():
                raise NotPlaced("\n  ".join(["", *held]))
            looked = bool(gate.looked)
        if _state_of(source) != before:
            raise NotPlaced(f"{source} changed while it was looked through; hand it over again")
        for file in _files(staged):
            cleared_files.add(final / file.relative_to(staged), cleared_files.fingerprint_of(file))
        os.rename(staged, final)
    return looked


def _stop(signum: int, _frame: object) -> None:
    # raised through every `with`, which takes away the copy and takes a mounted image off
    for one in INTERRUPTIONS:
        signal.signal(one, signal.SIG_IGN)
    print(f"hand-over: interrupted by signal {signum}; nothing was placed", file=sys.stderr)
    raise SystemExit(130)


def _label(name: str, staged: Path, unread_name: str) -> str:
    """The gate's label of what outgoing.Unread names: the whole by its path, a file inside by its
    path from it."""
    return name if unread_name == str(staged) else f"{name}/{unread_name}"


def _ask(final: Path) -> None:
    """Refuse what the agent's session may not write. Outside a session there is nothing to ask."""
    if not (session := os.environ.get(SESSION_VARIABLE)):
        return
    answer = subprocess.run([sys.executable, str(ENTRY_GUARD), "may-write", session, str(final)],
                            capture_output=True, text=True, timeout=MAY_WRITE_TIMEOUT_S)
    if answer.returncode != 0:
        raise NotPlaced(answer.stderr.strip() or "the entry guard does not let this session write there")


def _state_of(source: Path) -> dict[str, tuple]:
    """What says whether a file, or anything in a folder, has changed. Refuses a link that leads out
    of the folder: what it leads to would not be looked through, and may be sent along."""
    found = {}
    for path in [source, *source.rglob("*")]:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            leads = resolved(path)
            if leads != source and source not in leads.parents:
                raise NotPlaced(f"{path.relative_to(source)} is a link that leads out of the folder")
        found[str(path)] = (info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return found


@contextlib.contextmanager
def _staging(folder: Path, name: str, judged: ModuleType, patterns: list[str]) -> Iterator[Path]:
    """A folder for the copy, beside `folder` where no `file:` line holds it, gone afterwards."""
    for above in folder.parents:
        if not judged.file_matches(judged.file_name(above / f"{STAGING_PREFIX}x" / name), patterns):
            break
    else:
        raise NotPlaced(f"every folder above {folder} is one a `file:` line holds: there is nowhere to "
                        f"keep the copy while it is looked through", 2)
    with tempfile.TemporaryDirectory(prefix=STAGING_PREFIX, dir=above) as staging:
        if os.stat(staging).st_dev != os.stat(folder).st_dev:
            raise NotPlaced(f"{folder} is on another volume than the folders above it", 2)
        yield Path(staging)


def _copy(source: Path, staged: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, staged, symlinks=True)
    else:
        shutil.copy2(source, staged)


def _files(top: Path) -> Iterator[Path]:
    for path in [top, *top.rglob("*")]:
        if path.is_file() and not path.is_symlink():
            yield path


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
