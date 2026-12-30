"""Which folders the check after a call walks for the files left for the operator (handed.py).

A `file:` line of destinations.txt may name one folder (`file:~/out/*`) or a folder of one name wherever it
stands below another (`file:~/org/*handout/*`). For the second kind, only a walk of everything below the
fixed part tells where those folders are, and a walk after every call of every session costs what the whole
tree costs. So the folders such lines name are kept in a list (`<marks folder>/handed/folders.json`), and the
check after a call walks those alone.

The list is made by a look through the tree for folders alone. A look that took no longer than CHEAP_S is
made again at every call, so a small tree is always read as it stands. A longer one runs on its own in the
background (`handed_folders.py`), one at a time, once LOOK_EVERY_S has passed or when a call names such a
folder in a form that cannot be read. A word that only looks like such a folder (`grep handout`) cannot be told from one,
so the looks calls ask for stand apart by RESTS times what the last one took, and one asked for sooner is made then. A
folder a call names in full is on the list at once.

A folder a look finds for the first time was made after the last look began, so its files are told by that
time, not by the call's. Until a look has found it, what a program put in a folder no call named is not told.

The list is one file for every session, and the calls and looks of several run at once, so each writes what it has
to say beside what the others wrote since it read the list.

This file only decides where to look: what is a file left for the operator is send-scan.py's to say.
"""

from __future__ import annotations

import fnmatch
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402
import kept_lists  # noqa: E402
from path_forms import resolved  # noqa: E402

SEND_SCAN = Path(__file__).resolve().parents[2] / "scanners/destinations/send-scan.py"
KEPT = guard_places.marks_folder() / "handed/folders.json"
RUNNING = KEPT.with_name("folders.running")
ASKED = KEPT.with_name("folders.asked")     # touched by a call that named a folder it does not show
FILE = "file:"
GLOB = re.compile(r"[*?\[]")
# A look this short is made at every call. The variables set the bounds for the tests.
CHEAP_S = float(os.environ.get("GUARD_FOLDERS_CHEAP_S", "0.1"))
LOOK_EVERY_S = 6 * 3600.0
# How many times the seconds of the last look pass before a call's words start another: a look a call asks for takes at
# most a twentieth of the machine's time. The variable sets it for the tests.
RESTS = float(os.environ.get("GUARD_FOLDERS_RESTS", "20"))
# A look still marked as running after this long was cut off with the machine.
LOOK_LOST_S = 1800.0
# How many names in one call are asked of the disk; a call that holds more has a look started.
NAMES_AT_MOST = 2000
# What ends a path written in a command or in code.
PATH_ENDS = r"\s'\"`=:;|&<>(),"


