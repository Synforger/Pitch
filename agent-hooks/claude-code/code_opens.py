"""The files a piece of code opens to read, by the names it spells out.

`outgoing.py` asks this of code that sends: what such code reads may be what it sends, so those files are held
to the same scans as a body. Only the code's text is judged here; no file is read.

Python is parsed: `open` and its kin (`io`, `codecs`, `gzip`, `bz2`, `lzma`, `tarfile`, `zipfile.ZipFile`) and
a path's `open` / `read_text` / `read_bytes`, their names followed through plain assignments, `os.path` and
`pathlib`. Another language's quoted strings are taken as the names it may open.
"""

from __future__ import annotations

import ast
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple, TypeVar

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
from later import later_pattern  # noqa: E402
from syntax_trees import parsed, walked  # noqa: E402

#: The calls whose first argument names a file they open.
OPENERS = frozenset({"open", "io.open", "codecs.open", "gzip.open", "bz2.open", "lzma.open", "tarfile.open",
                     "zipfile.ZipFile"})
#: The methods of a path that read it.
READING_METHODS = frozenset({"read_text", "read_bytes"})
#: The names a path is made with.
PATH_MAKERS = frozenset({"Path", "PurePath", "PosixPath", "pathlib.Path", "pathlib.PurePath", "pathlib.PosixPath"})
#: Calls that give back the path they are handed, spelled another way.
SAME_PATH = frozenset({"str", "os.fspath", "os.path.abspath", "os.path.realpath", "os.path.normpath"})
#: Methods that give back the path they are asked on.
SAME_METHODS = frozenset({"expanduser", "resolve", "absolute"})
#: How another language reads a whole file.
OTHER_READS = later_pattern(r"readFileSync|readFile\s*\(|createReadStream|File\.(?:read|open|binread)|file_get_contents")
T = TypeVar("T")
QUOTED = re.compile(r"""(['"])((?:(?!\1)[^\n\\]){1,400})\1""")


class Opened(NamedTuple):
    paths: tuple[str, ...]      # as the code spells them: absolute, or relative to the folder it runs in
    untold: bool                # it opens a file to read whose name it does not spell out


def opened(code: str, *, python: bool, script: str | None = None) -> Opened:
    """What `code` opens to read. `script` is the file the code was read from, which `__file__` stands for."""
    if python:
        try:
            tree = parsed(code)
        except (SyntaxError, ValueError):
            return Opened((), False)
        return _Python(tree, script).opened()
    spelled = tuple(dict.fromkeys(found.group(2) for found in QUOTED.finditer(code)))
    return Opened(spelled, bool(OTHER_READS.search(code)) and not any("/" in s or "." in s for s in spelled))


def dotted(node: ast.AST) -> str:
    """`a.b.c` for a name or an attribute of names, else ""."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    return ".".join([node.id, *reversed(parts)])


def _writes_only(mode: ast.AST | None) -> bool:
    """Whether a mode opens a file to write it and never to read it."""
    return isinstance(mode, ast.Constant) and isinstance(mode.value, str) \
        and any(letter in mode.value for letter in "wax") and "+" not in mode.value


class _Python:
    def __init__(self, tree: ast.Module, script: str | None) -> None:
        self._nodes = walked(tree)
        self._script = script
        self._given: dict[str, list[ast.AST]] = {}
        for node in self._nodes:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                self._given.setdefault(node.targets[0].id, []).append(node.value)
        self._resolving: set[str] = set()

    def opened(self) -> Opened:
        paths: list[str] = []
        untold = False
        for node in self._nodes:
            if not isinstance(node, ast.Call):
                continue
            target = self._read_target(node)
            if target is None:
                continue
            if isinstance(target, ast.Constant) and isinstance(target.value, int):
                continue        # a descriptor: standard input, not a file the code names
            if (path := self._value(target)) is None:
                untold = True
            else:
                paths.append(path)
        return Opened(tuple(dict.fromkeys(paths)), untold)

    def _read_target(self, call: ast.Call) -> ast.AST | None:
        """What a call opens to read, or None when it is no such call."""
        name = dotted(call.func)
        mode = next((k.value for k in call.keywords if k.arg == "mode"), None)
        if name in OPENERS:
            target = call.args[0] if call.args else next(
                (k.value for k in call.keywords if k.arg in ("file", "name", "filename")), None)
            mode = mode or (call.args[1] if len(call.args) > 1 else None)
            return None if _writes_only(mode) else target
        if not isinstance(call.func, ast.Attribute):
            return None
        method, owner = call.func.attr, call.func.value
        if method in READING_METHODS:
            return owner
        if method == "open" and self._is_path(owner):
            return None if _writes_only(mode or (call.args[0] if call.args else None)) else owner
        return None

    def _only_value(self, name: str) -> ast.AST | None:
        """The one value a name is given, or None."""
        given = self._given.get(name, [])
        return given[0] if len(given) == 1 and name not in self._resolving else None

    def _followed(self, name: str, ask: Callable[[ast.AST], T]) -> T | None:
        if (value := self._only_value(name)) is None:
            return None
        self._resolving.add(name)
        try:
            return ask(value)
        finally:
            self._resolving.discard(name)

    def _is_path(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name):
            return bool(self._followed(node.id, self._is_path))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return self._is_path(node.left)
        if isinstance(node, ast.Attribute):
            return node.attr == "parent" and self._is_path(node.value)
        if isinstance(node, ast.Call):
            if dotted(node.func) in PATH_MAKERS or dotted(node.func).endswith("Path.home"):
                return True
            return isinstance(node.func, ast.Attribute) and node.func.attr in SAME_METHODS | {"joinpath"} \
                and self._is_path(node.func.value)
        return False

    def _values(self, nodes: list[ast.AST]) -> list[str] | None:
        values = [self._value(node) for node in nodes]
        return None if any(value is None for value in values) else values

    def _value(self, node: ast.AST) -> str | None:
        """The path an expression spells, or None when the code does not tell it."""
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else None
        if isinstance(node, ast.Name):
            if node.id == "__file__":
                return self._script
            return self._followed(node.id, self._value)
        if isinstance(node, ast.JoinedStr):
            parts = self._values([p.value if isinstance(p, ast.FormattedValue) else p for p in node.values])
            return None if parts is None else "".join(parts)
        if isinstance(node, ast.BinOp):
            sides = self._values([node.left, node.right])
            if sides is None:
                return None
            return os.path.join(*sides) if isinstance(node.op, ast.Div) else \
                "".join(sides) if isinstance(node.op, ast.Add) else None
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            inner = self._value(node.value)
            return None if inner is None else os.path.dirname(inner) or "."
        if isinstance(node, ast.Call):
            return self._called(node)
        return None

    def _called(self, call: ast.Call) -> str | None:
        name = dotted(call.func)
        if name.endswith("Path.home"):
            return "~"
        if isinstance(call.func, ast.Attribute) and call.func.attr in SAME_METHODS and not name.startswith("os."):
            return self._value(call.func.value)
        args = self._values(call.args)
        if isinstance(call.func, ast.Attribute) and call.func.attr == "joinpath":
            owner = self._value(call.func.value)
            return None if owner is None or args is None else os.path.join(owner, *args)
        if args is None or not args:
            return None
        if name in PATH_MAKERS or name == "os.path.join":
            return os.path.join(*args)
        if name == "os.path.expanduser" or name in SAME_PATH:
            return args[0]
        if name == "os.path.dirname":
            return os.path.dirname(args[0]) or "."
        return None
