"""What the guard read of the text of a file a Python call imports, kept on disk so that the next call takes it from there.

Some readings of a code depend on its text alone (the modules it imports, what it walks, what it writes, what it
reaches, the stretches that can name a file). Each is wrapped by `kept`. For a text a call imports (`remember`), the
reading is looked up under the text's sha256 in a folder of the version of the reading, and is made and saved
where it is not there (`fill`). A text no call imports (the code of the command line itself) is read once a judgement,
and nothing of it is saved.

The version is a hash of every file the readings run on (the hook's code and tables, the shared modules), the Python
that runs them, the home folder and the variables that say where temporary files go (some readings write these out), so
a changed reading never meets what an older one kept. Versions stand side by side (the one deployed and the ones being
tried), so a folder of another version is removed only once nothing has been written to it for UNWRITTEN_S. A kept
reading that cannot be read back, or is not what its reader gives, is made again: keeping fails towards reading, never
towards passing.

Called by the readers that carry `kept` (python_imports, code_walks, code_writes.python, area-guard, outgoing,
apart_addresses, and those of LATE_READERS) and by python_imports, which asks `remember` and `fill` for each file
a call imports.
"""

from __future__ import annotations

import contextlib
import functools
import importlib
import json
import os
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

#: Which files of the guard the readings run on, by their ending.
VERSIONED_ENDINGS = (".py", ".toml")
#: The modules that declare a kept reading and are loaded only for a call that runs Python: they are loaded before the
#: first text is remembered, so that what is kept of a text is the same in every call.
LATE_READERS = ("code_git", "imported_constants")
#: How many characters of the version's hash name its folder.
VERSION_NAME_LENGTH = 16
#: The variables Python's `tempfile` takes the folder of temporary files from.
TEMPORARY_VARIABLES = ("TMPDIR", "TEMP", "TMP")
#: How long after the last text was put into it another version's folder is left alone. A folder of a large package is
#: about 16 MB, so the versions tried in one day stay small; a version still in use is written to within a day.
UNWRITTEN_S = 24 * 3600.0


def _same(value: Any) -> Any:
    return value


class _Reader:
    """One reading that is kept, with the options it is made again for when a text is filled."""

    def __init__(self, name: str, variants: tuple[dict[str, Any], ...]) -> None:
        self.name = name
        self.variants = variants

    def keys(self) -> list[str]:
        return [key_of(self.name, variant) for variant in self.variants]


class _Entry:
    """What is kept of one text: its readings by key, as JSON values."""

    def __init__(self, values: dict[str, Any]) -> None:
        self.values = values
        self.changed = False        # whether a reading was added since the entry was read or saved


#: Every reading that is kept, in the order it was declared.
_readers: list[tuple[Callable[..., Any], _Reader]] = []
#: The sha256 of each text a call imports, by the text.
_digests: dict[str, str] = {}
#: For each text put together from one a call imports (`derived`): the sha256 of that one, whose entry holds its
#: readings, and what follows their keys there, the sha256 of the text itself.
_parts_of: dict[str, tuple[str, str]] = {}
#: The entries read or made in this process, by sha256.
_entries: dict[str, _Entry] = {}
#: What each reading made of a text no call imports, as JSON, by the reading's key and the text: for this process only.
_made: dict[tuple[str, str], str] = {}
#: The keys a late reading added to each entry, saved as the process ends.
_late: dict[str, set[str]] = {}
#: Whether the folders of other versions were removed in this process.
_pruned = False


def key_of(name: str, options: dict[str, Any]) -> str:
    """The key of a reading asked with `options`."""
    return name + json.dumps(options, sort_keys=True)


def kept(name: str, *, variants: tuple[dict[str, Any], ...] = ({},), encode: Callable[[Any], Any] = _same,
         decode: Callable[[Any], Any] = _same, late: bool = False,
         unless: Callable[[str], bool] | None = None) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """A decorator for a reading of a code's text alone: for a text a call imports, the reading is taken from what was
    kept, else made and kept. `encode` turns what the reading gives into JSON, `decode` turns it back; a value `encode`
    cannot turn into JSON is not kept (the reading is made each time). `variants` are the options `fill` asks it with;
    a `late` reading, whose options only its caller knows, is made where it is first asked and saved as the process
    ends (its `variants` are empty). A reading of a code `unless` says went by the call being judged is not kept."""

    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        def once(code: str, options: dict[str, Any]) -> Any:
            """The reading of a text no call imports, made once: each asker gets values of its own, as from a kept one."""
            asked = key_of(name, options), code
            if (made := _made.get(asked)) is not None:
                return decode(json.loads(made))
            result = function(code, **options)
            if unless is None or not unless(code):
                with contextlib.suppress(TypeError, ValueError):
                    _made[asked] = json.dumps(encode(result))
            return result

        @functools.wraps(function)
        def inner(code: str, **options: Any) -> Any:
            digest, within = _digests.get(code), ""
            if digest is None:
                if code not in _parts_of:
                    return once(code, options)
                digest, within = _parts_of[code]
            entry = _entry(digest)
            key = key_of(name, options) + within
            if key in entry.values:
                try:
                    return decode(entry.values[key])
                except (TypeError, ValueError, KeyError, IndexError):
                    pass
            result = function(code, **options)
            if unless is not None and unless(code):
                return result
            try:
                entry.values[key] = json.loads(json.dumps(encode(result)))
                entry.changed = True
                if late:
                    _late.setdefault(digest, set()).add(key)
                    _save_late_at_exit()
            except (TypeError, ValueError):
                pass
            return result

        _readers.append((inner, _Reader(name, variants)))
        return inner

    return decorate