@dataclass
class Kept:
    """The list as the looks and the calls left it. Until a first look has finished it holds what calls named, with
    `began` and `took` 0, and is looked for as no list is."""

    patterns: list[str]
    began: float = 0.0          # when that look began
    took: float = 0.0
    folders: dict[str, float | None] = field(default_factory=dict)
    # each folder, and since when its files are still to be told (None: since the call)

    @classmethod
    def load(cls, patterns: list[str]) -> Kept | None:
        """The list made for these patterns, or None."""
        try:
            kept = cls(**json.loads(KEPT.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return None
        return kept if kept.patterns == patterns else None

    def save_look(self, found: list[str], before: Kept | None) -> None:
        """List the folders a look found, `before` being the list it began with, and keep this list."""
        read = before.folders if before else {}
        since = before.began or None if before else None        # None too when no look had finished before
        self.folders = {folder: read.get(folder, since) for folder in found}
        try:
            KEPT.parent.mkdir(parents=True, exist_ok=True)
            with kept_lists.locked(KEPT):
                if now := Kept.load(self.patterns):
                    # what was told since the look began stays told, and a folder put on the list since then is not
                    # the look's to drop, as long as it is there
                    self.folders = {folder: now.folders.get(folder, own) for folder, own in self.folders.items()}
                    self.folders |= {folder: own for folder, own in now.folders.items()
                                     if folder not in read and os.path.isdir(folder)}
                kept_lists.save(KEPT, self.__dict__)
        except OSError:
            return

    def save_call(self, named: list[str]) -> None:
        """Put the folders a call named on the list, and take what it read as still to be told as told. `self` is
        the list as the call read it: what was written since stays."""
        try:
            KEPT.parent.mkdir(parents=True, exist_ok=True)
            with kept_lists.locked(KEPT):
                now = Kept.load(self.patterns) or self
                now.folders = {folder: None if self.folders.get(folder) == own else own
                               for folder, own in now.folders.items()}
                for folder in named:
                    now.folders.setdefault(folder, None)
                kept_lists.save(KEPT, now.__dict__)
        except OSError:
            return


def folder_part(pattern: str) -> str:
    """The folder a pattern's files lie in, as written: `~/org/*handout` of `file:~/org/*handout/*`."""
    return os.path.dirname(pattern[len(FILE):])


def is_wide(pattern: str) -> bool:
    return bool(GLOB.search(folder_part(pattern)))


def fixed_folder(pattern: str) -> Path:
    """The folder a pattern reaches into: its path up to the first wildcard."""
    fixed = GLOB.split(os.path.expanduser(pattern[len(FILE):]), maxsplit=1)[0]
    # `~/handout/*` reaches into ~/handout, `~/handout/report-*` too, and a pattern with no
    # wildcard names one file, in its folder
    return Path(fixed if fixed.endswith("/") else os.path.dirname(fixed) or "/")


def places(patterns: list[str], event: dict, name_of: Callable[[Path], str],
           left: Iterable[Path]) -> list[tuple[Path, float | None]]:
    """(folder to walk, since when its files count, or None for since the call) for every `file:` pattern.
    `name_of` spells a path as a pattern does (send-scan.py's file_name). A folder of `left`, which an earlier walk
    did not get to, is walked while a pattern still names it, whether or not it is listed yet."""
    found: dict[Path, float | None] = {resolved(folder): None for pattern in patterns if not is_wide(pattern)
                                       if (folder := fixed_folder(pattern)).is_dir()}
    if not (wide := sorted({pattern for pattern in patterns if is_wide(pattern)})):
        return sorted(found.items())
    kept = Kept.load(wide)
    if kept is None or kept.took <= CHEAP_S:
        # a first look, or one known to be short; past the bound it is left to one of its own
        kept = look(wide, name_of, before=kept, until=time.monotonic() + max(CHEAP_S * 2, 0.0)) or kept
    named, unread = _named(wide, event, name_of)
    if unread:
        _ask()
    if kept is None or _is_due(kept):
        _look_apart()
    kept = kept or Kept(wide)       # before the first look is done, what calls name is all there is to list
    found |= {Path(folder): since for folder, since in kept.folders.items() if os.path.isdir(folder)}
    told_late = any(since is not None for since in kept.folders.values())
    if told_late or not set(map(str, named)) <= set(kept.folders):
        kept.save_call([str(folder) for folder in named])
    wanted = _matcher(wide)
    for folder in [*named, *(folder for folder in left if folder.is_dir() and wanted(name_of(folder)))]:
        found.setdefault(folder, None)
    return sorted(found.items())


def look(patterns: list[str], name_of: Callable[[Path], str], *, before: Kept | None,
         until: float | None) -> Kept | None:
    """Find every folder the wide patterns name and keep the list. None when `until` (of time.monotonic)
    passed first: nothing is kept then."""
    began, started = time.time(), time.monotonic()
    wanted = _matcher(patterns)
    roots = {resolved(folder) for pattern in patterns if (folder := fixed_folder(pattern)).is_dir()}
    waiting = [str(root) for root in roots if not any(other in root.parents for other in roots)]
    folders: list[str] = []
    while waiting:
        if until is not None and time.monotonic() > until:
            return None
        folder = waiting.pop()
        if wanted(name_of(Path(folder))):
            folders.append(folder)      # walked whole after a call, with all that is below it
            continue
        try:
            with os.scandir(folder) as entries:
                waiting += [entry.path for entry in entries
                            if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False)]
        except OSError:
            continue
    kept = Kept(patterns, began, time.monotonic() - started)
    kept.save_look(folders, before)
    return kept


def _matcher(patterns: list[str]) -> Callable[[str], bool]:
    parts = [folder_part(pattern).lower() for pattern in patterns]
    return lambda name: any(fnmatch.fnmatchcase(name[len(FILE):].lower(), part) for part in parts)


def _is_due(kept: Kept) -> bool:
    """Whether it is time for another look: a call asked for one after the last began and that one has been rested
    from, or the last is old."""
    age = time.time() - kept.began
    try:
        asked = ASKED.stat().st_mtime > kept.began
    except OSError:
        asked = False
    return age > LOOK_EVERY_S or (asked and age > kept.took * RESTS)


def _ask() -> None:
    try:
        ASKED.parent.mkdir(parents=True, exist_ok=True)
        ASKED.touch()
    except OSError:
        return


def _named(patterns: list[str], event: dict, name_of: Callable[[Path], str]) -> tuple[list[Path], bool]:
    """(the folders of the patterns the call names in full, whether it names one that cannot be read). Each part of
    each path in the call is held to the name of the folder a pattern ends in, whatever wildcards that name has. A
    name of wildcards alone (`file:~/out/*/*`) fits every word, so there only a folder that is there counts."""
    lasts = {os.path.basename(folder_part(pattern)).lower() for pattern in patterns}
    told = {last for last in lasts if GLOB.sub("", last)}
    wanted = _matcher(patterns)
    found: list[Path] = []
    unread, asked = False, 0
    for written in dict.fromkeys(re.findall(rf"[^{PATH_ENDS}]+", "\n".join(_strings(event.get("tool_input"))))):
        parts = written.split("/")
        for at, part in enumerate(parts, 1):
            if not part or not any(fnmatch.fnmatchcase(part.lower(), last) for last in lasts):
                continue
            asked += 1
            if asked > NAMES_AT_MOST:
                return list(dict.fromkeys(found)), True
            named = "/".join(parts[:at])
            folder = resolved(Path(event.get("cwd") or "/") / os.path.expanduser(named))
            if "$" not in named and folder.is_dir():
                found += [folder] if wanted(name_of(folder)) else []
            elif any(fnmatch.fnmatchcase(part.lower(), last) for last in told):
                unread = True
    return list(dict.fromkeys(found)), unread


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    return [text for item in value for text in _strings(item)] if isinstance(value, list) else []


def _look_apart() -> None:
    """Start a look on its own, unless one is running. The call does not wait for it."""
    try:
        if time.time() - RUNNING.stat().st_mtime < LOOK_LOST_S:
            return
        RUNNING.unlink()
    except OSError:
        pass
    try:
        RUNNING.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(RUNNING, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        subprocess.Popen([sys.executable, __file__], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return


def main() -> int:
    """The look run on its own."""
    try:
        os.nice(19)
        spec = importlib.util.spec_from_file_location("send_scan", SEND_SCAN)
        judged = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(judged)
        if wide := sorted({pattern for pattern in judged.file_patterns() if is_wide(pattern)}):
            look(wide, judged.file_name, before=Kept.load(wide), until=None)
    finally:
        RUNNING.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
