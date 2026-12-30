"""The keys that may pass: `secret-allow.txt`, a setting of the guard (a test's fake keys).

One line each, `<print or file pattern> # why`. A print (`fp:` and 16 hex digits, as a refusal shows it)
names one line of text; a file pattern (a glob, `*` crossing folders) names files. A line without a
reason is broken: it lets nothing through, and is said on stderr. No setting inside the scanned
repository is read.
"""
from __future__ import annotations

import fnmatch
import os
import re
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "_common"))
import guard_places  # noqa: E402

TABLE = "secret-allow.txt"
PRINT = re.compile(r"fp:[0-9a-f]{16}")


class Allowed(NamedTuple):
    prints: frozenset[str]
    patterns: tuple[str, ...]


def load() -> Allowed:
    """What the machine's table lets through; nothing when it has none or it cannot be read."""
    table = guard_places.setting(TABLE)
    try:
        lines = table.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return Allowed(frozenset(), ())
    except (OSError, ValueError):
        sys.stderr.write(f"secret-scan: {table} cannot be read, so it lets nothing through\n")
        return Allowed(frozenset(), ())
    prints, patterns = set(), []
    for number, line in enumerate(lines, 1):
        entry, _, reason = line.partition("#")
        entry = entry.strip()
        if not entry:
            continue
        if not reason.strip() or len(entry.split()) != 1:
            sys.stderr.write(f"secret-scan: {table}:{number}: not `<print or file pattern> # why`, "
                             f"so it lets nothing through\n")
        elif PRINT.fullmatch(entry):
            prints.add(entry)
        else:
            patterns.append(os.path.expanduser(entry))
    return Allowed(frozenset(prints), tuple(patterns))


def allows(allowed: Allowed, print_: str, path: str | None) -> bool:
    """Whether a finding with this print, in the file `path` (None: no file, a body or a message), passes."""
    if print_ in allowed.prints:
        return True
    return path is not None and any(fnmatch.fnmatchcase(os.path.expanduser(path), pattern)
                                    for pattern in allowed.patterns)
