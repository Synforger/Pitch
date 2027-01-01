"""Write a file of what the guard keeps whole, readable by its owner alone.

Apart from after_queue.py, which writes its sheets with it: a file that only keeps a record (area_marks.py) would bring
in, by importing it from there, the workers after_queue.py starts, and the guard reads all of that wherever a command
runs such a file.
"""

from __future__ import annotations

import os
from pathlib import Path


def write(path: Path, text: str) -> None:
    """Put a file in place whole, readable by its owner alone. Raises OSError."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    scratch = path.with_name(f".{path.name}.{os.getpid()}")
    opened = os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(opened, "w", encoding="utf-8", errors="surrogateescape") as out:
        out.write(text)
    os.replace(scratch, path)
