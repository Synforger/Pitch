"""Which file a program's name runs, as shutil.which tells it, without loading shutil: it brings the modules of
the archive formats with it, some milliseconds of every git hook. Used by
agent-hooks/claude-code/looked_files.py and scanners/secrets/_internal/gitleaks_run.py.
"""

from __future__ import annotations

import os
import sys


def which(name: str) -> str | None:
    """The file `name` runs: the first in the folders of PATH that is a file and may be run, or, for a name that
    says its folder, that one; None where there is none."""
    if sys.platform == "win32":     # which names a program is found under there is more than this reads
        import shutil
        return shutil.which(name)
    folder, base = os.path.split(name)
    if folder:
        folders = [folder]
    else:
        path = os.environ.get("PATH")
        if path is None:
            try:
                path = os.confstr("CS_PATH")
            except (AttributeError, ValueError):
                path = os.defpath
        if not path:    # an empty PATH holds no folder, while an empty entry of one is the folder run in
            return None
        folders = path.split(os.pathsep)
    for one in folders:
        found = os.path.join(one, base)
        if os.path.exists(found) and os.access(found, os.F_OK | os.X_OK) and not os.path.isdir(found):
            return found
    return None
