"""What is inside a file handed on that is not read as one document: a program, a disk image, an
installer, an archive, a file of an app bundle. Called by handed_gate.py, which judges what is read
here; zips are read by outgoing.py's zip reading, which asks back for the members listed here.

A document (Office, PDF, Markdown, CSV, a web page, a database) is read in full wherever it lies.
In a package that holds a program (a file that opens as one), every other file gives its strings
alone; a package that holds none is read file by file, as each would be alone. A format that cannot
be opened here, and a document that cannot be read, stay unread: their strings would show nothing of
what they hold."""

from __future__ import annotations

import contextlib
import functools
import io
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

if TYPE_CHECKING:
    import tarfile
    import zipfile

sys.path.append(str(Path(__file__).resolve().parents[2] / "_common"))
sys.path.append(str(Path(__file__).resolve().parents[2] / "scanners/secrets"))
import guard_places  # noqa: E402
import program_keys  # noqa: E402
from path_forms import holds, resolved  # noqa: E402

BUNDLE_SUFFIXES = frozenset({".app", ".framework", ".bundle", ".plugin", ".appex", ".xpc", ".kext"})
# Where a bundle says what it is: a folder that only has the suffix is no bundle.
BUNDLE_INFOS = ("Contents/Info.plist", "Info.plist", "Resources/Info.plist")
ZIPPED = frozenset({".zip", ".jar", ".apk", ".ipa", ".aar", ".whl", ".xpi", ".nupkg", ".vsix"})
TARRED = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz", ".tbz2", ".tar.xz", ".txz")
SQUEEZED = frozenset({".gz", ".bz2", ".xz"})
DISK_IMAGES = frozenset({".dmg", ".iso"})
INSTALLERS = frozenset({".pkg", ".mpkg"})
DOCUMENTS = frozenset({".md", ".markdown", ".txt", ".csv", ".tsv", ".rtf", ".html", ".htm", ".eml"})
CLOSED = frozenset({".7z", ".rar", ".zst", ".cab", ".msi", ".xip", ".ppt", ".doc", ".xls", ".msg", ".key",
                    ".pages", ".numbers", ".odt", ".odp", ".ods"})
# A zip holding a program under one of these names is a program as it is distributed: what lies beside
# it is part of it.
PROGRAM_SUFFIXES = frozenset({".exe", ".dll", ".dylib", ".so", ".node"})
# Mach-O (thin, both byte orders, and universal), ELF, PE, WebAssembly, a static library, and the code of
# an Android app, which may hold no library.
PROGRAM_MAGICS = (b"dex\n", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",
                  b"\xca\xfe\xba\xbe", b"\x7fELF", b"MZ", b"\0asm", b"!<arch>\n")
# Folders of what a tool fetched for the code beside them. A program in one says nothing of what lies
# outside it: a work folder packed as it stands holds them too.
FETCHED_FOLDERS = frozenset({".venv", "venv", ".tox", ".nox", "node_modules", "site-packages", "dist-packages", "pods"})
PROBE_BYTES = 8192
COPY_BYTES = 1 << 20
# Opening a disk image or a package of some GB takes about a minute; three times that.
OPEN_TIMEOUT_S = 180
DISK_UNOPENED = "a disk image that cannot be opened"
INSTALLER_UNOPENED = "an installer package that cannot be opened"
ARCHIVE_UNOPENED = "an archive that cannot be opened"


def takes(path: Path, *, in_app: bool | None = None) -> bool:
    """Whether the file is read here (or as a zip is) rather than as one document or one text. `in_app`: whether
    it lies in an app bundle where it is handed on, where that is not where it lies now (None). A link handed on as
    a link is read here too: the path written in it and the file it leads to."""
    if in_app is None:
        in_app = bundled(path)
    if path.is_symlink() or path.suffix.lower() == ".zip" or takes_name(path.name) or in_app:
        return True
    try:
        return is_program(head_of(path))
    except OSError:
        return False


