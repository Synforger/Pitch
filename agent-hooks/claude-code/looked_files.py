"""What a check of a content found, kept once for every session of the machine. Called by hand_after.py ahead
of the key scan and of the word scan, by git-hooks/_internal/commit_checks.py ahead of the word scan of a
commit, and by scanners/secrets/_internal/gitleaks_run.py ahead of gitleaks.

One run of a check takes some hundred milliseconds or more, and the same content is looked at again and again:
by every session working in a repository, by its commit, by its push. So what a check found is kept under a key
of everything that can change it, and a later asker takes it without running the check again. The key is made of
the content (a file and a staged blob by git's object id, a block shown to gitleaks by its hash), the name where
the check goes by it (the word scan leaves files out by their name, `secret-allow.txt` lets paths through), the
kind of check, and the version of the check: the content of its code and of what it reads (the word list;
`secret-allow.txt`), and the programs it runs.

Kept are the numbers of the lines the check named, or that it named none: never a word, a key value, a line or
a path. Who was told is not kept here (hand_after.py keeps that for each session). The entries lie under the
marks folder, where the entry guard (area-guard.py) refuses a command it reads as writing or removing: an entry
put there to say that nothing was found would keep a file from being told. A git hook inherits the variables
written ahead of its command, so what it takes is read from a folder named by where this code lies, never by a
variable (`gate_folder`), and a guard installed any other way keeps nothing for its hooks.
"""

from __future__ import annotations

import json
import os
import re
import stat
import time
from collections import namedtuple
from pathlib import Path
from typing import BinaryIO

import guard_places

HERE = Path(__file__).resolve().parent
SCANNERS = HERE.parents[1] / "scanners"
#: The code that reads what a scan prints or keeps what it found, and this file: a change of one changes what is kept.
READERS = (HERE / "hand_after.py", HERE / "area_after.py", HERE / "looked_files.py",
           HERE.parents[1] / "_common/guard_places.py",
           *(HERE.parents[1] / "git-hooks/_internal" / name for name in ("commit_checks.py", "clean_contents.py")))
FOLDER = "looked"
# How long a look after a call waits for git to name the word list. A commit waits as long as the scan itself would.
LIST_ASKED_S = 2.0
# How long an entry is taken, and how many are kept: an entry is some 100 bytes in a block of 4 KB, so 40 MB.
KEPT_S = 24 * 3600.0
ENTRIES_KEPT = 10_000
# Old entries are cleared by the first write after this long, not by every write.
SWEEP_EVERY_S = 3600.0
SWEPT = "swept"
# The variables that change what a check's programs do: a result made under them is not one for a run without.
SCAN_VARIABLES = ("LANG", "LC_ALL", "LC_CTYPE", "PERL5LIB", "PERL5OPT", "PERLLIB", "PERL_UNICODE", "BASH_ENV")
# A file written again within one tick of the file system's clock keeps its stamps, so one changed this lately is
# not kept: ten times the longest tick of Linux (10 ms).
SETTLED_S = 0.1
# A stamp of a whole second is taken for that of a file system that keeps no finer ones, 2 s at the coarsest (FAT).
COARSE_SETTLED_S = 2.0
# The header of a private key, as the one rule of gitleaks with no bound on its lines starts.
PRIVATE_KEY = re.compile(rb"(?i)-----BEGIN[ A-Z0-9_-]{0,100}PRIVATE KEY")
# Longer than the longest such header: a header cut by the end of one read is whole in the next.
HEADER_BYTES = 128
READ_BYTES = 1 << 20

#: What is kept of one file: the lines the check named (empty where it names no line), or None for nothing found.
Kept = namedtuple("Kept", ["lines"])


