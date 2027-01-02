#!/usr/bin/env python3
"""Run one of the guard's scripts as `python3 <script> [argument ...]` would, compiling it once.

python3 compiles the script it is named every time it runs, and a push names several: corpus-scan.py alone takes
some 50 ms of CPU to compile, twice a push. Here the compiled form is kept the way a module's is, in the
__pycache__ beside the source, which lies in the guard's clone where only the guard writes; it is compiled anew
where the source changed, the Python is another one, or what is kept cannot be read or written.

Only a script inside this guard runs. The entry guard does not read the guard's own programs, so a file from
anywhere else run through here would run unread.

Called by the git hooks (pre-commit, pre-push) and scanners/words/anon-audit-deep.sh.
"""

import os
import sys
from importlib.machinery import SourceFileLoader

GUARD = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def run(script: str) -> None:
    real = os.path.realpath(script)
    if os.path.commonpath([GUARD, real]) != GUARD:
        sys.exit(f"run_compiled: {script} is not a script of the guard in {GUARD}")
    del sys.argv[0]
    # what `python3 <script>` puts first in the search for imports: the script's folder, links followed (and no
    # folder at all where Python is told to add none)
    if not getattr(sys.flags, "safe_path", False):
        sys.path[0] = os.path.dirname(real)
    # beside the source, never where a variable of the caller (PYTHONPYCACHEPREFIX) names
    sys.pycache_prefix = None
    loader = SourceFileLoader("__main__", os.path.abspath(script))
    try:
        code = loader.get_code("__main__")
    except Exception:   # what is kept cannot be read: compiled from the source, as python3 does
        code = loader.source_to_code(loader.get_data(loader.path), loader.path)
    module = type(sys)("__main__")
    module.__file__ = loader.path
    module.__builtins__ = __builtins__
    sys.modules["__main__"] = module
    exec(code, module.__dict__)


if __name__ == "__main__":
    run(sys.argv[1])