@functools.cache
def _load_late_readers() -> None:
    for name in LATE_READERS:
        importlib.import_module(name)


def remember(text: str) -> bool:
    """Take `text` as one a call imports, so that its kept readings are used from now on. Whether they are all kept
    already (what `fill` makes), that is whether the text costs no more than reading them back."""
    import apart_addresses   # as guard_places (_root): a reader that only imports this needs no shared folder
    import escaped_dollars

    # a kept reading splits no line, so the text is looked at here
    escaped_dollars.imported(text, lambda: apart_addresses.python_literals(text)[0])
    _load_late_readers()
    if text not in _digests:
        _digests[text] = _sha256(text)
    entry = _entry(_digests[text])
    return all(key in entry.values for _, reader in _readers for key in reader.keys())


def derived(text: str, *, of: str) -> None:
    """Where a call imports `of`, keep the late readings of `text`, which was put together from it, with what is kept
    of `of`, under the sha256 of `text` itself: so what else went into it does not matter."""
    if of in _digests:
        _parts_of[text] = (_digests[of], "@" + _sha256(text))


def _sha256(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def fill(text: str) -> None:
    """Make every kept reading of `text` (a text `remember` was told) and save them. A reading that fails is left to
    the reader of the call, which meets the same failure where it asks."""
    for function, reader in _readers:
        for variant in reader.variants:
            try:
                function(text, **variant)
            except Exception:   # noqa: BLE001 -- only made ahead: the call that needs it asks again and fails as it does
                continue
    _save(_digests[text])


def _entry(digest: str) -> _Entry:
    """What is kept under `digest`: an entry that is not there, or cannot be read, is an empty one."""
    found = _entries.get(digest)
    if found is not None:
        return found
    try:
        values = json.loads(_file(digest).read_text(encoding="utf-8"))["readings"]
        if not isinstance(values, dict):
            raise ValueError("readings are not a table")
    except (OSError, ValueError, KeyError, TypeError):
        values = {}
    found = _entries[digest] = _Entry(values)
    return found


def _save(digest: str) -> None:
    """Keep the entry of `digest` for the next call. A place that cannot be written leaves the reading made each time."""
    entry = _entry(digest)
    if entry.changed and _write(digest, entry.values):
        entry.changed = False


def _write(digest: str, values: dict[str, Any]) -> bool:
    """Whether `values` were put in the place of what is kept under `digest`, as one file."""
    place = _file(digest)
    try:
        _prune()
        place.parent.mkdir(parents=True, exist_ok=True)
        temporary = place.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(json.dumps({"readings": values}), encoding="utf-8")
        os.replace(temporary, place)
    except OSError:
        return False
    return True


@functools.cache
def _save_late_at_exit() -> None:
    import atexit   # loaded only where a late reading is made

    atexit.register(_save_late)


def _save_late() -> None:
    """Add to what is kept the late readings of this process, which no `fill` follows: to what lies there now, and no
    other reading this process made."""
    for digest, keys in _late.items():
        values = _entry(digest).values
        try:
            held = json.loads(_file(digest).read_text(encoding="utf-8"))["readings"]
            _write(digest, {**held, **{key: values[key] for key in keys}})
        except (OSError, ValueError, KeyError, TypeError):
            _write(digest, {key: values[key] for key in keys})


def _file(digest: str) -> Path:
    return _folder() / f"{digest}.json"


def _folder() -> Path:
    return _root() / version()[:VERSION_NAME_LENGTH]


def _root() -> Path:
    """The folder of every version's kept readings. guard_places is loaded here, where it is used: a reader that only
    imports a module carrying `kept` (code_walks, read without the shared folder on its path) needs none of it."""
    import guard_places

    return guard_places.text_reads_folder()


def _prune() -> None:
    """Remove the folders of the other versions nothing was written to for UNWRITTEN_S, once in a process, before the
    first entry of this one is written."""
    global _pruned
    if _pruned:
        return
    _pruned = True
    import shutil

    own, root = _folder(), _root()
    if not root.is_dir():
        return
    oldest = time.time() - UNWRITTEN_S
    for other in root.iterdir():
        if other == own or len(other.name) != VERSION_NAME_LENGTH or not other.is_dir():
            continue
        try:
            is_left = other.stat().st_mtime < oldest
        except OSError:     # removed by another call meanwhile
            continue
        if is_left:
            shutil.rmtree(other, ignore_errors=True)


@functools.cache
def version() -> str:
    """The hash of what the kept readings were made on: the files of the guard they run on, the Python, the home and
    the folder of temporary files, and whether this is the second judgement of a call (escaped_dollars.AGAIN), which
    reads lines otherwise: its readings are kept apart, so the first judgement meets none of them."""
    import hashlib

    import escaped_dollars

    digest = hashlib.sha256()
    temporary = "\0".join(os.environ.get(name, "") for name in TEMPORARY_VARIABLES)
    again = os.environ.get(escaped_dollars.AGAIN, "")
    digest.update(f"{sys.version}\0{Path.home()}\0{temporary}\0{again}\0".encode())
    for folder in _guard_folders():
        for path in _versioned_files(folder):
            digest.update(str(path.relative_to(folder)).encode() + b"\0")
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _guard_folders() -> tuple[Path, Path]:
    """The hook's folder and the shared one, where the readings and their tables are."""
    import guard_places

    return Path(__file__).resolve().parent, Path(guard_places.__file__).resolve().parent


def _versioned_files(folder: Path) -> Iterable[Path]:
    for where, names, files in os.walk(folder):
        names[:] = sorted(name for name in names if name != "__pycache__" and not name.startswith("."))
        for name in sorted(files):
            if name.endswith(VERSIONED_ENDINGS):
                yield Path(where, name)
