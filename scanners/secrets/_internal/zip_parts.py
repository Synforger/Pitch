"""What a zip holds, as what the key scan reads: its files as they open, and their names and comments. Called by
secret-scan.py for a file, and for a file a commit or a push adds, that starts as a zip does: the bytes of a zip
hold its files compressed, where no key shows.

Nothing is opened here. The zip is read by outgoing.py's zip reading, the one the files handed on are read with, with
its limits, and this takes the part handed_gate.HandedGate takes there. What cannot be read is returned as such: it
is not known to hold no key."""
from __future__ import annotations

import io
import sys
from pathlib import Path
from types import ModuleType
from typing import BinaryIO

ROOT = Path(__file__).resolve().parents[3]
# The bytes a zip that holds a file starts with.
OPENING = b"PK\x03\x04"


def opens_as_zip(head: bytes) -> bool:
    return head.startswith(OPENING)


def opened(source: Path | bytes) -> tuple[list[tuple[str, bytes]], list[tuple[str, str]]]:
    """(what of the zip to look through, as (file in it, its bytes); what of it cannot be read, as (file in it, why)).
    The file is named by its path from the zip, through the zips in it; `""` is the zip itself."""
    for folder in (ROOT / "_common", ROOT / "agent-hooks/claude-code"):
        if str(folder) not in sys.path:
            sys.path.append(str(folder))
    import outgoing   # loaded where it is used: most scans meet no zip
    reading = ZipParts(outgoing)
    reading.read(io.BytesIO(source) if isinstance(source, bytes) else source, "", 0)
    return reading.held, reading.unread


class ZipParts:
    """One zip being read: the gate outgoing.zip_text hands its files and their names to."""

    unlimited = False       # the limits of a check that runs before or after a call

    def __init__(self, readers: ModuleType) -> None:
        self.held: list[tuple[str, bytes]] = []
        self.unread: list[tuple[str, str]] = []
        self._readers = readers
        self._corpus = readers.corpus_module(ROOT / "scanners/destinations/send-scan.py")
        self.zip_label = ""     # the zip being read, by its path from the one scanned
        self._at = ""           # the file of it whose names and comments are being said

    def read(self, source: Path | BinaryIO, label: str, depth: int) -> None:
        """Read the zip `source`, which lies at `label` in the one scanned."""
        import zipfile
        before, self.zip_label = self.zip_label, label
        try:
            if not zipfile.is_zipfile(source):
                self.unread.append((label, self._readers.BROKEN_ZIP))
                return
            _, unread = self._readers.zip_text(source, self._corpus, self, depth=depth)
            self.unread += [(label if one.name == str(source) else _below(label, one.name), one.why) for one in unread]
        except Exception:  # noqa: BLE001 -- whatever stops the reading, the zip counts as unread
            self.unread.append((label, self._readers.NOT_TAKEN_OUT))
        finally:
            self.zip_label = before

    # --- what outgoing.py's zip reading asks -------------------------------------------------------

    def zip_collector(self, label: str) -> ZipParts:
        """The list a zip's reading appends the names and comments in it to: this one."""
        self._at = label
        return self

    def at(self, member: str) -> None:
        """What is appended next is of `member`, a path from the top of the zip being read."""
        self._at = _below(self.zip_label, member)

    def append(self, text: str) -> None:
        self.held.append((self._at, text.encode("utf-8", "replace")))

    def reads_member(self, filename: str, head: bytes, size: int, *, packaged: bool) -> bool:
        """Every file of the zip is taken here as its bytes, but a `.zip`, which the zip reading opens itself, and
        what macOS writes of itself, whose strings it reads."""
        base = filename.rsplit("/", 1)[-1]
        return not (filename.lower().endswith(".zip") or base == ".DS_Store" or base.startswith("._"))

    def member(self, stream: BinaryIO, filename: str, label: str, *, packaged: bool, depth: int) -> None:
        data, label = stream.read(), label.removeprefix("/")
        if not opens_as_zip(data):
            self.held.append((label, data))
        elif depth > self._readers.ZIP_DEPTH:
            self.unread.append((label, f"packed more than {self._readers.ZIP_DEPTH} deep"))
        else:
            at = self._at
            self.read(io.BytesIO(data), label, depth)
            self._at = at


def _below(label: str, name: str) -> str:
    return f"{label}/{name}" if label else name
