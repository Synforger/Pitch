"""The folders a code adds to `sys.path`, told only for a code that cannot change what a name or an import
stands for. read_only_imports asks it of the code of the line, module_proof of each module that code imports.

A code is not told when it runs code by a string or takes a name by its spelling, writes or removes an attribute
of anything but its own value or a connection it made, changes a part of what it imported, hands a module on, or
touches `sys.path` in a way other than `insert`, `append`, `[:0] =`, `remove` and asking what is in it. What it
adds has to be spelled: a string, strings joined, or a path made of `__file__`. What it takes off is not asked: the
folders told stay those the code ever names, so the one file of a name is the one among them all.
"""

from __future__ import annotations

import ast
import functools
import os
from collections.abc import Callable
from pathlib import Path

from code_writes import python
from syntax_trees import walked_of

#: Modules through which a code can reach another module's names or how they are found.
TAMPERING_MODULES = frozenset({"importlib", "builtins", "gc", "ctypes", "inspect", "runpy", "pkgutil", "unittest",
                               "mock", "types"})
#: The parts of `sys` that decide what an import gives.
IMPORT_MACHINERY = frozenset({"path", "modules", "meta_path", "path_hooks", "path_importer_cache"})
#: Calls that hand back the path they are given, as a string or as a path.
SAME_PLACE_CALLS = frozenset({"str", "os.fspath", "pathlib.Path", "pathlib.PurePath", "pathlib.PosixPath"})
#: Calls and methods that only respell a path.
RESPELLINGS = {"posixpath.abspath": os.path.abspath, "posixpath.realpath": os.path.realpath,
               "posixpath.dirname": os.path.dirname, "posixpath.expanduser": os.path.expanduser}
PATH_METHODS = {"resolve": os.path.realpath, "absolute": os.path.abspath, "expanduser": os.path.expanduser}


def of(reader: python._Reader, file: str | None, here: str) -> list[Path] | None:
    """The folders the code of `reader`, run from `file` (None for code on the line) standing in `here`, adds to
    `sys.path`, or None when the code may change what a name or an import stands for."""
    tree = reader._tree
    parents = reader._parents
    modules = {alias.asname or alias.name.split(".")[0] for node in walked_of(tree, ast.Import)
               for alias in node.names}
    system = {name for name, module in reader._modules.items() if module == "sys"}
    methods = _own_values(tree)
    added: list[ast.expr] = []
    for node in reader._nodes:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [alias.name for alias in node.names]
            sources = names if isinstance(node, ast.Import) else [node.module or ""]
            if any(source.split(".")[0] in TAMPERING_MODULES for source in sources) or "*" in names \
                    or isinstance(node, ast.ImportFrom) and (node.level or node.module == "sys"
                                                             and IMPORT_MACHINERY & set(names)):
                return None
        elif isinstance(node, ast.Name):
            if node.id in python.DYNAMIC or node.id.startswith("__") and node.id not in python.PLAIN_DUNDERS \
                    or node.id in python.PLAIN_DUNDERS and not isinstance(node.ctx, ast.Load):
                return None
            above = parents.get(id(node))
            if node.id in modules and not (isinstance(above, ast.Attribute) and above.value is node):
                return None
        elif isinstance(node, ast.Attribute):
            if node.attr == "sys" or node.attr.startswith("__") and node.attr not in python.PLAIN_DUNDERS:
                return None
            if isinstance(node.value, ast.Name) and node.value.id in system and node.attr in IMPORT_MACHINERY:
                found = _added_through(node, parents) if node.attr == "path" else None
                if found is None:
                    return None
                added += found
            elif not isinstance(node.ctx, ast.Load) and not (
                    isinstance(node.value, ast.Name)
                    and (node.value.id in methods.get(id(node), ()) or reader._own_connection(node.value.id))):
                return None
        elif isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load):
            root = node.value
            while isinstance(root, (ast.Attribute, ast.Subscript)):
                root = root.value
            is_search_path = isinstance(node.value, ast.Attribute) and node.value.attr == "path" \
                and isinstance(node.value.value, ast.Name) and node.value.value.id in system
            if isinstance(root, ast.Name) and root.id in reader._modules and not is_search_path:
                return None
    spelled = functools.partial(_spelled, reader, file=file, here=os.path.realpath(here))
    folders = [spelled(each) for each in added]
    if any(folder is None for folder in folders):
        return None
    return [Path(os.path.join(here, folder)) for folder in folders]