class LookedFiles:
    """What one check, in one version of it, found in contents."""

    def __init__(self, kind: str, inputs: list[Path], also: list[str], folder: Path | None = None) -> None:
        """`inputs` are the files whose content the check goes by, `also` what else it goes by. `folder` is where
        the entries lie, when not under the marks folder."""
        self.kind, self.inputs, self.also = kind, inputs, also
        self.folder = folder or guard_places.marks_folder() / FOLDER
        self.version = self._version()
        # what each file asked for held, and its stamps, as they were before the check read it
        self._asked: dict[Path, tuple] = {}

    @classmethod
    def of_key_values(cls) -> LookedFiles:
        """What the key scan (scanners/secrets/secret-scan.py) found in files."""
        inputs = [SCANNERS / "secrets/secret-scan.py", *_secret_code(), guard_places.setting("secret-allow.txt"),
                  *READERS]
        # a pattern of secret-allow.txt may start at the home folder
        return cls("secret", inputs, [_program("gitleaks"), os.path.expanduser("~")])

    @classmethod
    def of_key_blocks(cls, program: str, folder: Path) -> LookedFiles:
        """Which blocks the gitleaks at `program` found nothing in, before `secret-allow.txt` is asked."""
        return cls("secret-block", [*_secret_code(), HERE / "looked_files.py"], [_program(program)], folder)

    @classmethod
    def of_words(cls, table: str | None, directory: Path | None, folder: Path | None = None) -> LookedFiles:
        """What the word scan (scanners/words/anon-scan.sh) found with the list `table`; with none, with the
        list it picks in `directory`."""
        words = SCANNERS / "words"
        listed = Path(table) if table is not None else list_of(directory)
        also = [_program("perl"), *(os.environ.get(name, "") for name in SCAN_VARIABLES)]
        if listed is None:
            also.append(os.urandom(16).hex())   # which list the scan reads is not known: a key that matches nothing
        inputs = [words / "anon-scan.sh", words / "anon-pattern.sh", words / "_internal/scan_files.pl",
                  *([listed] if listed is not None else []), *READERS]
        return cls("names", inputs, also, folder)

    def key(self, name: str, content: str) -> str:
        """The key of a content (its id or hash) under `name`, the part of its name the check goes by."""
        import hashlib   # loaded where it is used: most calls find no changed file
        return hashlib.sha256(json.dumps([self.kind, self.version, name, content]).encode()).hexdigest()

    def kept(self, key: str) -> Kept | None:
        """What is kept under the key, or None where nothing whole and recent is."""
        entry = self.folder / key
        try:
            if time.time() - entry.stat().st_mtime > KEPT_S:
                return None
            kept_key, lines = json.loads(entry.read_bytes())
        except (OSError, ValueError, TypeError):
            return None
        whole = lines is None or isinstance(lines, list) and all(type(number) is int for number in lines)
        return Kept(lines) if kept_key == key and whole else None

    def found_nothing(self, key: str) -> bool:
        """Whether it is kept that the check found nothing in the content of the key."""
        kept = self.kept(key)
        return kept is not None and kept.lines is None

    def keep(self, results: dict[str, list[int] | None]) -> None:
        """Keep, by key, what the check found in contents it read to their end. Nothing is kept where what the
        check goes by changed since this object was made, or the folder cannot be written."""
        if not results or self._version() != self.version:
            return
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            for key, lines in results.items():
                partial = self.folder / f"{key}.{os.getpid()}.partial"
                with open(partial, "w", opener=lambda name, flags: os.open(name, flags, 0o600)) as opened:
                    json.dump([key, None if lines is None else sorted(set(lines))], opened)
                os.replace(partial, self.folder / key)     # whole or not at all, whoever else writes it
            self._sweep()
        except OSError:
            pass

    def load(self, path: Path) -> Kept | None:
        """What is kept of what the file holds now, or None. Ask before the check reads the file: only a file
        asked for here can be saved."""
        if (read := self._read(path)) is None:
            return None
        key, stamps = read
        changed_ns = stamps[-2]
        if time.time() - changed_ns / 1e9 >= (COARSE_SETTLED_S if changed_ns % 1_000_000_000 == 0 else SETTLED_S):
            self._asked[path] = read
        return self.kept(key)

    def save(self, results: dict[Path, list[int] | None]) -> None:
        """Keep what the check found in each file it read to its end. A file that changed since it was asked for
        is not kept."""
        self.keep({read[0]: lines for path, lines in results.items()
                   if (read := self._read(path)) is not None and self._asked.get(path) == read})

    def _read(self, path: Path) -> tuple[str, tuple] | None:
        """(the key of what the file holds now, its stamps), or None for what is no file that can be asked."""
        try:
            held = path.stat()
            if not stat.S_ISREG(held.st_mode):
                return None
            with path.open("rb") as opened:
                content = blob_id(opened, held.st_size)
        except OSError:
            return None
        # the word scan leaves files out by their own name; `secret-allow.txt` goes by the path
        name = str(path) if self.kind == "secret" else path.name
        return self.key(name, content), (held.st_dev, held.st_ino, held.st_size, held.st_ctime_ns, held.st_mtime_ns)

    def _version(self) -> str:
        import hashlib
        digest = hashlib.sha256(json.dumps(self.also).encode())
        for path in self.inputs:
            try:
                with path.open("rb") as opened:
                    content = hashlib.file_digest(opened, "sha256").hexdigest()
            except OSError:
                content = ""
            digest.update(json.dumps([str(path), content]).encode())
        return digest.hexdigest()

    def _sweep(self) -> None:
        """Remove the entries older than KEPT_S and the oldest beyond ENTRIES_KEPT, where none did so for
        SWEEP_EVERY_S."""
        swept = self.folder / SWEPT
        try:
            if time.time() - swept.stat().st_mtime < SWEEP_EVERY_S:
                return
        except FileNotFoundError:
            pass
        swept.touch(mode=0o600)
        held = []
        with os.scandir(self.folder) as entries:
            for entry in entries:
                try:
                    if entry.name != SWEPT:
                        held.append((entry.stat().st_mtime, entry.path))
                except OSError:
                    continue
        held.sort(reverse=True)
        limit = time.time() - KEPT_S
        for place, (written, name) in enumerate(held):
            if place >= ENTRIES_KEPT or written < limit:
                try:
                    os.unlink(name)
                except OSError:
                    continue      # another session removed it


