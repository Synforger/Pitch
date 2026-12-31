"""The disposable copy of a machine that a version's hooks judge in: where it keeps the machine's files, and the
environment a hook is run with.

Used by after_notices.py, shadow_settings.py, shadow_repositories.py and after_notices_replay.py. A path of the
machine is kept under `files/` by its full name, and the home folder, the platform's root and the folder of settings
of a hook point there, so that nothing a hook writes, marks or caches is the machine's.
"""
from __future__ import annotations

import os
import site
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import new_stops_replay  # noqa: E402

#: The variables that name one place of the guard; one that is set is moved into the copy.
PLACE_VARIABLES = ("AGENT_PLATFORM_ROOT", "GUARD_CONFIG_DIR", "ANON_TRUTH_PATH", "XDG_CONFIG_HOME")


class ShadowMachine:
    """A disposable copy of the places the guard judges by, under one private folder."""

    def __init__(self, folder: Path, *, cache: Path) -> None:
        """Make the copy's folders under `folder`; its hooks read the tables of private documents from `cache`."""
        folder = folder.resolve()
        self.files = folder / "files"
        self.marks = folder / "state" / "marks"
        self.cache = cache.resolve()
        self.temporary = folder / "tmp"
        #: The spellings of the machine's home folder, the resolved one last.
        self.real_homes = [str(Path.home()), os.path.realpath(Path.home())]
        self.home = self.path_of(Path.home())
        for each in (self.home, self.marks, self.temporary):
            each.mkdir(parents=True, exist_ok=True)

    def path_of(self, real: str | Path) -> Path:
        """Where the copy keeps a path of the machine. Links and `..` are resolved first, so no path leads out."""
        return self.files / os.path.realpath(os.path.expanduser(real)).lstrip(os.sep)

    def environment(self, work_folder: str | None = None) -> dict[str, str]:
        """The environment of a hook run in the copy, with the session's work folder when the guard kept one."""
        environment = new_stops_replay.trial_environment(None)
        for name in PLACE_VARIABLES:
            if environment.get(name):
                environment[name] = str(self.path_of(environment[name]))
        github = Path(environment.get("GH_CONFIG_DIR") or Path.home() / ".config/gh")
        if github.is_dir():
            environment["GH_CONFIG_DIR"] = str(github)
        environment.update({
            "HOME": str(self.home),
            "PYTHONUSERBASE": site.getuserbase(),
            "TMPDIR": str(self.temporary),
            "AREA_GUARD_STATE": str(self.marks),
            "GUARD_CORPUS_CACHE": str(self.cache),
            # A file is gone again once its call is judged, so one that cannot be read is told at once.
            "GUARD_HANDED_SETTLE_S": "0",
            # A call's looks are made in front of it, so that its answer holds what they found.
            "GUARD_LOOK_IN_FRONT": "1",
        })
        if work_folder:
            environment["GUARD_WORK_FOLDER"] = str(self.path_of(work_folder))
        return environment
