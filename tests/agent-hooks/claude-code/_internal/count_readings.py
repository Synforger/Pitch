"""Judges one call with the guard's hook and prints how often it read a command line: for what the
line writes, for its heredocs, and for the code it sends from. Called by written-files.bats, which holds
the three counts to the number of scripts a call runs, not to the commands in them or the times each runs.

The hook's file has a name no `import` takes, so it is loaded by its path.

usage: count_readings.py <area-guard.py>    (the PreToolUse event on stdin)
"""
from __future__ import annotations

import collections
import contextlib
import importlib.util
import io
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType


def main(hook: str) -> int:
    sys.path.insert(0, str(Path(hook).parent))
    spec = importlib.util.spec_from_file_location("area_guard", hook)
    guard = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = guard
    spec.loader.exec_module(guard)

    from calls import line_writes

    counts: collections.Counter[str] = collections.Counter()
    _count(line_writes, "_steps", counts)          # once for each reading of a line's writes
    _count(guard, "opened_heredocs", counts)       # once for each reading of a line's heredocs
    _count(guard.outgoing_module(), "code_sends", counts)   # once for each reading of the sends of a line's code
    sys.argv = [hook]      # the guard's own main reads them: with a word more it prints its usage and judges nothing
    with contextlib.redirect_stdout(io.StringIO()):
        status = guard.main()
    if status or not all(counts[name] for name in ("_steps", "opened_heredocs", "code_sends")):
        print(f"the call was not judged: main gave {status}, counts {dict(counts)}", file=sys.stderr)
        return 1
    print(counts["_steps"], counts["opened_heredocs"], counts["code_sends"])
    return 0


def _count(module: ModuleType, name: str, counts: collections.Counter[str]) -> None:
    real: Callable = getattr(module, name)

    def counted(*args: object, **kwargs: object) -> object:
        counts[name] += 1
        return real(*args, **kwargs)

    setattr(module, name, counted)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
