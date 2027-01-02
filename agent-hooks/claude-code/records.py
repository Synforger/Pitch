"""Conversation records of Claude Code sessions, as places a read reaches: the entry guard
(`area-guard.py`) reads a record as holding what its session read inside (that session's marks).

Claude Code keeps one record per session under each config folder, whatever the folder the
session worked in: `~/.claude*/projects/<folder>/<session id>.jsonl`, with the records of the
session's own subagents under `<session id>/`. A record holds the words of every file its session
read, so reading it is reading inside the areas that session read inside.
"""

from __future__ import annotations

import fnmatch
import functools
import os
import re
import sys
from collections.abc import Iterable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402
from later import later_pattern  # noqa: E402
from path_forms import compared_names, holds, holds_below  # noqa: E402

#: What follows a session's id in the name of its record: the record itself, and the two names Claude Code
#: puts one aside under.
RECORD_NAMES = r"(?:\.jsonl|\.orphaned-[^/]*\.jsonl|\.jsonl\.superseded-[^/]*|/.+)"
RECORD = re.compile(r"\.claude[^/]*/projects/[^/]+/(?P<session>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
                    r"[0-9a-f]{4}-[0-9a-f]{12})" + RECORD_NAMES, re.IGNORECASE)
RECORDS = ".claude*/projects/*/*.jsonl*"
#: Where Claude Code keeps what was typed to it in every session of a config folder: one file, which grows with
#: each thing typed.
INPUT_HISTORY_NAME = "history.jsonl"
INPUT_HISTORY = re.compile(r"\.claude[^/]*/" + re.escape(INPUT_HISTORY_NAME), re.IGNORECASE)
#: The key Claude Code makes as it starts and keeps for that running session, by the number of its process.
SESSION_KEY = re.compile(r"\.claude[^/]*/sessions/[0-9]+\.[0-9a-f]{64}\.key", re.IGNORECASE)
#: The signature Claude Code keeps beside the limits and beside the settings its service handed it, written anew as it
#: asks again: a JWS, which shows who signed and opens nothing.
LIMITS_SIGNATURE = later_pattern(r"\.claude[^/]*/(?:policy-limits|remote-settings)\.json\.signature\.json",
                                 re.IGNORECASE)
JWS = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+", re.ASCII)
LIMITS_SIGNATURE_CHARACTERS = 64 * 1024
#: The records of one config folder. Named step by step, so a `projects` that is a link is followed:
#: several config folders may share one, and `rglob` steps into no link below the folder it starts at.
OF_ONE = "projects/*/*.jsonl*"
#: What the way to a record is spelled with: a config folder, the folder of its records, a record's ending.
CONFIG_OPENING = ".claude"
PROJECTS = "projects"
RECORD_ENDING = "jsonl"
#: How the name of a project's folder, under the folder of records, begins.
PROJECT_OPENING = "-"
#: Where the daily copies lie: under the platform's root, and under the home for a run that has no platform.
COPIES_UNDER_ROOT = "state/guard/record-copies"
COPIES_UNDER_HOME = ".local/state/guard-dispatcher/record-copies"
#: A record, or what lies beside it, below the folder of the copies, at whatever depth its folder put it.
COPIED_RECORD = later_pattern(r"(?:.+/)?(?P<session>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
                           + RECORD_NAMES, re.IGNORECASE)


def record_folders(home: Path) -> list[Path]:
    """The folders of records of the config folders under `home`."""
    return sorted(home.glob(f"{CONFIG_OPENING}*/{PROJECTS}"))


def copies_folder(home: Path) -> Path:
    """Where a run of `home` keeps the copies of the records."""
    root = guard_places.platform_root()
    return home / COPIES_UNDER_HOME if root is None else root / COPIES_UNDER_ROOT


def _copies_folders(homes: Iterable[Path]) -> tuple[Path, ...]:
    """Every folder copies may lie in, as spelled and as its links lead: a patrol with no platform root
    writes under the home, and a session with one must still know those copies."""
    return _followed(*(folder for home in homes for folder in (copies_folder(home), home / COPIES_UNDER_HOME)))


@functools.lru_cache(maxsize=None)
def _followed(*folders: Path) -> tuple[Path, ...]:
    """The folders and where their links lead. Kept: a walk asks once per file it meets."""
    return tuple(sorted({*folders, *(Path(os.path.realpath(folder)) for folder in folders)}))


def _below(path: Path, folder: Path) -> tuple[str, ...] | None:
    """The parts of `path` below `folder` (none for the folder itself), in any case it is spelled, or None."""
    head = [part.casefold() for part in path.parts[:len(folder.parts)]]
    return path.parts[len(folder.parts):] if head == [part.casefold() for part in folder.parts] else None


def in_copies(path: Path, homes: Iterable[Path]) -> bool:
    """Whether `path` is a folder of copies or lies in one."""
    return any(_below(path, folder) is not None for folder in _copies_folders(homes))


def holds_copies(path: Path, homes: Iterable[Path]) -> bool:
    """Whether a folder of copies that is there lies below `path`: before the first copy there is nothing to
    take away with a folder above its place."""
    return any(_below(folder, path) and folder.is_dir() for folder in _copies_folders(homes))


