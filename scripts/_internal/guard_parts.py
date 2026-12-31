"""Load every part the entry guard leaves until a call asks for it, and say which cannot be loaded.

scripts/_internal/guard_alive.py runs it apart, as it loads none of the code it checks: the call it probes with
asks for none of these parts, so a broken one would refuse the calls that do and leave the probe refused as ever.

    python3 guard_parts.py <the entry guard's file>

Prints a JSON list of [name, kind of error], empty when all load, and ends 0. Ends otherwise when the guard itself
cannot be loaded.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType


def load_guard(hook: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("area_guard", hook)
    guard = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = guard
    spec.loader.exec_module(guard)
    return guard


def unloadable(guard: ModuleType) -> list[tuple[str, str]]:
    """The parts of a loaded guard that cannot be loaded, each with the kind of its error."""
    import later    # the guard's own, on the path it has just put

    faults: list[tuple[str, str]] = []

    def attempt(name: str, load: Callable[[], object]) -> None:
        try:
            load()
        except (Exception, later.PartNotLoaded) as error:
            faults.append((name, type(error.__cause__ or error).__name__))

    # the two the guard loads by their path: each places parts of its own
    attempt("outgoing", guard.outgoing_module)
    attempt("corpus-scan", guard.corpus_module)
    tried: set[str] = set()
    # a part that loads may place more parts
    while waiting := [name for name in later.placed_modules() if name not in tried]:
        for name in waiting:
            tried.add(name)
            attempt(name, lambda: importlib.import_module(name))
    for pattern, flags in later.placed_patterns():
        attempt(f"the pattern {pattern[:40]!r}", lambda: re.compile(pattern, flags))
    return faults


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        print("usage: guard_parts.py <the entry guard's file>", file=sys.stderr)
        return 2
    print(json.dumps(unloadable(load_guard(Path(arguments[0])))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
