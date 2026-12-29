#!/usr/bin/env python3
"""The entry guard's hook file (Claude Code PreToolUse): it runs area_guard.py beside it, which judges.

The settings entry, the copy of fail_closed.py and the tools run this file. Python keeps no bytecode of the file it
is started with, so the whole guard in this file was compiled again on every tool call; imported, it is compiled once
after each change of it. A caller that wants the guard's parts loads area_guard.py.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# A caller that loads this file by its path may have named it as the guard beside it is named (fail_closed.py does),
# and the import below would hand this file back.
if getattr(sys.modules.get("area_guard"), "__file__", None) == __file__:
    del sys.modules["area_guard"]
from area_guard import main  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(main())
    # A settings entry that names this file: a call it cannot judge is refused unless it only reads.
    import fail_closed

    sys.exit(fail_closed.run(main, Path(__file__).resolve().parents[2]))