def gate_folder() -> Path | None:
    """Where what a git hook takes is kept: under the marks of the platform root this guard is installed in
    (`<root>/tools/<name>/`), or None for a guard that lies anywhere else."""
    checkout = HERE.parents[1]
    root = checkout.parent.parent
    if checkout.parent.name != "tools" or not (root / "config/guard").is_dir():
        return None
    return root / "state/guard/marks" / FOLDER


def blob_id(opened: BinaryIO, size: int) -> str:
    """git's object id (sha1) of the `size` bytes of an open file."""
    import hashlib
    digest = hashlib.sha1(b"blob %d\0" % size, usedforsecurity=False)
    while chunk := opened.read(READ_BYTES):
        digest.update(chunk)
    return digest.hexdigest()


def holds_private_key_header(data: bytes) -> bool:
    """Whether the bytes hold the header of a private key. The key scan reads all it is given as one text, and its
    rule for a private key runs from a header to the next end of a key, over what lies between them: what a run
    finds where there is such a header goes by the rest of the run."""
    return PRIVATE_KEY.search(data) is not None


def opens_private_key(path: Path) -> bool:
    """Whether the file holds the header of a private key (holds_private_key_header), or cannot be read."""
    try:
        with path.open("rb") as opened:
            tail = b""
            while chunk := opened.read(READ_BYTES):
                if holds_private_key_header(data := tail + chunk):
                    return True
                tail = data[-HEADER_BYTES:]
    except OSError:
        return True
    return False


def _program(name: str) -> str:
    """Which file a program's name runs now, as one line that changes when it is replaced."""
    import shutil
    if not (found := shutil.which(name)):
        return ""
    try:
        real = os.path.realpath(found)
        held = os.stat(real)
    except OSError:
        return found
    return f"{real} {held.st_size} {held.st_mtime_ns}"


def _secret_code() -> list[Path]:
    """The code and rules the key scan judges with."""
    secrets = SCANNERS / "secrets"
    return [secrets / "secret_check.py", *sorted((secrets / "_internal").glob("*.py")),
            secrets / "_internal/gitleaks.toml"]


def list_of(folder: Path | None, timeout_s: float | None = LIST_ASKED_S) -> Path | None:
    """The word list anon-scan.sh picks in `folder` when none is named (its `word_list`), or None where git did
    not say in time which one that is."""
    import subprocess
    environment = {key: value for key, value in os.environ.items() if key != "ANON_WORDS_FILE"}
    try:
        run = subprocess.run(["git", "config", "--get", "guard.wordlist"], capture_output=True, text=True,
                             errors="surrogateescape", cwd=folder, env=environment, timeout=timeout_s)
        named = run.stdout.rstrip("\n")
    except (OSError, subprocess.TimeoutExpired):
        return None
    home = os.path.expanduser("~")
    for short in ("~", "$HOME"):
        if named.startswith(short):
            named = home + named[len(short):]
    if not named:
        master = guard_places.master_words()
        return master if master.is_file() else SCANNERS / "words/anon-words.txt"
    return Path(folder or ".", named)
