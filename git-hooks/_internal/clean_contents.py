"""Which staged contents the word scan found nothing in, kept from one commit to the next. commit_checks.py asks
it, so that a content is read once by every commit that brings it (agent-hooks/claude-code/looked_files.py holds
the results, and its folder for the git hooks).
"""

from __future__ import annotations

import io
import os
import subprocess
from pathlib import Path
from typing import NamedTuple


class Staged(NamedTuple):
    name: str          # the path in the repository
    mode: bytes
    blob: str          # git's id of the staged content
    status: bytes


class CleanContents:
    """Which staged contents the word scan found nothing in, in the version of the scan and the list of now.
    Where nothing can be told of that, it holds none and keeps none: every content is read."""

    def __init__(self) -> None:
        self.looked = None
        try:
            import looked_files
            if folder := looked_files.gate_folder():
                # a replaced object is shown as what replaces it: the id then names another content than the scan's
                replaced = subprocess.run(["git", "for-each-ref", "--count=1", "refs/replace/"], capture_output=True,
                                          check=True).stdout
                if not replaced:
                    if table := os.environ.get("ANON_WORDS_FILE") or looked_files.list_of(Path.cwd(), timeout_s=None):
                        self.table = str(table)
                        self.looked = looked_files.LookedFiles.of_words(self.table, None, folder)
        except Exception:  # noqa: BLE001 — a kept result only saves a read
            self.looked = None

    def _key(self, change: Staged) -> str:
        return self.looked.key(os.path.basename(change.name), change.blob)

    def holds(self, change: Staged) -> bool:
        return self.looked is not None and self.looked.found_nothing(self._key(change))

    def add(self, read: list[tuple[Staged, bytes]]) -> None:
        """Keep that nothing was found in these, each given with the bytes the scan read."""
        if self.looked is None:
            return
        import looked_files
        self.looked.keep({self._key(change): None for change, content in read
                          if looked_files.blob_id(io.BytesIO(content), len(content)) == change.blob})
