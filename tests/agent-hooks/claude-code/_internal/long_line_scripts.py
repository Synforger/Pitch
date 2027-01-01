"""Writes the stand-ins for the four scripts of a long command line into a repository, each about as large as the one
it stands for: three of bash (158, 45 and 429 lines) and one of Python (162 lines). Called by judgement-time.bats.

The bash parts set and set again variables, loop over what git lists, read substitutions, carry comments and remove a
folder of their own, which is what costs the guard's reading of a script. One of the three is made of loops a file is
fed to, each calling a function for what it reads: a guard that reads the whole script again for each command of such a
loop takes several times as long on it. An assignment in that place costs nothing of the kind.

usage: long_line_scripts.py <repository>
"""
from __future__ import annotations

import sys
from pathlib import Path

HEAD = """#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="$(mktemp -d)"
trap 'rm -rf "$OUT"' EXIT
FAIL=0
"""
PART = """
# What part@ keeps: each page it names is one git holds, and each link of its index
# leads somewhere. A page that went away is told by this run, not by its next reader.
check_@() {
    local dir="$ROOT/src/part@" file count=0 missing=0
    # only what git holds: a file nobody added is not a page yet
    for file in $(git -C "$ROOT" ls-files "src/part@/*.md"); do
        [ -f "$ROOT/$file" ] || continue
        if grep -qE '^(title|name):' "$ROOT/$file"; then count=$((count + 1)); fi
    done
    # the links, as the index writes them
    sed -n 's/^link: //p' "$dir/index.md" 2>/dev/null >> "$OUT/seen-@.txt" || missing=1
    dir="$OUT/part@"
    # nothing named is worth a line and no failure of the run
    if [ "$count" -eq 0 ]; then
        echo "WARN part@: nothing named in $dir" >&2
        FAIL=1
    fi
    echo "OK part@ $count ($missing)"
}
check_@
"""
#: A function the loops of a check call for each finding.
SAY = """
say() {
    echo "FAIL $*"
    FAIL=1
}
"""
#: One check: what it found is listed into a file, and the file is fed to a loop that says each finding.
LOOP_HEAD = """
# What check@ found, a file a line.
git -C "$ROOT" ls-files "src/check@/*" > "$OUT/check-@.txt"
while IFS= read -r file; do
    [ -z "$file" ] && continue
"""
LOOP_CALL = '    say "check@: $file: $found"\n'
LOOP_END = 'done < "$OUT/check-@.txt"\n'
CALLS_IN_LOOP = 40
PYTHON_HEAD = """#!/usr/bin/env python3
from __future__ import annotations

import fnmatch
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def picked(rows: list[str], changed: list[str]) -> list[str]:
    found = []
    for source, _, test in (row.partition("|") for row in rows):
        if any(fnmatch.fnmatch(path, source.strip()) for path in changed):
            found.append(test.strip())
    return found
"""
PYTHON_PART = """

def named_@(changed: list[str]) -> list[str]:
    table = ROOT / "tests" / "part@.txt"
    if not table.is_file():
        return []
    rows = table.read_text(encoding="utf-8").splitlines()
    return picked(rows, changed)
"""
PYTHON_TAIL = """

def main() -> int:
    listed = subprocess.run(["git", "-C", str(ROOT), "diff", "--name-only"], capture_output=True, text=True, check=True)
    changed = listed.stdout.split()
    names = [name for at in range(%d) for name in globals()[f"named_{at}"](changed)]
    print("\\n".join(names) if "--line" not in sys.argv else " ".join(names))
    return 0


if __name__ == "__main__":
    sys.exit(main())
"""
#: (the file, how many parts of bash give it about the lines of the script it stands for)
BASH = ((".tooling/local-ci/synced-paths-check.sh", 7), (".tooling/local-ci/shipped-text-check.sh", 2))
#: (the file made of loops, how many of them)
LOOPS = ("src/.tooling/docs-check/docs-check.sh", 6)
PYTHON = (".tooling/runners/select_tests.py", 17)


def main(repository: str) -> int:
    for name, parts in BASH:
        written = HEAD + "".join(PART.replace("@", str(at)) for at in range(parts)) + '\nexit "$FAIL"\n'
        _write(Path(repository) / name, written)
    name, loops = LOOPS
    check = LOOP_HEAD + LOOP_CALL * CALLS_IN_LOOP + LOOP_END
    written = HEAD + "found=0\n" + SAY + "".join(check.replace("@", str(at)) for at in range(loops)) + '\nexit "$FAIL"\n'
    _write(Path(repository) / name, written)
    name, parts = PYTHON
    written = PYTHON_HEAD + "".join(PYTHON_PART.replace("@", str(at)) for at in range(parts)) + PYTHON_TAIL % parts
    _write(Path(repository) / name, written)
    return 0


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
