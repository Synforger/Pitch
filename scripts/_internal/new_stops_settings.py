"""The settings a count swaps for the version after the change: `--after-settings <folder>`.

Used by `new_stops.py`; after_notices.py and shadow_settings.py use its private folder and its names. The settings of
the machine are not written and the guard is not pointed at another folder of settings, which would move every place it knows the settings by. Only the exported tree of the version after, a folder
thrown away with the count, is changed: its `setting()` answers with the staged file for the names the folder holds.
A setting the tables of private documents are made with also gives each version a copy of the cache (new_stops_cache.py).
"""
from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import new_stops_cache  # noqa: E402
import new_stops_signals  # noqa: E402
import new_stops_versions  # noqa: E402

#: Where a version keeps its table of settings, and the one line of it the count changes.
PLACES_FILE = Path("_common/guard_places.py")
SETTING_LINE = "def setting(name: str) -> Path:"
TABLE_NAME = "SETTINGS"
#: Where a version names a settings file without reading it: the key a write of a tier's boundary takes, which the
#: operator's grant is held to. By the setting whose swap would move it; there it stays the machine's file.
KEY_FILE = Path("agent-hooks/claude-code/boundary_keys.py")
KEY_LINES = {
    "areas.txt": '    machine = [guard_places.setting("areas.txt")]',
    "areas": '    return [guard_places.setting("areas") / name / "areas.txt" for name in names]',
}
#: The settings the scan of private documents makes its tables with: swapping one makes the scan write other tables.
TABLE_SETTINGS = frozenset({"areas.txt", "areas", "allow.txt", "ignore.txt", "background.txt", "patterns"})
#: A file a file browser leaves in any folder, which is no setting.
IGNORED_NAMES = frozenset({".DS_Store"})


class SettingsError(Exception):
    """A folder of settings that cannot be swapped in; the message says why."""


def settings_of(tree: Path) -> set[str]:
    """The names of the settings the version in the tree has."""
    try:
        syntax = ast.parse((tree / PLACES_FILE).read_text(encoding="utf-8"))
    except OSError:
        raise SettingsError(f"the version after has no {PLACES_FILE}: nothing is counted") from None
    for node in syntax.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == TABLE_NAME
                                                for target in node.targets):
            return set(ast.literal_eval(node.value))
    raise SettingsError(f"the version after has no table {TABLE_NAME} in {PLACES_FILE}: nothing is counted")


def swapped_names(folder: Path, tree: Path) -> list[str]:
    """The settings the folder holds, by name; a name the version after has no setting of is refused, unread."""
    if not folder.is_dir():
        raise SettingsError(f"{folder} is no folder of settings")
    names = sorted(entry.name for entry in folder.iterdir() if entry.name not in IGNORED_NAMES)
    unknown = sorted(set(names) - settings_of(tree))
    if unknown:
        raise SettingsError(f"not a setting of the version after: {', '.join(unknown)}")
    return names


def real_setting(tree: Path, name: str) -> Path:
    """Where the version in the tree (not yet changed) finds a setting on this machine."""
    done = subprocess.run([sys.executable, str(tree / PLACES_FILE), name], capture_output=True, text=True, check=True)
    return Path(done.stdout.strip())


def stage(folder: Path, names: list[str], tree: Path, staged: Path) -> None:
    """Put what the version after reads in place of each named setting under `staged`. A setting that is a folder is
    the machine's folder with the given files laid over it. A given file is written anew, so that its time is now:
    the scan of private documents makes its tables again only for a setting newer than they are."""
    for name in names:
        source = folder / name
        if source.is_dir():
            real = real_setting(tree, name)
            if real.is_dir():
                shutil.copytree(real, staged / name)
            shutil.copytree(source, staged / name, dirs_exist_ok=True, copy_function=shutil.copyfile)
        else:
            shutil.copyfile(source, staged / name)


def read_staged(tree: Path, staged: Path) -> None:
    """Make `setting()` of the version in the tree answer with the staged file for the names `staged` holds."""
    new_stops_versions.replace_line(tree, PLACES_FILE, SETTING_LINE, "\n".join([
        SETTING_LINE,
        f"    staged = Path({str(staged)!r}) / name",
        f"    if name in {TABLE_NAME} and staged.exists():",
        "        return staged",
        "    return _real_setting(name)",
        "",
        "",
        "def _real_setting(name: str) -> Path:",
    ]))


def keep_keys(tree: Path, names: list[str]) -> None:
    """Where the version in the tree names a swapped settings file as a key, have it name the machine's."""
    for name in sorted(set(names) & set(KEY_LINES)):
        line = KEY_LINES[name]
        new_stops_versions.replace_line(tree, KEY_FILE, line, line.replace(".setting(", "._real_setting("))


@contextmanager
def private_folder() -> Iterator[Path]:
    """A folder only the owner reads, removed when the block ends; the removal is not cut short by a signal."""
    folder = Path(tempfile.mkdtemp(prefix="new-stops-private-"))
    try:
        yield folder
    finally:
        with new_stops_signals.signals_not_heard():
            shutil.rmtree(folder)


@contextmanager
def swapped_settings(before_tree: Path, after_tree: Path, folder: Path | None) -> Iterator[None]:
    """While the block runs, the version after reads the settings the folder holds in place of the machine's."""
    names = swapped_names(folder, after_tree) if folder is not None else []
    if folder is None or not names:
        yield
        return
    # A setting of an area names the area and its people.
    with private_folder() as private:
        staged = private / "settings"
        staged.mkdir()
        stage(folder, names, after_tree, staged)
        read_staged(after_tree, staged)
        keep_keys(after_tree, names)
        if TABLE_SETTINGS.isdisjoint(names):
            yield
            return
        with new_stops_cache.copied_caches([before_tree, after_tree], private):
            yield
