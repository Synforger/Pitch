"""The folder where a count keeps the judgements of each conversation, so that a later run reads them again.

Used by `new_stops.py` and new_stops_replay.py. One file holds the judgements of one version on one conversation, named
by the hash of what they depend on (new_stops_keys.py). It holds verdict words and kinds of reason only, never a
command, a path or a reason. Only the owner reads the folder; a file written longer ago than `KEPT_DAYS` is removed.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import guard_places  # noqa: E402

#: How long a kept file lasts.
KEPT_DAYS = 14
SECONDS_PER_DAY = 86400
PRIVATE_MODE = 0o700
KEPT_SUFFIX = ".json"
#: A file being written; one a killed run left is never read.
PART_SUFFIX = ".part"
#: The names this module writes: nothing else in the folder is removed.
OWN_NAME = re.compile(rf"[0-9a-f]{{64}}{re.escape(KEPT_SUFFIX)}|.*{re.escape(PART_SUFFIX)}")


def store_folder() -> Path:
    """Where the judgements of this machine are kept."""
    root = guard_places.platform_root()
    return Path.home() / ".cache/guard-new-stops" if root is None else root / "cache/guard/new-stops"


def prepare(folder: Path) -> None:
    """Make the folder, readable by the owner alone, and remove what was written longer ago than `KEPT_DAYS`."""
    folder.mkdir(mode=PRIVATE_MODE, parents=True, exist_ok=True)
    folder.chmod(PRIVATE_MODE)
    oldest = time.time() - KEPT_DAYS * SECONDS_PER_DAY
    for path in folder.iterdir():
        try:
            if OWN_NAME.fullmatch(path.name) and path.stat().st_mtime < oldest:
                path.unlink()
        except FileNotFoundError:
            continue    # another run removed it


def load(folder: Path, key: str, call_count: int) -> list[tuple[str, str]] | None:
    """The (verdict, kind) of each call kept under the key, or None when none is kept whole for that many calls."""
    try:
        kept = json.loads((folder / f"{key}{KEPT_SUFFIX}").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(kept, list) or len(kept) != call_count:
        return None
    if not all(isinstance(row, list) and len(row) == 2 and all(isinstance(word, str) for word in row) for row in kept):
        return None
    return [(verdict, kind) for verdict, kind in kept]


def save(folder: Path, key: str, judgements: list[tuple[str, str]]) -> None:
    """Keep the judgements under the key, whole or not at all."""
    handle, part = tempfile.mkstemp(dir=folder, suffix=PART_SUFFIX)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump([list(row) for row in judgements], stream)
        os.replace(part, folder / f"{key}{KEPT_SUFFIX}")
    finally:
        Path(part).unlink(missing_ok=True)
