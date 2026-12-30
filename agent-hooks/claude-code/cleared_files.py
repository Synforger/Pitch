"""The files `scripts/hand-over.sh` looked through to the end and placed, so that the check after a
call (handed.py) does not judge them again under its own limits. One record for each file, in the
folder of the guard's marks: the path, the print of its content and when. A record holds only while
the content is the one that was looked through."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import guard_places

READ_BYTES = 1 << 20


def add(path: Path, fingerprint: str) -> None:
    """Keep that the file at `path`, holding `fingerprint` (fingerprint_of), may be handed on."""
    record = _record_of(path)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"path": str(path), "fingerprint": fingerprint, "at": int(time.time())}) + "\n")


def matches(path: Path) -> bool:
    """Whether the file at `path` is, byte for byte, one that was placed there."""
    try:
        kept = json.loads(_record_of(path).read_text())
        return kept["path"] == str(path) and kept["fingerprint"] == fingerprint_of(path)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def fingerprint_of(path: Path) -> str:
    found = hashlib.sha256()
    with path.open("rb") as stream:
        while piece := stream.read(READ_BYTES):
            found.update(piece)
    return found.hexdigest()


def _record_of(path: Path) -> Path:
    return guard_places.marks_folder() / "handed/cleared" / hashlib.sha256(str(path).encode()).hexdigest()[:24]
