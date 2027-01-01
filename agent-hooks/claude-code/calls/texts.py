"""The text of a file a command runs: what the disk holds, and what the command line being judged
writes there (calls.line_writes), for calls.readings and calls.program_runs.

A file is read as the disk holds it and with what the command line writes at its real path: the text it
holds, and the content of each file it copies there (what that file holds on the disk, and what the
command writes there). A file below a folder the command puts under another name is read as the file at the
same place below the source. A file larger than MAX_BYTES is not one an agent wrote for a call, and one that is
not text (a compiled AppleScript) is not read.
"""

from __future__ import annotations

import functools
import os
from pathlib import Path

from calls import languages
from calls.line import Line
from path_forms import holds

#: The largest file read: a script larger than this is not one an agent wrote for a call.
MAX_BYTES = 512 * 1024
#: How much of the file's head is looked at to tell text from a binary.
SNIFF_BYTES = 8192
#: How much of the first line is read for a `#!` line.
SHEBANG_BYTES = 256
#: How many copies of copies are followed to the content they put in a file.
COPY_DEPTH = 4


def resolved(name: str, here: str) -> Path:
    """The file a name written in a command is, from the folder the command stands in."""
    name = os.path.expanduser(name)
    return Path(name if os.path.isabs(name) else os.path.join(here, name))


@functools.lru_cache(maxsize=None)
def head(name: str, here: str, line: Line | None) -> bytes | None:
    """The first line of the file a command runs by its path: a `#!` line the command writes there,
    else the disk's (a text added to the file leaves its first line), else the first line of what the
    command writes. None when there is none. Read once a call of the hook (see `text`)."""
    path = resolved(name, here)
    written = [text.encode("utf-8", "replace").split(b"\n", 1)[0][:SHEBANG_BYTES]
               for text in written_at(os.path.realpath(path), COPY_DEPTH, line)]
    if shebang := next((first for first in written if first.startswith(b"#!")), None):
        return shebang
    try:
        with open(path, "rb") as file:
            return file.readline(SHEBANG_BYTES)
    except OSError:
        return written[0] if written else None


@functools.lru_cache(maxsize=None)
def text(name: str, here: str, line: Line | None) -> str | None:
    """The file's text: what the disk holds, then what the command line writes there. None when it
    is not there, not a file, too large or not text, and the command writes nothing there.

    Read once a call of the hook for each name, folder and judged line: each command that runs a file asks
    again. The disk is as the call finds it, and a line keeps what it writes (Line.writes)."""
    path = resolved(name, here)
    texts = [each for each in (disk_text(path), *written_at(os.path.realpath(path), COPY_DEPTH, line))
             if each is not None]
    return "\n".join(texts) if texts else None


def disk_text(path: Path) -> str | None:
    """The file's text on the disk, or None when it is not there, not a file, too large or not text."""
    try:
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:SNIFF_BYTES]:
        return None
    return data.decode("utf-8", "replace")


def written_at(path: str, depth: int, line: Line | None, through: frozenset[str] = frozenset()) -> list[str]:
    """The texts the command writes at a real path: the text it holds, and the content of each file
    it copies there, or to a folder over it (what that file holds on the disk, and what the command
    writes there). A folder over it is followed once (`through`): where its sources stand inside it
    (`ditto a .; ditto b .`), following it again would read every order of them."""
    if line is None:
        return []
    writes = line.writes
    texts = [each for key, held in writes.texts.items() if _same_place(key, path) for each in held]
    for key, held in writes.copies.items():
        below = _below(key, path) if depth else None
        if below is None or below and key in through:
            continue
        for source in held:
            if below:
                source = os.path.join(source, *below)
            texts += [each for each in (disk_text(Path(source)),
                                        *written_at(source, depth - 1, line, through | {key} if below else through))
                      if each is not None]
    return texts


def _below(written: str, run: str) -> tuple[str, ...] | None:
    """The names that lead from a real path written down to one run: none when they name one file, None when the
    run one is neither it nor under it. In whatever case or Unicode form either is spelled: a file written as
    `Fix.py` is the one run as `fix.py`, as the file system opens it."""
    one, other = Path(written), Path(run)
    return other.parts[len(one.parts):] if holds(one, other) else None


def _same_place(written: str, run: str) -> bool:
    """Whether two real paths name one file (see _below)."""
    return _below(written, run) == ()


def closes_heredoc(name: str, here: str, line: Line | None) -> bool:
    """Whether a word handed as the file is the word that closes a heredoc of the command, which some
    readers leave after the command the heredoc feeds (`bash <<'EOF'` as `bash EOF`), and no file is."""
    return line is not None and name in line.writes.delimiters and text(name, here, line) is None


def fed_texts(kind: str, line: Line | None) -> list[str | None]:
    """The texts the command feeds a shell on standard input, for a shell that is handed no file."""
    if kind != "shell" or line is None:
        return []
    return [fed for program, fed in line.writes.fed if languages.language_of(program) == "shell"]