def takes_name(name: str) -> bool:
    """Whether a file of this name is packed in a way the reading of one document does not open
    (a `.zip`, which that reading does open, aside)."""
    name = name.lower()
    suffix = os.path.splitext(name)[1]
    return suffix in (ZIPPED - {".zip"}) | SQUEEZED | DISK_IMAGES | INSTALLERS or name.endswith(TARRED)


def bundled(path: Path) -> bool:
    """Whether the file lies in an app bundle."""
    return any(is_bundle(folder) for folder in path.parents)


def is_bundle(folder: Path) -> bool:
    """Whether the folder is an app bundle: the suffix, what says so, and a program in it."""
    return folder.suffix.lower() in BUNDLE_SUFFIXES and any((folder / info).is_file() for info in BUNDLE_INFOS) \
        and holds_program(folder)


def lands_in_bundle(file: Path, copied: Path, root: Path) -> bool:
    """Whether `file`, of the folder `copied` whose files are put under `root`, lies in an app bundle once it is
    there: a folder of the landing that is one then, by what is there now and what the copy brings. A bundle the
    copied folder itself lies in does not go with it."""
    inside = file.relative_to(copied).parts
    for folder in (*root.parents, *(root.joinpath(*inside[:depth]) for depth in range(len(inside)))):
        if folder.suffix.lower() not in BUNDLE_SUFFIXES:
            continue
        said = any((folder / info).is_file() or _brings(folder / info, copied, root) for info in BUNDLE_INFOS)
        # what the copy brings under this folder: all of it where the folder is above where it lands
        brought = copied / folder.relative_to(root) if folder.is_relative_to(root) else copied
        if said and (holds_program(brought) or folder.is_dir() and holds_program(folder)):
            return True
    return False


def _brings(landed: Path, copied: Path, root: Path) -> bool:
    """Whether the copy of `copied` to `root` puts a file at `landed`."""
    return landed.is_relative_to(root) and (copied / landed.relative_to(root)).is_file()


# cached: `bundled` asks it again for every file of the folder
@functools.cache
def holds_program(folder: Path) -> bool:
    """Whether a file under the folder, outside what a tool fetched, opens as a program does. Only a
    package that holds one is a program's distribution: a suffix, an `Info.plist` or a kind of archive
    makes none."""
    for top, below, names in os.walk(folder):
        below[:] = [name for name in below if not is_fetched(f"{name}/")]
        for name in names:
            path = Path(top) / name
            try:
                if not path.is_symlink() and path.is_file() and is_program(head_of(path)):
                    return True
            except OSError:
                continue
    return False


def is_fetched(name: str) -> bool:
    """Whether a file of this path in a package lies in a folder a tool fetched its parts into."""
    return not FETCHED_FOLDERS.isdisjoint(name.lower().replace("\\", "/").split("/")[:-1])


def head_of(path: Path) -> bytes:
    with path.open("rb") as stream:
        return stream.read(PROBE_BYTES)


def is_program(head: bytes) -> bool:
    return b"\0" in head and head.startswith(PROGRAM_MAGICS)


