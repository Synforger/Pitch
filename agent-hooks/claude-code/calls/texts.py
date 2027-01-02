"""The text of a file a command runs: what the disk holds, and what the command line being judged
writes there (calls.line_writes), for calls.readings and calls.program_runs.

A file is read as the disk holds it and with what the command line writes at its real path: the text it
holds, and the content of each file it copies there (what that file holds on the disk, and what the
command writes there). A file below a folder the command puts under another name is read as the file at the
same place below the source. A file larger than MAX_BYTES is not one an agent wrote for a call, and one that is
not text (a compiled AppleScript) is not read. A shell script is read as a shell runs it (script_text).
"""

from __future__ import annotations

import functools
import os
from collections.abc import Callable
from pathlib import Path

import code_options
from calls import languages, line_writes
from calls.line import Line
from path_forms import holds, real_path

#: The largest file read: a script larger than this is not one an agent wrote for a call.
MAX_BYTES = 512 * 1024
#: How much of the file's head is looked at to tell text from a binary.
SNIFF_BYTES = 8192
#: How a program the system loads itself begins: ELF, and Mach-O of either width and byte order, or universal.
PROGRAM_MAGIC = (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce",
                 b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf")
#: How much of the first line is read for a `#!` line.
SHEBANG_BYTES = 256
#: How many copies of copies are followed to the content they put in a file.
COPY_DEPTH = 4


def _keys(name: str, here: str) -> list[str]:
    """What the command line may have written the file `name` under: its real path, and what stands for a name the
    shell fills in (line_writes.spelled)."""
    stands = line_writes.spelled(name, real_path(here), {"HOME": str(Path.home())})
    return [real_path(str(resolved(name, here))), *([stands] if stands else [])]


def line_holds(name: str, here: str, line: Line | None) -> bool:
    """Whether the command writes anything under a name the shell fills in, as that name is spelled."""
    return any(written_at(key, COPY_DEPTH, line) for key in _keys(name, here)[1:])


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
    keys = _keys(name, here)
    written = [_first_line(text) for key in keys for text in written_at(key, COPY_DEPTH, line)]
    if shebang := next((first for first in written if first.startswith(b"#!")), None):
        return shebang
    try:
        with open(path, "rb") as file:
            return file.readline(SHEBANG_BYTES)
    except OSError:
        written = written or [_first_line(text) for text in _read_beside(keys[0], line, disk_text)]
        return written[0] if written else None


def _first_line(text: str) -> bytes:
    return text.encode("utf-8", "replace").split(b"\n", 1)[0][:SHEBANG_BYTES]


@functools.lru_cache(maxsize=None)
def text(name: str, here: str, line: Line | None, shell: bool = False) -> str | None:
    """The file's text: what the disk holds, then what the command line writes there. None when it
    is not there, not a file, too large or not text, and the command writes nothing there. With `shell`, a
    shell runs it, and it is read as one does (script_text).

    Read once a call of the hook for each name, folder and judged line: each command that runs a file asks
    again. The disk is as the call finds it, and a line keeps what it writes (Line.writes)."""
    path = resolved(name, here)
    read = script_text if shell else disk_text
    keys = _keys(name, here)
    written = (each for key in keys for each in written_at(key, COPY_DEPTH, line, read))
    texts = [each for each in (read(path), *written, *_read_beside(keys[0], line, read)) if each is not None]
    return "\n".join(texts) if texts else None


def disk_text(path: Path) -> str | None:
    """The file's text on the disk, or None when it is not there, not a file, too large or not text."""
    data = _disk_bytes(path)
    if data is None or b"\0" in data[:SNIFF_BYTES]:
        return None
    return data.decode("utf-8", "replace")


def script_text(path: Path) -> str | None:
    """A shell script on the disk as a shell runs it: without its NULs, which the shell drops, so a NUL hides no
    line of it. None when it is not there, not a file, too large, or a program the system loads itself."""
    data = _disk_bytes(path)
    if data is None or _is_program(data):
        return None
    return data.replace(b"\0", b"").decode("utf-8", "replace")


def _is_program(data: bytes) -> bool:
    """Whether the system loads these bytes itself and no shell runs them as a script: they begin as a program
    does, their first line holds a NUL, and they are no text."""
    if not (data.startswith(PROGRAM_MAGIC) and b"\0" in data.partition(b"\n")[0]):
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _disk_bytes(path: Path) -> bytes | None:
    """What the disk holds there, or None when it is not there, not a file or too large."""
    try:
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            return None
        return path.read_bytes()
    except OSError:
        return None


def written_at(path: str, depth: int, line: Line | None, read: Callable[[Path], str | None] = disk_text,
               through: frozenset[str] = frozenset()) -> list[str]:
    """The texts the command writes at a real path: the text it holds, and the content of each file
    it copies there, or to a folder over it (what that file holds on the disk, and what the command
    writes there). A folder over it is followed once (`through`): where its sources stand inside it
    (`ditto a .; ditto b .`), following it again would read every order of them."""
    if line is None:
        return []
    writes = line.writes
    texts = [each for key, held in writes.texts.items() if _same_place(key, path) for each in held]
    texts += _python_written(path, line)
    for key, held in writes.copies.items():
        below = _below(key, path) if depth else None
        if below is None or below and key in through:
            continue
        for source in held:
            if below:
                source = os.path.join(source, *below)
            texts += [each for each in (read(Path(source)),
                                        *written_at(source, depth - 1, line, read, through | {key} if below else through))
                      if each is not None]
    return texts


def _read_beside(path: str, line: Line | None, read: Callable[[Path], str | None]) -> list[str]:
    """What the line puts into the file at a real path that is read beside what it holds: what it writes or copies
    into a file of that last name in a folder it names only as it runs (line_writes.by_last_name), and what an edit in
    place puts into the file (calls.edit_texts). Neither need be in it, so each text is given only as it reads by
    itself, and takes nothing from what the file holds."""
    if line is None:
        return []
    writes = line.writes
    texts: list[str] = []
    for key in dict.fromkeys((*writes.texts, *writes.copies)):
        if key.startswith(line_writes.NAMED + "/"):
            if not _same_place(os.path.basename(key), os.path.basename(path)):
                continue
        elif not (key.startswith(line_writes.EDITED + "/") and _same_place(key[len(line_writes.EDITED):], path)):
            continue
        found = writes.texts.get(key, ())
        if key.startswith(line_writes.EDITED) and path.endswith(".py"):
            # one word put into Python is a name or part of a string there; read alone it is taken for a name written
            found = [text for text in found if len(text.split()) > 1]
        texts += found
        for source in writes.copies.get(key, ()):
            texts += [each for each in (read(Path(source)), *written_at(source, COPY_DEPTH - 1, line, read))
                      if each is not None]
    if not texts:
        return []
    from code_writes import python_texts    # a line that writes no such file loads none of it
    return list(python_texts.read_alone(texts, path.endswith(".py")))


def _python_written(path: str, line: Line) -> list[str]:
    """What the Python code the line starts puts at a real path (code_writes.python_texts)."""
    found: list[str] = []
    for here, puts in line.python_puts:
        names = [name for name in puts.texts if _names(name, here, path)]
        if not names and not (puts.unsettled and any(_names(name, here, path) for name in puts.named)):
            continue
        import code_writes.python_texts
        found += code_writes.python_texts.to_read(puts, names, disk_text(Path(path)), path.endswith(".py"))
    return found


def _names(name: str, here: str, path: str) -> bool:
    """Whether a string of a code that runs in `here` names the file at a real path."""
    # the last part first: a code holds many strings, and each key asks the disk
    if "\0" in name or "\n" in name or os.path.basename(name).casefold() != os.path.basename(path).casefold():
        return False
    # a word whose folder a variable gives (`"$S/m.sh"`) reaches the code as it is spelled: the file of that last
    # part, wherever the variable points, is taken for it
    return "$" in os.path.dirname(name) or any(_same_place(key, path) for key in _keys(name, here))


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
    """The texts the command feeds a shell on standard input, for a shell that is handed no file; and an `awk` that
    takes its program there (`-f -`)."""
    if line is None or kind != "shell" and not code_options.takes_program(kind):
        return []
    return [fed for program, fed in line.writes.fed
            if (languages.language_of(program) == "shell" if kind == "shell"
                else code_options.takes_program(os.path.basename(program)))]
