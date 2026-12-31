"""The constants Python code takes from local modules, written into the code, for area-guard.py
(named_with_folders): `from consts import P; P.write_text(x)` writes the path consts.py gives P, which the
code itself does not spell.

Read is `from m import P` (`as` too, made an assignment) and `m.P` after `import m`, where the top of m gives P
one string or path that path_values composes, its imports filled alike. Modules are read, never imported.
"""

from __future__ import annotations

import ast
import functools
from pathlib import Path

import code_walks
import path_values
from calls import python_imports, texts
from syntax_trees import own_tree, parsed, walked_of

#: How many modules one constant is followed through (`m` takes it from `n`).
DEPTH = 4
#: The name the filled code calls pathlib by.
PATHLIB = "_guard_pathlib"

Constants = dict[str, ast.expr]


def written_in(code: str, folder: str, command: str) -> str:
    """`code` with each constant it takes from a local module written into it, or `code` itself when it takes
    none. `folder` is where Python looks first (the script's, else the one the code runs in); `command` is the
    command line, for its `PYTHONPATH`."""
    try:
        tree = parsed(code)
    except (SyntaxError, ValueError, RecursionError):
        return code
    if not walked_of(tree, ast.Import, ast.ImportFrom):
        return code
    given = python_imports.startup_variables(command).get("PYTHONPATH", [])
    named = [*(each for value in given for each in value.split(":") if each), *python_imports.imported_names(code)[1]]
    search = [Path(folder), *(texts.resolved(each, folder) for each in named)]
    try:
        filled = _filling(tuple(search)).filled(code, Path(folder), 0)
        return code if filled is None else ast.unparse(filled)
    except (SyntaxError, ValueError, RecursionError):
        return code


class _Filling:
    """What the modules found from the same folders give, for every code read from there: a program and the files it
    imports take the same modules, so each is looked for once, and read once at each depth it is reached at."""

    def __init__(self, search: tuple[Path, ...]) -> None:
        self._search = search
        self._places: dict[tuple[str, int, Path], Path | None] = {}
        self._read: dict[tuple[Path, int], Constants] = {}

    def filled(self, code: str, folder: Path, depth: int) -> ast.Module | None:
        """The tree of `code` with the constants written in, or None when it takes none. `folder` is what a
        relative import starts from."""
        modules = {}        # how the code spells a module -> the module's constants
        gives = False
        for node in walked_of(parsed(code), ast.Import, ast.ImportFrom):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    modules[alias.asname or alias.name] = self._constants(alias.name, 0, folder, depth)
            elif isinstance(node, ast.ImportFrom):
                given = self._constants(node.module or "", node.level, folder, depth)
                for alias in node.names:
                    name = f"{node.module}.{alias.name}" if node.module else alias.name
                    modules[alias.asname or alias.name] = self._constants(name, node.level, folder, depth)
                    gives = gives or alias.name in given
        if not gives and not any(modules.values()):
            return None     # most code: nothing to write in, so no tree of its own to go through
        tree = own_tree(code)
        writer = _Writer(modules, lambda name, level: self._constants(name, level, folder, depth))
        writer.visit(tree)
        if not writer.wrote:
            return None
        after = sum(isinstance(each, ast.ImportFrom) and each.module == "__future__" for each in tree.body)
        tree.body.insert(after, ast.Import(names=[ast.alias(name="pathlib", asname=PATHLIB)]))
        return ast.fix_missing_locations(tree)

    def _constants(self, name: str, level: int, folder: Path, depth: int) -> Constants:
        """What the module `name` (with `level` dots before it) gives at its top, by name."""
        if depth >= DEPTH:
            return {}
        asked = (name, level, folder if level else self._search[0])
        if asked not in self._places:
            self._places[asked] = self._place(name, level, folder)
        path = self._places[asked]
        return {} if path is None else self._module(path, depth)

    def _place(self, name: str, level: int, folder: Path) -> Path | None:
        """The file of the module `name`, or None when it is no local one."""
        parts = name.split(".") if name else []
        if not all(part.isidentifier() for part in parts):
            return None
        roots = [folder, *folder.parents][level - 1:level] if level else self._search
        for root in roots:
            stem = root.joinpath(*parts)
            for path in ([stem.parent / f"{stem.name}.py"] if parts else []) + [stem / "__init__.py"]:
                if path.is_file():
                    return path
        return None

    def _module(self, path: Path, depth: int) -> Constants:
        asked = (path, depth)
        if asked not in self._read:
            self._read[asked] = {}      # a module that imports itself finds nothing more
            code = texts.disk_text(path)
            try:
                tree = None if code is None else self.filled(code, path.parent, depth + 1) or parsed(code)
            except (SyntaxError, ValueError, RecursionError):
                tree = None
            if tree is not None:
                self._read[asked] = _top_constants(tree)
        return self._read[asked]


#: One reading of the modules for each list of folders they are looked for in.
_filling = functools.lru_cache(maxsize=None)(_Filling)


def _top_constants(tree: ast.Module) -> Constants:
    """Each name the top of a module gives one composed value, as the expression to write in its place."""
    given = [each for each in tree.body if isinstance(each, (ast.Assign, ast.AnnAssign)) and _may_be_a_path(each.value)]
    if not given:
        return {}
    values = path_values.PathValues(tree, code_walks._imports(tree))
    found: Constants = {}
    for statement in given:
        for target in statement.targets if isinstance(statement, ast.Assign) else [statement.target]:
            if not isinstance(target, ast.Name):
                continue
            composed = values.of(ast.Name(id=target.id, ctx=ast.Load()))
            if composed is None or len(composed) != 1:
                continue
            text = ast.Constant(value=next(iter(composed)))
            found[target.id] = text if isinstance(statement.value, ast.Constant) else \
                ast.Call(func=ast.Attribute(value=ast.Name(id=PATHLIB, ctx=ast.Load()), attr="Path",
                                            ctx=ast.Load()), args=[text], keywords=[])
    return found


def _may_be_a_path(value: ast.expr | None) -> bool:
    """Whether an expression can stand for a string or a path, told by its kind alone."""
    if isinstance(value, ast.Constant):
        return isinstance(value.value, str)
    return value is not None and not isinstance(value, (ast.Dict, ast.Set, ast.List, ast.Tuple, ast.Lambda, ast.Compare))


class _Writer(ast.NodeTransformer):
    """Puts the constants where one tree of code takes them."""

    def __init__(self, modules: dict[str, Constants], constants_of) -> None:
        self._modules = modules
        self._constants_of = constants_of
        self.wrote = False

    def visit_ImportFrom(self, node: ast.ImportFrom) -> ast.AST | list[ast.stmt]:
        given = self._constants_of(node.module or "", node.level)
        taken = [alias for alias in node.names if alias.name in given]
        if not taken:
            return node
        self.wrote = True
        left = [alias for alias in node.names if alias not in taken]
        assigned = [ast.Assign(targets=[ast.Name(id=alias.asname or alias.name, ctx=ast.Store())],
                               value=given[alias.name]) for alias in taken]
        return [*([ast.ImportFrom(module=node.module, names=left, level=node.level)] if left else []), *assigned]

    def visit_Attribute(self, node: ast.Attribute) -> ast.AST:
        spelled, part = [], node.value
        while isinstance(part, ast.Attribute):
            spelled.append(part.attr)
            part = part.value
        if isinstance(part, ast.Name) and isinstance(node.ctx, ast.Load):
            given = self._modules.get(".".join([part.id, *reversed(spelled)]), {})
            if node.attr in given:
                self.wrote = True
                return given[node.attr]
        return self.generic_visit(node)
