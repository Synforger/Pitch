"""The judgement of files handed on under a `copies` line that are not read as one document: programs,
disk images, installers, archives, app bundles and the zips that hold any of them. Used before a copy
(placed_copies.py), after a call (handed.py) and by `scripts/hand-over.sh`.

What handed_contents.py and outgoing.py's zip reading find is taken here: the documents are compared
in full by send-scan.py, the strings of everything else against the names and identifier shapes alone,
and both against the values of keys (scanners/secrets/secret-scan.py, where it is installed): a document
and a settings file whole, the rest of a program only where it has the shape of a key (program_keys.py)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import BinaryIO

import handed_contents

sys.path.append(str(Path(__file__).resolve().parents[2] / "scanners/secrets"))
import program_keys  # noqa: E402

SECRET_SCAN = Path(__file__).resolve().parents[2] / "scanners/secrets/secret-scan.py"
SECRET_SCAN_TIMEOUT_S = 120
CHUNK_BYTES = 4 << 20
# What a chunk shares with the next, so that no name is cut in two.
OVERLAP_BYTES = 4096
# The programs and packed files looked through before a copy and after a call: about 20 s at the
# 29 MB/s measured (7 GB in 244 s), and as much again where keys are looked for. hand-over has no limit.
PACKED_BYTES = 512 << 20
# The text of one comparison with the documents (about 4s a MB, stopped at 120s), and of one look for keys.
TEXT_BATCH_BYTES = 4 << 20
KEY_BATCH_BYTES = 8 << 20
# How many files with a hit a refusal names; it counts the rest.
SHOWN_FILES = 5
BOUNDED_DEPTH = 2
UNBOUNDED_DEPTH = 16


class _Full(BaseException):
    """More than a hook looks through. Not an Exception: the reading of one file catches those."""


class HandedGate:
    """Reads files handed on and says why they may not be."""

    def __init__(self, judged: ModuleType, readers: object, *, unlimited: bool = False,
                 names_members: bool = False, every_name: bool = False) -> None:
        """`judged` is send-scan.py and `readers` outgoing.py (or what it names of itself for
        placed_copies.py). `unlimited` reads to the end, whatever the size. With `names_members` a
        refusal names the file inside, unless its own name carries what may not be handed on. With
        `every_name` no file refused is left to a count: for the look after a call, which tells a file once."""
        self._every_name = every_name
        self.unlimited = unlimited
        self.depth_limit = UNBOUNDED_DEPTH if unlimited else BOUNDED_DEPTH
        self._judged = judged
        self._readers = readers
        self._corpus = judged.corpus_module()
        self._names_members = names_members
        self._scratch = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None)
        self._keys = _Keys(Path(self._scratch.name))
        self._name = ""
        self._path = Path()
        self._source: Path | None = None
        self._member = ""
        self._unread: list = []
        self._looked_size = 0
        self._texts: dict[tuple[str, str], list[str]] = {}
        self._text_size = 0
        self._sources: dict[str, Path] = {}
        self._found: dict[tuple[str, str], set[str]] = {}
        self._written: list[tuple[str, str, str]] = []
        self._refusals: list[str] = []
        self._looked: dict[str, None] = {}
        self._scans: dict[str, object] = {}
        self._shown_keys: set[tuple[str, bytes]] = set()

    def __enter__(self) -> HandedGate:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._scratch.cleanup()

    @property
    def looked(self) -> list[str]:
        """The destinations of the files whose inside was looked at for names and part numbers only."""
        return list(self._looked)

    def add(self, name: str, path: Path, *, source: Path | None = None, in_app: bool | None = None,
            follow: bool = True) -> list:
        """Read the file at `path`, handed on as `name` (`source`: the file a copy takes it from; `in_app`:
        whether it lies in an app bundle where it is handed on, None where that is where it lies now). A link is read for the path written in it,
        and with `follow` for the file it leads to: a caller that judges that file as itself passes False.
        What could not be read is returned (outgoing.Unread)."""
        self._name, self._path, self._source, self._unread = name, path, source, []
        try:
            packaged = handed_contents.bundled(path) if in_app is None else in_app
            handed_contents.read(path, name, self, packaged=packaged, follow=follow)
        except _Full:
            self._unread = [self._readers.Unread(str(path), f"more than {PACKED_BYTES >> 20} MB of programs "
                                                 "and packed files to look through", False, over="file")]
        return self._unread

    def judge(self) -> list[str]:
        """Why what was read may not be handed on; nothing when it may."""
        self._judge_texts()
        hits = list(dict.fromkeys(
            f"not sent to {self.shown(name, label)}: it carries {' and '.join(sorted(kinds))} of a boundary other "
            f"than the one it is handed to, inside it" for (name, label), kinds in self._found.items() if kinds))
        if hits:
            if len(hits) > SHOWN_FILES and not self._every_name:
                hits[SHOWN_FILES:] = [f"and {len(hits) - SHOWN_FILES} more files that carry one"]
            hits[-1] += self._judged.wrong_place_hint()
            self._refusals += hits
        self._found = {}
        if self._written:
            self._refusals += self._judged.judge_written(self._written)
            self._written = []
        self._refusals += self._keys.finish()
        found, self._refusals = self._refusals, []
        return list(dict.fromkeys(found))

    def shown(self, name: str, label: str) -> str:
        """How a refusal names what `label` says of the file handed on as `name`."""
        if not self._names_members or label == name:
            return name
        inside = label.removeprefix(f"{name}/")
        if self._scan(name).kinds(inside.encode("utf-8", "replace")):
            return f"{name} (a file inside whose own name carries it)"
        return label

    # --- what the readers hand over ----------------------------------------------------------------

    @property
    def not_text(self) -> str:
        return self._readers.NOT_TEXT

    @property
    def not_taken_out(self) -> str:
        return self._readers.NOT_TAKEN_OUT

    def is_written_by_macos(self, name: str, head: bytes) -> bool:
        return self._readers.written_by_macos(name, head)

    def is_database(self, path: Path) -> bool:
        return self._corpus.sqlite_text.is_database(path)

    def is_document_suffix(self, suffix: str) -> bool:
        return suffix == ".pdf" or suffix in self._corpus.OFFICE

    def is_media(self, suffix: str) -> bool:
        return suffix in self._judged.MEDIA_SUFFIXES

    def text(self, label: str, text: str) -> None:
        """A text to compare with the documents in full."""
        if not text:
            return
        self._texts.setdefault((self._name, label), []).append(text)
        if label == self._name and self._source is not None:
            self._sources[label] = self._source
        self._keys.add(self.shown(self._name, label), text.encode("utf-8", "replace"))
        self._text_size += len(text)
        if self.unlimited and self._text_size > TEXT_BATCH_BYTES:
            self._judge_texts()

    def written(self, label: str, text: str) -> None:
        """A text to hold to the recipient's word list alone: the path written in a link."""
        self._written.append((self._name, self.shown(self._name, label), text))

    def strings(self, label: str, stream: BinaryIO, *, settings: bool = False, inside: bool = True) -> None:
        """Bytes to look through for names, identifiers and keys alone. `settings`: a settings file,
        which the key scanner is shown whole; of anything else, only what has the shape of a key. `inside`:
        they are what a file holds, so that file is one whose inside was looked at this way (`looked`)."""
        scan = self._scan(self._name)
        for chunk in _chunks(stream):
            self._looked_size += len(chunk)
            if not self.unlimited and self._looked_size > PACKED_BYTES:
                raise _Full
            strings = scan.strings_of(chunk)
            self._found.setdefault((self._name, label), set()).update(scan.kinds(chunk, strings))
            if SECRET_SCAN.is_file():
                self._add_keys(self.shown(self._name, label), chunk if settings else strings, whole=settings)
        if inside:
            self._looked[self._name] = None

    def litter(self, label: str, path: Path) -> None:
        """A file macOS writes of itself."""
        for text in self._readers.written_strings(path.read_bytes()):
            self.text(label, text)

    def document(self, path: Path, label: str) -> None:
        try:
            text, parts = self._readers.read_as(path.suffix.lower(), path, self._corpus)
        except self._readers.NoText as none:
            self.unreadable(label, str(none))
            return
        self.text(label, text)
        if parts:
            self.unreadable(label, self._readers.parts_unread(parts))

    def database(self, path: Path, label: str) -> None:
        units = self._corpus.sqlite_text.units(path, Path(self._scratch.name) / "database")
        self.text(label, "\n".join(units))

    def plain(self, path: Path, label: str) -> None:
        """A file that is text, in pieces when it is larger than one document may be."""
        if self.unlimited and path.stat().st_size > self._readers.MAX_FILE:
            with path.open("rb") as stream:
                for first_line, piece in _line_pieces(stream):
                    where = label if first_line == 1 else f"{label} (from line {first_line})"
                    self.text(where, piece.decode("utf-8", "replace"))
                    self.text(where, self._readers.cp932_reading(piece))
            return
        try:
            text, _ = self._readers.read_as(path.suffix.lower(), path, self._corpus)
        except self._readers.NoText as none:
            self.unreadable(label, str(none), over="file")
            return
        self.text(label, text)
        self.text(label, self._readers.cp932_reading(path.read_bytes()))

    def unreadable(self, label: str, why: str, *, wordless: bool = False, over: str = "") -> None:
        # the file itself goes by its path, which is what says whether it is a picture
        name = str(self._path) if label == self._name else label.removeprefix(f"{self._name}/")
        self._unread.append(self._readers.Unread(name, why, wordless, over=over))

    def zip(self, path: Path, label: str, *, packaged: bool, depth: int) -> None:
        import zipfile
        if not zipfile.is_zipfile(path):
            self.unreadable(label, self._readers.BROKEN_ZIP)
            return
        before, self._member = self._member, label
        _, unread = self._readers.zip_text(path, self._corpus, self, packaged=packaged, depth=depth)
        self._member = before
        for one in unread:
            if one.name == str(path):
                self.unreadable(label, one.why, over=one.over)
            else:
                self.unreadable(f"{label}/{one.name}", one.why, wordless=one.wordless, over=one.over)

    # --- what outgoing.py's zip reading asks -----------------------------------------------------

    def zip_collector(self, label: str) -> _Texts:
        """The list a zip's reading appends the texts of the zip named `label` to."""
        return _Texts(self, label)

    @property
    def zip_label(self) -> str:
        return self._member

    def reads_member(self, filename: str, head: bytes, size: int, *, packaged: bool) -> bool:
        """Whether the member of a zip is read here rather than as the zip reading reads it."""
        suffix = Path(filename).suffix.lower()
        base = filename.rsplit("/", 1)[-1]
        if self.unlimited and size > self._readers.MAX_FILE:
            return True
        if base == ".DS_Store" or base.startswith("._") or suffix == ".zip":
            return False
        if handed_contents.takes_name(filename) or head.startswith(b"SQLite format 3\0"):
            return True
        if handed_contents.is_program(head):
            return True
        return packaged and not self.is_document_suffix(suffix) and suffix not in handed_contents.DOCUMENTS \
            and not (self.is_media(suffix) and b"\0" in head) and suffix not in handed_contents.CLOSED

    def member(self, stream: BinaryIO, filename: str, label: str, *, packaged: bool, depth: int) -> None:
        """Read one member of a zip from a file of its own."""
        with handed_contents.extracted(stream, filename) as inner:
            handed_contents.read(inner, label, self, packaged=packaged, depth=depth)

    # --- within ------------------------------------------------------------------------------------

    def _scan(self, name: str) -> object:
        """send-scan.py's NameScan for the recipient of `name`, its lines read once."""
        if name not in self._scans:
            self._scans[name] = self._judged.recipient_scan(name)
        return self._scans[name]

    def _add_keys(self, shown: str, data: bytes, *, whole: bool) -> None:
        if whole:
            self._keys.add(shown, data)
            return
        for found in program_keys.found(data):
            # a key in what two chunks share is found in both
            if (shown, found) not in self._shown_keys:
                self._shown_keys.add((shown, found))
                self._keys.add(shown, found, numbered=False)

    def _judge_texts(self) -> None:
        texts, self._texts, self._text_size = self._texts, {}, 0
        if not texts:
            return
        status, why = self._judged.judge_texts(
            [(name, self.shown(name, label), "\n".join(pieces), self._sources.get(label))
             for (name, label), pieces in texts.items()], every_name=self._every_name)
        if status:
            self._refusals.append(why)


