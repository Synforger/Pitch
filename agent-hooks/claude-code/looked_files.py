"""What a check of a file's content found, kept once for every session of the machine. Called by
hand_after.py, ahead of the key scan and of the word scan.

Every session working in a repository looks at the same changed files after its calls, and one run of a check
takes about a second. So what a check found in a file is kept under a key of everything that can change it, and
a later look of any session takes it without running the check again. The key is made of the file (its path as
given and with links followed, device, inode, size, change and modification times), the kind of check, the
folder a word scan picked its list in, and the version of the check: the content of its code and of what it
reads (the word list; `secret-allow.txt`), and the scanner installed.

Kept are the numbers of the lines the check named, or that it named none: never a word, a key value, a line or
a path. Who was told is not kept here (hand_after.py keeps that for each session). The entries lie under the
marks folder, where the entry guard (area-guard.py) refuses a command it reads as writing or removing: an entry
put there to say that nothing was found would keep a file from being told.
"""

from __future__ import annotations

import json
import os
import re
import stat
import time
from collections import namedtuple
from pathlib import Path

import guard_places

HERE = Path(__file__).resolve().parent
SCANNERS = HERE.parents[1] / "scanners"
#: The code that reads what a scan prints, and this file: a change of either changes what is kept.
READERS = (HERE / "hand_after.py", HERE / "area_after.py", HERE / "looked_files.py",
           HERE.parents[1] / "_common/guard_places.py")
FOLDER = "looked"
# How long an entry is taken, and how many are kept: an entry is some 100 bytes in a block of 4 KB, so 40 MB.
KEPT_S = 24 * 3600.0
ENTRIES_KEPT = 10_000
# Old entries are cleared by the first write after this long, not by every write.
SWEEP_EVERY_S = 3600.0
SWEPT = "swept"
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
    """What one check, in one version of it, found in files."""

    def __init__(self, kind: str, inputs: list[Path], also: list[str]) -> None:
        """`inputs` are the files whose content the check goes by, `also` what else it goes by."""
        self.kind, self.inputs, self.also = kind, inputs, also
        self.folder = guard_places.marks_folder() / FOLDER
        self.version = self._version()
        # the key of each file asked for, as it was before the check read it
        self._asked: dict[Path, str] = {}

    @classmethod
    def of_key_values(cls) -> LookedFiles:
        """What the key scan (scanners/secrets/secret-scan.py) found."""
        secrets = SCANNERS / "secrets"
        inputs = [secrets / "secret-scan.py", secrets / "secret_check.py",
                  *sorted((secrets / "_internal").glob("*.py")), secrets / "_internal/gitleaks.toml",
                  guard_places.setting("secret-allow.txt"), *READERS]
        # a pattern of secret-allow.txt may start at the home folder
        return cls("secret", inputs, [_program("gitleaks"), os.path.expanduser("~")])

    @classmethod
    def of_words(cls, table: str | None, folder: Path | None) -> LookedFiles:
        """What the word scan (scanners/words/anon-scan.sh) found with the list `table`; with none, with the
        list it picks in `folder`."""
        words = SCANNERS / "words"
        listed = Path(table) if table is not None else _list_of(folder)
        inputs = [words / "anon-scan.sh", words / "anon-pattern.sh", words / "_internal/scan_files.pl", listed,
                  *READERS]
        also = [str(folder), _program("perl"), *(os.environ.get(name, "") for name in ("LANG", "LC_ALL", "LC_CTYPE"))]
        return cls("names", inputs, also)

    def load(self, path: Path) -> Kept | None:
        """What is kept of the file as it is now, or None. Ask before the check reads the file: only a file asked
        for here can be saved."""
        if (read := self._key(path)) is None:
            return None
        key, changed_ns = read
        if time.time() - changed_ns / 1e9 >= (COARSE_SETTLED_S if changed_ns % 1_000_000_000 == 0 else SETTLED_S):
            self._asked[path] = key
        entry = self.folder / key
        try:
            if time.time() - entry.stat().st_mtime > KEPT_S:
                return None
            kept_key, lines = json.loads(entry.read_bytes())
        except (OSError, ValueError, TypeError):
            return None
        whole = lines is None or isinstance(lines, list) and all(type(number) is int for number in lines)
        return Kept(lines) if kept_key == key and whole else None

    def save(self, results: dict[Path, list[int] | None]) -> None:
        """Keep what the check found in each file it read to its end. A file, or what the check goes by, that
        changed since it was asked for is not kept; nor is anything where the folder cannot be written."""
        if not results or self._version() != self.version:
            return
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            for path, lines in results.items():
                read = self._key(path)
                if read is None or self._asked.get(path) != read[0]:
                    continue
                partial = self.folder / f"{read[0]}.{os.getpid()}.partial"
                with open(partial, "w", opener=lambda name, flags: os.open(name, flags, 0o600)) as opened:
                    json.dump([read[0], None if lines is None else sorted(set(lines))], opened)
                os.replace(partial, self.folder / read[0])     # whole or not at all, whoever else writes it
            self._sweep()
        except OSError:
            pass

    def _key(self, path: Path) -> tuple[str, int] | None:
        """(the key of the file as it is now, its change time), or None for what is no file that can be asked."""
        import hashlib   # loaded where it is used: most calls find no changed file
        try:
            held = path.stat()
            real = os.path.realpath(path)
        except OSError:
            return None
        if not stat.S_ISREG(held.st_mode):
            return None
        said = [self.kind, self.version, str(path), real, held.st_dev, held.st_ino, held.st_size, held.st_ctime_ns,
                held.st_mtime_ns]
        return hashlib.sha256(json.dumps(said).encode()).hexdigest(), held.st_ctime_ns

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


def opens_private_key(path: Path) -> bool:
    """Whether the file holds the header of a private key, or cannot be read. The key scan reads all the files of
    one run as one text, and its rule for a private key runs from a header to the next end of a key, over the
    files between them: what a run finds in such a file goes by the other files of the run."""
    try:
        with path.open("rb") as opened:
            tail = b""
            while chunk := opened.read(READ_BYTES):
                if PRIVATE_KEY.search(data := tail + chunk):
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


def _list_of(folder: Path | None) -> Path:
    """The word list anon-scan.sh picks in `folder` when none is named (its `word_list`)."""
    import subprocess
    environment = {key: value for key, value in os.environ.items() if key != "ANON_WORDS_FILE"}
    try:
        run = subprocess.run(["git", "config", "--get", "guard.wordlist"], capture_output=True, text=True,
                             errors="surrogateescape", cwd=folder, env=environment, timeout=2)
        named = run.stdout.rstrip("\n")
    except (OSError, subprocess.TimeoutExpired):
        named = ""
    home = os.path.expanduser("~")
    for short in ("~", "$HOME"):
        if named.startswith(short):
            named = home + named[len(short):]
    if not named:
        master = guard_places.master_words()
        return master if master.is_file() else SCANNERS / "words/anon-words.txt"
    return Path(folder or ".", named)