def member_is_program(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bool:
    """Whether a file of a zip opens as a program does; one that cannot be opened does not."""
    try:
        with archive.open(info) as stream:
            return is_program(stream.read(PROBE_BYTES))
    except Exception:  # noqa: BLE001 — encrypted, packed by a method not known here, broken
        return False


def leads_within(link: Path, folder: Path) -> Path | None:
    """Where the link leads under `folder`, as a path from it; None where it leads elsewhere, or to something a
    hidden name covers. What lies there is read as itself, where a line holds it."""
    target, top = os.path.realpath(link), os.path.realpath(folder)
    if not target.startswith(f"{top}{os.sep}"):
        return None
    within = Path(target[len(top) + 1:])
    return None if any(part.startswith(".") for part in within.parts) else within


def leads_to_own(link: Path) -> bool:
    """Whether the link leads into an agent's own folder or the platform's settings: a path there names the
    agent, and no word list is held to what names it (guard_places.own_folders)."""
    target = resolved(link)
    return any(holds(resolved(folder), target) for folder in guard_places.own_folders())


def read(path: Path, label: str, gate, *, packaged: bool, depth: int = 0, follow: bool = False) -> None:
    """Hand `gate` (handed_gate.HandedGate) everything the file or folder holds, named `label`. Of a link that
    is the path written in it, and with `follow` the file it leads to as well: a link to a folder, a device or
    another link in a ring gives the path alone. The path written takes the recipient's word list too, unless it
    leads to the agent's own folder."""
    try:
        if path.is_symlink():
            written = os.readlink(path)
            gate.strings(label, io.BytesIO(written.encode("utf-8", "replace")), inside=False)
            if not leads_to_own(path):
                gate.written(label, written)
            if follow and path.is_file():
                _file(Path(os.path.realpath(path)), label, gate, packaged=packaged, depth=depth)
        elif path.is_dir():
            _folder(path, label, gate, packaged=packaged or is_bundle(path), depth=depth)
        elif depth > gate.depth_limit:
            gate.unreadable(label, f"packed more than {gate.depth_limit} deep")
        elif path.is_file():
            _file(path, label, gate, packaged=packaged, depth=depth)
    except Exception:  # noqa: BLE001 — whatever stops the reading, the file counts as unread
        gate.unreadable(label, gate.not_taken_out)


def _file(path: Path, label: str, gate, *, packaged: bool, depth: int) -> None:
    name, suffix = path.name.lower(), path.suffix.lower()
    head = head_of(path)
    binary = b"\0" in head
    if gate.is_written_by_macos(path.name, head):
        gate.litter(label, path)
    elif suffix in ZIPPED:
        # a `.zip` tells its own programs as it is read (outgoing.packaged_within)
        gate.zip(path, label, packaged=packaged or (suffix != ".zip" and _zip_holds_program(path)), depth=depth)
    elif name.endswith(TARRED):
        _tar(path, label, gate, packaged=packaged, depth=depth)
    elif suffix in SQUEEZED:
        _squeezed(path, label, gate, packaged=packaged, depth=depth)
    elif suffix in DISK_IMAGES:
        _disk(path, label, gate, packaged=packaged, depth=depth)
    elif suffix in INSTALLERS:
        _installer(path, label, gate, packaged=packaged, depth=depth)
    elif gate.is_database(path):
        gate.database(path, label)
    elif gate.is_document_suffix(suffix):
        gate.document(path, label)
    elif suffix in DOCUMENTS and not binary:
        gate.plain(path, label)
    elif suffix in CLOSED | DOCUMENTS:
        gate.unreadable(label, gate.not_text)
    elif gate.is_media(suffix) and binary:
        return
    elif is_program(head) or packaged:
        with path.open("rb") as stream:
            gate.strings(label, stream, settings=_is_settings(path))
    elif binary:
        gate.unreadable(label, gate.not_text, wordless=True)
    else:
        gate.plain(path, label)


def _is_settings(path: Path) -> bool:
    """A settings file in a package: one that is text and not so large (program_keys.is_settings)."""
    return program_keys.is_settings(path.name) and path.stat().st_size <= program_keys.SETTINGS_BYTES \
        and b"\0" not in path.read_bytes()


def _folder(folder: Path, label: str, gate, *, packaged: bool, depth: int) -> None:
    with os.scandir(folder) as entries:
        names = sorted(entry.name for entry in entries)
    for name in names:
        read(folder / name, f"{label}/{name}", gate, packaged=packaged, depth=depth)


def _zip_holds_program(path: Path) -> bool:
    import zipfile
    try:
        with zipfile.ZipFile(path) as archive:
            return any(not is_fetched(info.filename) and member_is_program(archive, info)
                       for info in archive.infolist())
    except (zipfile.BadZipFile, OSError):
        return False


def _tar_holds_program(archive: tarfile.TarFile) -> bool:
    for member in archive:
        if member.isfile() and not is_fetched(member.name):
            with archive.extractfile(member) as stream:
                if is_program(stream.read(PROBE_BYTES)):
                    return True
        archive.members = []
    return False


def _tar(path: Path, label: str, gate, *, packaged: bool, depth: int) -> None:
    import tarfile
    try:
        # a pass of its own: whether it is a distribution has to be known before its first file is read
        if not packaged:
            with tarfile.open(path, "r:*") as archive:
                packaged = _tar_holds_program(archive)
        archive = tarfile.open(path, "r:*")
    except (tarfile.TarError, OSError, EOFError):
        gate.unreadable(label, ARCHIVE_UNOPENED)
        return
    with archive:
        for member in archive:
            kept = "\n".join((member.name, member.linkname, member.uname, member.gname,
                              *member.pax_headers.values()))
            inside = f"{label}/{member.name.removeprefix('./')}"
            gate.strings(inside, io.BytesIO(kept.encode("utf-8", "replace")))
            if member.isfile():
                with archive.extractfile(member) as stream, extracted(stream, member.name) as inner:
                    read(inner, inside, gate, packaged=packaged, depth=depth + 1)
            archive.members = []   # a tar of many files would keep every one it has passed


def _squeezed(path: Path, label: str, gate, *, packaged: bool, depth: int) -> None:
    import importlib
    module = importlib.import_module({".gz": "gzip", ".bz2": "bz2", ".xz": "lzma"}[path.suffix.lower()])
    with module.open(path, "rb") as stream, extracted(stream, path.stem) as inner:
        read(inner, f"{label}/{path.stem}", gate, packaged=packaged, depth=depth + 1)


@contextlib.contextmanager
def extracted(stream: BinaryIO, name: str) -> Iterator[Path]:
    """A file of its own holding what `stream` gives, under the last part of `name`, gone afterwards."""
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as scratch:
        # the last part alone: a name inside an archive never says where on the disk it lands
        target = Path(scratch) / (os.path.basename(name.rstrip("/")).lstrip("/") or "member")
        with target.open("wb") as out:
            while piece := stream.read(COPY_BYTES):
                out.write(piece)
        yield target


def _disk(path: Path, label: str, gate, *, packaged: bool, depth: int) -> None:
    """Mount the image where only this reading sees it, read what is on it, and take it off again."""
    import plistlib
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as scratch:
        mounted: list[str] = []
        try:
            # no window, no question on the screen: an image that asks for a password or an agreement fails
            answer = subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-stdinpass",
                                     "-mountroot", scratch, "-plist", str(path)],
                                    input=b"", capture_output=True, timeout=OPEN_TIMEOUT_S)
            if answer.returncode == 0:
                entities = plistlib.loads(answer.stdout).get("system-entities", [])
                mounted = [one["mount-point"] for one in entities if one.get("mount-point")]
            if not mounted:
                gate.unreadable(label, DISK_UNOPENED)
            for volume in mounted:
                _folder(Path(volume), label, gate, packaged=packaged or holds_program(Path(volume)), depth=depth + 1)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            gate.unreadable(label, DISK_UNOPENED)
        finally:
            for volume in mounted:
                subprocess.run(["hdiutil", "detach", volume, "-force"], capture_output=True,
                               timeout=OPEN_TIMEOUT_S)


def _installer(path: Path, label: str, gate, *, packaged: bool, depth: int) -> None:
    """Unpack the package, running none of its scripts."""
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or None) as scratch:
        unpacked = Path(scratch) / "package"
        try:
            answer = subprocess.run(["pkgutil", "--expand-full", str(path), str(unpacked)],
                                    capture_output=True, timeout=OPEN_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired):
            answer = None
        if answer is None or answer.returncode != 0:
            gate.unreadable(label, INSTALLER_UNOPENED)
            return
        _folder(unpacked, label, gate, packaged=packaged or holds_program(unpacked), depth=depth + 1)
