"""The settings of the machine, copied into the disposable copy of after-notices and moved to it.

Used by after_notices.py. The settings are read and never written. `--after-settings` lays a folder's files over the
copy by their flat names, as new-stops.sh does (new_stops_settings.py).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
import after_notices_relocation  # noqa: E402
import guard_places  # noqa: E402
import new_stops_settings  # noqa: E402
from shadow_machine import ShadowMachine  # noqa: E402

#: The settings files that list folders whose documents the scan reads.
FOLDER_LISTS = frozenset({"areas.txt", "ignore.txt", "background.txt", "public.txt", "boundary.txt"})
#: What is not copied: the switch that turns the guard off, and what a file browser leaves.
LEFT_OUT = ("agent-off", ".DS_Store")
#: Lists the tiers' boundary.txt files of a version.
TIER_FILES_PROGRAM = """
import json, sys
sys.path[:0] = [sys.argv[1] + "/_common", sys.argv[1] + "/scanners/corpus/_internal"]
import tier_files
print(json.dumps([str(path) for path in tier_files.files()]))
"""
GIT_SETTINGS = (".gitconfig", ".config/git")


def copy(source: Path, target: Path) -> None:
    """Copy a file, or a folder laid over what is there, as contents and never as links."""
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*LEFT_OUT),
                        ignore_dangling_symlinks=True, copy_function=shutil.copyfile)
    elif source.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def tier_files_of(tree: Path, scratch: Path) -> list[Path]:
    """The tiers' boundary.txt files of the machine, as the version finds them; none for a version without tiers."""
    if guard_places.platform_root() is None or not (tree / "scanners/corpus/_internal/tier_files.py").is_file():
        return []
    # The list it keeps goes beside marks of its own under `scratch`, not the machine's.
    done = subprocess.run([sys.executable, "-c", TIER_FILES_PROGRAM, str(tree)], capture_output=True, text=True,
                          env={**os.environ, "AREA_GUARD_STATE": str(scratch / "marks")}, check=True)
    return [Path(path) for path in json.loads(done.stdout)]


def move(path: Path, shadow: ShadowMachine) -> None:
    """Rewrite one copied settings file so that it names the copy. A file that is no text is left as it is."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return
    root = str(shadow.files)
    if path.name in FOLDER_LISTS:
        moved = after_notices_relocation.with_both(text, shadow.real_homes[-1], root)
    else:
        moved = after_notices_relocation.relocated(text, shadow.real_homes, root)
    if moved != text:
        path.write_text(moved, encoding="utf-8")


def fill(shadow: ShadowMachine, tree: Path, after_settings: Path | None, boundaries: list[Path]) -> None:
    """Put the machine's settings, the tiers' `boundaries` and what else a hook judges by into the copy."""
    settings = guard_places.settings_folder()
    words = guard_places.words_folder()
    copy(settings, shadow.path_of(settings))
    copy(words, shadow.path_of(words))
    if after_settings is not None:
        for name in new_stops_settings.swapped_names(after_settings, tree):
            copy(after_settings / name, shadow.path_of(new_stops_settings.real_setting(tree, name)))
    for boundary in boundaries:
        copy(boundary, shadow.path_of(boundary))
    # The word lists hold words, not places: they stay as they are.
    words_copy = shadow.path_of(words)
    for path in [*shadow.path_of(settings).rglob("*"), *map(shadow.path_of, boundaries)]:
        if path.is_file() and words_copy not in path.parents:
            move(path, shadow)
    for name in GIT_SETTINGS:
        copy(Path.home() / name, shadow.home / name)
    agents = guard_places.agents_folder()
    if agents is not None:
        shadow.path_of(agents).mkdir(parents=True, exist_ok=True)
