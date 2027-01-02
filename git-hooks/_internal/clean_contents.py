"""Which contents of a commit (staged files, the message) the word scan found nothing in, kept from one commit
to the next. commit_checks.py and message_checks.py ask it, so that a content is read once by every commit that
brings it (agent-hooks/claude-code/looked_files.py holds the results, and its folder for the git hooks).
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
    """Which contents the word scan found nothing in, in the version of the scan and the list of now.
    Where nothing can be told of that, it holds none and keeps none: every content is read."""

    @staticmethod
    def ask_replaced() -> subprocess.Popen:
        """Put to git whether any object of the repository is replaced, for a caller with other work to do while
        git answers: it hands what this returns to the constructor."""
        return subprocess.Popen(["git", "for-each-ref", "--count=1", "refs/replace/"], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)

    def __init__(self, *, from_index: bool = True, listed: str | None = None,
                 replaced: subprocess.Popen | None = None) -> None:
        """`listed` is the repository's `guard.wordlist` where the caller has read it ("" where it sets none),
        `replaced` what `ask_replaced` gave it where it asked ahead."""
        self.looked = None
        try:
            import looked_files
            if folder := looked_files.gate_folder():
                # a replaced object is shown as what replaces it: the id then names another content than the scan's.
                # What is not from the index is asked of by its own bytes, which nothing replaces
                if not (from_index and self._any_replaced(replaced or self.ask_replaced())):
                    if table := os.environ.get("ANON_WORDS_FILE") or (
                            looked_files.list_of(Path.cwd(), timeout_s=None) if listed is None
                            else looked_files.list_named(listed, Path.cwd())):
                        self.table = str(table)
                        self.looked = looked_files.LookedFiles.of_words(self.table, None, folder)
        except Exception:  # noqa: BLE001 — a kept result only saves a read
            self.looked = None

    @staticmethod
    def _any_replaced(asked: subprocess.Popen) -> bytes:
        """What git answers to `ask_replaced`, empty where nothing is replaced; a git that failed raises."""
        output, complaint = asked.communicate()
        if asked.returncode != 0:
            raise subprocess.CalledProcessError(asked.returncode, asked.args, output, complaint)
        return output

    def unindexed(self, path: str, content: bytes) -> Staged:
        """A file that is in no index, such as a commit's message, as `holds` and `add` take it: under the id git
        would give its content."""
        if self.looked is None:     # nothing is asked or kept by it
            return Staged(path, b"", "", b"")
        import looked_files
        return Staged(path, b"", looked_files.blob_id(io.BytesIO(content), len(content)), b"")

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