def _own_values(tree: ast.Module) -> dict[int, tuple[str, ...]]:
    """For each attribute in a method of a class, the name the method calls its own value."""
    found: dict[int, tuple[str, ...]] = {}
    for cls in walked_of(tree, ast.ClassDef):
        for method in cls.body:
            if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and (own := python._self_name(method)) is not None:
                found.update({id(node): (own,) for node in ast.walk(method) if isinstance(node, ast.Attribute)})
    return found


def _added_through(path: ast.Attribute, parents: dict[int, ast.AST]) -> list[ast.expr] | None:
    """What this use of `sys.path` adds (nothing where it only asks what is in it or takes a folder off), or None
    for any other use."""
    above = parents[id(path)]
    if isinstance(above, ast.Subscript) and above.value is path and isinstance(above.ctx, ast.Load):
        return []
    if isinstance(above, ast.Compare) and path in above.comparators \
            and all(isinstance(op, (ast.In, ast.NotIn)) for op in above.ops):
        return []
    if isinstance(above, ast.Attribute) and above.attr == "remove":
        call = parents[id(above)]
        return [] if isinstance(call, ast.Call) and call.func is above else None
    if isinstance(above, ast.Attribute) and above.attr in ("insert", "append"):
        call = parents[id(above)]
        place = 1 if above.attr == "insert" else 0
        if isinstance(call, ast.Call) and call.func is above and len(call.args) == place + 1 and not call.keywords:
            return [call.args[place]]
    if isinstance(above, ast.Subscript) and isinstance(above.ctx, ast.Store) and isinstance(above.slice, ast.Slice) \
            and above.slice.step is None and isinstance(above.slice.upper, ast.Constant) \
            and above.slice.upper.value == 0:
        assign = parents[id(above)]
        if isinstance(assign, ast.Assign) and isinstance(assign.value, (ast.List, ast.Tuple)):
            return list(assign.value.elts)
    return None


def _spelled(reader: python._Reader, node: ast.expr, *, file: str | None, here: str,
             seen: frozenset[str] = frozenset()) -> str | None:
    """The path `node` spells, or None where the code alone does not say. `here` is the folder the call stands in,
    its links followed: a relative path made absolute is so from there."""
    def again(part: ast.expr) -> str | None:
        return _spelled(reader, part, file=file, here=here, seen=seen)

    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.Name):
        if node.id == "__file__":
            return file
        if node.id in seen or node.id not in reader._given_once:
            return None
        return _spelled(reader, reader._given_once[node.id], file=file, here=here, seen=seen | {node.id})
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Div)):
        left, right = again(node.left), again(node.right)
        if left is None or right is None:
            return None
        return left + right if isinstance(node.op, ast.Add) else os.path.join(left, right)
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        inner = again(node.value)
        return None if inner is None else os.path.dirname(inner)
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents" \
            and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) and node.slice.value >= 0:
        inner = again(node.value.value)
        for _ in range(node.slice.value + 1):
            inner = None if inner is None else os.path.dirname(inner)
        return inner
    if not isinstance(node, ast.Call) or node.keywords:
        return None
    name = reader._dotted(node.func)
    if name == "pathlib.Path.home" and not node.args:
        return str(Path.home())
    if name is None:
        if not isinstance(node.func, ast.Attribute) or node.func.attr not in PATH_METHODS or node.args:
            return None
        inner = again(node.func.value)
        return None if inner is None else _respelled(PATH_METHODS[node.func.attr], inner, here)
    parts = [again(argument) for argument in node.args]
    if not parts or any(part is None for part in parts):
        return None
    if name == "posixpath.join":
        return os.path.join(*parts)
    if len(parts) != 1:
        return None
    if name in SAME_PLACE_CALLS:
        return parts[0]
    return _respelled(RESPELLINGS[name], parts[0], here) if name in RESPELLINGS else None


def _respelled(respelling: Callable[[str], str], path: str, here: str) -> str:
    """`path` as `respelling` gives it to a call that stands in `here`."""
    if respelling in (os.path.abspath, os.path.realpath):
        return respelling(os.path.join(here, path))
    return respelling(path)