class _Texts:
    """What outgoing.py's zip reading appends to: each text goes to the gate under the member it is of."""

    def __init__(self, gate: HandedGate, label: str) -> None:
        self.label = label
        self.current = label
        self._gate = gate

    def at(self, member: str) -> None:
        """What follows is of `member`, a path from the top of the zip."""
        self.current = f"{self.label}/{member}"

    def append(self, text: str) -> None:
        # an inline zip is one file to whoever reads the refusal: its line numbers run through it
        self._gate.text(self.current if self._gate.unlimited else self.label, text)


class _Keys:
    """The texts to look for keys in, batched, and each file of a batch with a hit looked at alone, so
    that the scanner's allow list applies to a file by its own name."""

    def __init__(self, scratch: Path) -> None:
        self._folder = scratch / "keys"
        self._files: dict[str, Path] = {}
        self._size = 0
        self._found: list[str] = []
        self._unnumbered: set[str] = set()

    def add(self, shown: str, text: bytes, *, numbered: bool = True) -> None:
        """`numbered`: the text's lines are the file's own, so that a line number says where."""
        if not text or not SECRET_SCAN.is_file():
            return
        if not numbered:
            self._unnumbered.add(shown)
        if shown not in self._files:
            folder = self._folder / str(len(self._files))
            folder.mkdir(parents=True, exist_ok=True)
            self._files[shown] = folder / (os.path.basename(shown) or "file")
        with self._files[shown].open("ab") as out:
            out.write(text + b"\n")
        self._size += len(text)
        if self._size > KEY_BATCH_BYTES:
            self._look()

    def finish(self) -> list[str]:
        self._look()
        found, self._found = self._found, []
        return found

    def _look(self) -> None:
        files, self._files, self._size = self._files, {}, 0
        if not files:
            return
        batch = self._folder / "batch"
        with batch.open("wb") as out:
            for path in files.values():
                out.write(path.read_bytes())
        status, _ = _secret_scan(batch)
        for shown, path in files.items():
            if status:
                alone, lines = _secret_scan(path)
                if alone == 1:
                    if shown in self._unnumbered:
                        lines = [re.sub(rf"{re.escape(str(path))}:\d+:", f"{path}:", line) for line in lines]
                    said = "".join(f"\n    {line.replace(str(path), shown)}" for line in lines)
                    self._found.append(f"not sent to {shown}: it holds the value of a key{said}")
                elif alone:
                    self._found.append(f"not sent to {shown}: it could not be looked at for keys")
            path.unlink()
        batch.unlink()


def _secret_scan(path: Path) -> tuple[int, list[str]]:
    try:
        answer = subprocess.run(["python3", str(SECRET_SCAN), str(path)], capture_output=True, text=True,
                                timeout=SECRET_SCAN_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return 2, []
    return answer.returncode, [line for line in (answer.stdout + answer.stderr).splitlines() if line.strip()]


def _chunks(stream: BinaryIO) -> Iterator[bytes]:
    tail = b""
    while piece := stream.read(CHUNK_BYTES):
        yield tail + piece
        tail = piece[-OVERLAP_BYTES:]


def _line_pieces(stream: BinaryIO) -> Iterator[tuple[int, bytes]]:
    """(the number of its first line, the piece) for each piece of whole lines of a long text."""
    number, rest = 1, b""
    while piece := stream.read(CHUNK_BYTES):
        piece = rest + piece
        end = piece.rfind(b"\n") + 1 or len(piece)
        rest = piece[end:]
        yield number, piece[:end]
        number += piece.count(b"\n", 0, end)
    if rest:
        yield number, rest
