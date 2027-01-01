#!/usr/bin/env bats
# Every Python file of the guard: a name that a class or a file defines twice keeps only the later one, and what
# called the earlier one is answered by the other without a word.

load ../_internal/helpers

# defined_twice <folder> — each function or class that a class or file under the folder defines again in the same
# body, as `<file>:<line>: <name>`. A decorator that is meant to take a name again (a property's setter, `overload`,
# a dispatcher's `register`) makes no second definition.
defined_twice() {
    python3 - "$1" <<'PY'
import ast
import sys
from pathlib import Path

AGAIN = {"setter", "getter", "deleter", "overload", "register"}
DEFINES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def takes_again(node):
    called = (each.func if isinstance(each, ast.Call) else each for each in node.decorator_list)
    return any(getattr(each, "attr", getattr(each, "id", None)) in AGAIN for each in called)


root, read = Path(sys.argv[1]), 0
for path in sorted(root.rglob("*.py")):
    tree, read = ast.parse(path.read_text(encoding="utf-8")), read + 1
    for holder in (tree, *(node for node in ast.walk(tree) if isinstance(node, ast.ClassDef))):
        seen = set()
        for node in holder.body:
            if isinstance(node, DEFINES):
                if node.name in seen and not takes_again(node):
                    print(f"{path.relative_to(root)}:{node.lineno}: {node.name}")
                seen.add(node.name)
sys.exit(0 if read else "no Python file was read")
PY
}

@test "defined once: no class or file of the guard defines one name twice" {
    run defined_twice "${GUARD_ROOT}"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [ -z "${output}" ] || { echo "defined again, which drops the earlier one: ${output}"; return 1; }
}

@test "defined once: a second method or function is named, a setter and the same name in another class are not" {
    mkdir "${BATS_TEST_TMPDIR}/code"
    cat > "${BATS_TEST_TMPDIR}/code/a.py" <<'PY'
class Reader:
    def read(self, call): ...
    @property
    def size(self): ...
    @size.setter
    def size(self, value): ...
    def read(self, node): ...


class Writer:
    def read(self): ...


def top(): ...
def top(): ...
PY
    run defined_twice "${BATS_TEST_TMPDIR}/code"
    [ "${status}" -eq 0 ] || { echo "${output}"; return 1; }
    [ "${output}" = $'a.py:15: top\na.py:7: read' ] || { echo "${output}"; return 1; }
}
