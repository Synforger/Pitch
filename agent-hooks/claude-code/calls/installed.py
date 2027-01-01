"""Whether a file too large to read is a package's file as its installer left it.

python_imports.py asks this of a file it cannot read: a text over texts.MAX_BYTES under a `site-packages` folder,
which a `*.dist-info/RECORD` of that folder lists with the sha256 of what it holds now. A RECORD is an ordinary file,
so this does not prove who wrote the file: one rewritten together with its row, or a folder of that name made by
hand with both, passes.
"""

from __future__ import annotations

import functools
from pathlib import Path

from calls import texts

#: The folder an installer puts packages in.
PACKAGES = "site-packages"


@functools.lru_cache(maxsize=None)
def as_installed(path: Path) -> tuple[Path, str] | None:
    """(the `site-packages` folder of `path`, what the file holds) when it is a text over texts.MAX_BYTES that a RECORD
    of that folder lists as it is, else None. `path` is written with its links followed: a link in a package that leads
    to a file elsewhere is that file, and no file of the package."""
    folder = next((parent for parent in path.parents if parent.name == PACKAGES), None)
    if folder is None:
        return None
    import base64
    import csv
    import hashlib

    try:
        if path.stat().st_size <= texts.MAX_BYTES:
            return None
        data = path.read_bytes()
        if b"\0" in data[:texts.SNIFF_BYTES]:
            return None
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        row = [path.relative_to(folder).as_posix(), f"sha256={digest}"]
        for record in sorted(folder.glob("*.dist-info/RECORD")):
            with record.open(newline="", encoding="utf-8") as rows:
                if any(each[:2] == row for each in csv.reader(rows)):
                    return folder, data.decode("utf-8", "replace")
    except (OSError, UnicodeError, csv.Error):
        return None
    return None