def folders_spelled(pieces: Iterable[str], home: Path) -> list[Path]:
    """The folders of records that code spells the way to in pieces: that of each config folder under the
    home a piece names, by itself or as a pattern, when pieces name `projects` and a record's ending too.
    With any of the three missing the pieces are taken for something else: a repository's own
    `.claude/skills` beside its `projects` is no way to a record. Where pieces name projects' folders
    that are there, the way goes on to those alone."""
    pieces = set(pieces)
    configs = [piece for piece in pieces if piece.startswith(CONFIG_OPENING)]
    if not configs or PROJECTS not in pieces or not any(piece.endswith(RECORD_ENDING) for piece in pieces):
        return []
    projects = [piece for piece in pieces if piece.startswith(PROJECT_OPENING)]
    found: list[Path] = []
    for config in home.glob(f"{CONFIG_OPENING}*"):
        records = config / PROJECTS
        if not (records.is_dir() and any(fnmatch.fnmatchcase(config.name, piece) for piece in configs)):
            continue
        named = [folder for folder in records.iterdir()
                 if folder.is_dir() and any(fnmatch.fnmatchcase(folder.name, piece) for piece in projects)]
        found += named or [records]
    return sorted(found)


def session_of(path: Path, homes: Iterable[Path]) -> str | None:
    """The session whose record `path` is (or lies inside: its subagents' records), or a copy of one, or None."""
    homes = list(homes)
    for folder in _copies_folders(homes):
        if (parts := _below(path, folder)) and (found := COPIED_RECORD.fullmatch("/".join(parts))):
            return found["session"].lower()
    for home in homes:
        if holds_below(home, path) and (found := RECORD.fullmatch("/".join(path.parts[len(home.parts):]))):
            return found["session"].lower()
    return None


def is_own_record(path: Path, homes: Iterable[Path]) -> bool:
    """Whether `path` is a record Claude Code keeps of a session or of a subagent of one: the entry guard lets no call
    write there, and one file grows with every step of its session."""
    return path.suffix.lower() == f".{RECORD_ENDING}" and any(
        home in path.parents and RECORD.fullmatch(path.relative_to(home).as_posix()) for home in homes)


def is_input_history(path: Path, homes: Iterable[Path], *, as_written: bool = False) -> bool:
    """Whether `path` is the history Claude Code keeps of what was typed to it: the entry guard lets no call write
    there either. The home is compared in whatever case it is spelled, `as_written` letter for letter: for a yes
    that does not refuse."""
    return any((home in path.parents if as_written else holds_below(home, path))
               and INPUT_HISTORY.fullmatch("/".join(path.parts[len(home.parts):])) for home in homes)


def is_session_key(path: Path, homes: Iterable[Path]) -> bool:
    """Whether `path` is the key Claude Code keeps for a session that runs: every session has one of its own, and the
    session it is of needs it as long as it runs."""
    return any(home in path.parents and SESSION_KEY.fullmatch(path.relative_to(home).as_posix()) for home in homes)


def is_limits_signature(path: Path, homes: Iterable[Path]) -> bool:
    """Whether `path` is the signature Claude Code keeps of the limits or the settings it was handed, and holds that
    alone: a call may write under this name too, so a file that says anything else is none."""
    if not any(home in path.parents and LIMITS_SIGNATURE.fullmatch(path.relative_to(home).as_posix()) for home in homes):
        return False
    import json     # loaded where it is used: most calls find no such file
    try:
        with open(path, encoding="utf-8") as file:
            text = file.read(LIMITS_SIGNATURE_CHARACTERS + 1)
        # the fields of an object as they stand: a dict keeps the last alone of two of one name
        fields = json.loads(text, object_pairs_hook=tuple)
    except (OSError, ValueError, RecursionError):
        return False
    if len(text) > LIMITS_SIGNATURE_CHARACTERS or not isinstance(fields, tuple) \
            or sorted(name for name, _ in fields) != ["jws", "receivedAt"]:
        return False
    held = dict(fields)
    return type(held["receivedAt"]) is int and isinstance(held["jws"], str) and JWS.fullmatch(held["jws"]) is not None


def may_be_input_history(place: Path, homes: Iterable[Path]) -> bool:
    """Whether a file put at `place`, whose last name may be a pattern (`~/.claude/*`), may be that history."""
    return fnmatch.fnmatchcase(INPUT_HISTORY_NAME, place.name.lower()) \
        and is_input_history(place.with_name(INPUT_HISTORY_NAME), homes)


def sessions_under(folder: Path, homes: Iterable[Path]) -> frozenset[str]:
    """The sessions whose records, or copies of them, lie under `folder`: what a read of every file under it
    reads. A folder is walked once: one call asks of it for its areas and again for what it reads."""
    return _sessions_under(folder, tuple(sorted(homes)))


@functools.lru_cache(maxsize=None)
def _sessions_under(folder: Path, homes: tuple[Path, ...]) -> frozenset[str]:
    found = set()
    for copies in _copies_folders(homes):
        start = folder if _below(folder, copies) is not None else copies if _below(copies, folder) else None
        if start is None:
            continue
        # Matched on the names alone: every day holds every record, so a question per file would add up.
        depth = len(copies.parts)
        found |= {copied["session"].lower() for record in start.rglob("*.jsonl*")
                  if (copied := COPIED_RECORD.fullmatch("/".join(record.parts[depth:])))}
        if inside := session_of(folder, homes):
            found.add(inside)
    for home in homes:
        if holds(folder, home):
            records = home.glob(RECORDS)
        elif holds_below(home, folder) and compared_names(folder)[len(home.parts)].startswith(".claude"):
            records = set(folder.rglob("*.jsonl*")) | set(folder.glob(OF_ONE))
        else:
            continue
        found |= {session for record in records if (session := session_of(record, [home]))}
        if inside := session_of(folder, [home]):
            found.add(inside)
    return frozenset(found)
