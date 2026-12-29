"""Whether a file of an installed Python package still holds what its install wrote, for calls.python_imports.

A file too large for the guard to read is not one an agent wrote for a call where the install that put it there
recorded it (`<name>.dist-info/RECORD` of its `site-packages` folder, a path, a `sha256=` digest and a size a row)
and it still holds those bytes. Such a file is run unread.
"""

from __future__ import annotations

import base64
import csv
import hashlib
from pathlib import Path

SITE_PACKAGES = "site-packages"
RECORDS = "*.dist-info/RECORD"


def is_as_installed(path: Path) -> bool:
    """Whether a RECORD of the `site-packages` folder that holds `path` lists it with the sha256 of what it holds now.
    False where the folder, the record or the row is not there, or any of them cannot be read."""
    site = next((folder for folder in path.parents if folder.name == SITE_PACKAGES), None)
    if site is None:
        return False
    listed = path.relative_to(site).as_posix()
    digest = None
    for record in site.glob(RECORDS):
        try:
            text = record.read_text(encoding="utf-8")
            if listed not in text:
                continue
            for row in csv.reader(text.splitlines()):
                if len(row) >= 2 and row[0] == listed and row[1].startswith("sha256="):
                    digest = digest or _digest(path)
                    if row[1] == digest:
                        return True
        except (OSError, UnicodeDecodeError, csv.Error):
            continue
    return False


def _digest(path: Path) -> str:
    """The digest of the file as a RECORD spells it."""
    held = hashlib.sha256(path.read_bytes()).digest()
    return f"sha256={base64.urlsafe_b64encode(held).decode('ascii').rstrip('=')}"
