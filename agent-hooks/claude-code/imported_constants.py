"""The constants Python code takes from local modules, written into the code, for area-guard.py
(named_with_folders): `from consts import P; P.write_text(x)` writes the path consts.py gives P, which the
code itself does not spell.

Read is `from m import P` (`as` too, made an assignment) and `m.P` after `import m`, where the top of m gives P
one string or path that path_values composes, its imports filled alike. Modules are read, never imported. What the
text of a module alone tells (what it imports, what its top gives where nothing is written into it) is kept for the
next call (text_reads), so most modules are not parsed again.
"""

from __future__ import annotations

import ast
import functools
from pathlib import Path
from typing import NamedTuple

import code_walks
import path_values
import text_reads
from calls import python_imports, texts
from calls.line import current as judged_line
from syntax_trees import own_tree, parsed, walked_of

#: How many modules one constant is followed through (`m` takes it from `n`).
DEPTH = 4
#: The name the filled code calls pathlib by.
PATHLIB = "_guard_pathlib"
#: The condition the filled code chooses by among what more than one module of a name gives: one nothing tells.
EITHER = "_guard_either"
#: The name that stands in such a choice for what is not told: nothing defines it.
UNTOLD = "_guard_untold"


class Constant(NamedTuple):
    """What a module gives a name, or the modules found by its name where there is more than one."""

    text: str
    is_string: bool     # whether the module gives a string as it is; else the text is a path's
    others: tuple[tuple[str, bool], ...] = ()    # (text, is_string) of what the other modules give
    may_be_else: bool = False    # whether one of them gives the name nothing that is told

    def expression(self) -> ast.expr:
        """The expression to write in place of the name. Where it may be one of several, it is written as a choice
        among them, so that each is judged."""
        told = [_written(*each) for each in ((self.text, self.is_string), *self.others)]
        told += [ast.Name(id=UNTOLD, ctx=ast.Load())] if self.may_be_else else []
        expression = told.pop()
        while told:
            expression = ast.IfExp(test=ast.Name(id=EITHER, ctx=ast.Load()), body=told.pop(), orelse=expression)
        return expression


Constants = dict[str, Constant]


def _written(text: str, is_string: bool) -> ast.expr:
    value = ast.Constant(value=text)
    return value if is_string else \
        ast.Call(func=ast.Attribute(value=ast.Name(id=PATHLIB, ctx=ast.Load()), attr="Path", ctx=ast.Load()),
                 args=[value], keywords=[])


class Import(NamedTuple):
    """One import statement of a code."""

    module: str | None                      # what stands after `from`; None for `import a, b`
    level: int                              # the dots before it
    names: tuple[tuple[str, str], ...]      # (each name it takes, the name the code spells it by)


def written_in(code: str, folder: str, command: str) -> str:
    """`code` with each constant it takes from a local module written into it, or `code` itself when it takes
    none. `folder` is where Python looks first (the script's, else the one the code runs in); `command` is the
    command line, for its `PYTHONPATH`."""
    if not _imports(code):
        return code
    judged = judged_line()
    return _written_in(code, folder, command, () if judged is None else judged.scripts)


@functools.lru_cache(maxsize=None)
def _written_in(code: str, folder: str, command: str, scripts: tuple[str, ...]) -> str:
    """written_in, once for each code read from one folder: several readers ask of it, writing the tree out again
    takes long for a large program, and no file changes while a call is judged. `scripts` are the shell scripts the
    line runs."""
    given = python_imports.startup_given(command, scripts).get("PYTHONPATH", [])
    named = [*(each for value, *_ in given for each in value.split(":") if each),
             *python_imports.imported_names(code)[1]]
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
        self._places: dict[tuple[str, int, Path], tuple[Path, ...]] = {}
        self._read: dict[tuple[Path, int], Constants] = {}

    def filled(self, code: str, folder: Path, depth: int) -> ast.Module | None:
        """The tree of `code` with the constants written in, or None when it takes none. `folder` is what a
        relative import starts from."""
        modules = {}        # how the code spells a module -> the module's constants
        gives = False
        for module, level, names in _imports(code):
            given = {} if module is None else self._constants(module, level, folder, depth)
            for name, spelled in names:
                modules[spelled] = self._constants(f"{module}.{name}" if module else name, level, folder, depth)
                gives = gives or name in given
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
        return _either([self._module(path, depth) for path in self._places[asked]])

    def _place(self, name: str, level: int, folder: Path) -> tuple[Path, ...]:
        """The files the module `name` may be, none when it is no local one. Which of the folders Python takes it from
        is not told: the order of the folders read here is not Python's, and a variable that names one may be set for
        another call."""
        parts = name.split(".") if name else []
        if not all(part.isidentifier() for part in parts):
            return ()
        found: list[Path] = []
        roots = [folder, *folder.parents][level - 1:level] if level else self._search
        for root in roots:
            stem = root.joinpath(*parts)
            found += [path for path in ([stem.parent / f"{stem.name}.py"] if parts else []) + [stem / "__init__.py"]
                      if path.is_file()]
        return tuple(dict.fromkeys(found))

    def _module(self, path: Path, depth: int) -> Constants:
        asked = (path, depth)
        if asked not in self._read:
            self._read[asked] = {}      # a module that imports itself finds nothing more
            if (code := texts.disk_text(path)) is not None:
                try:
                    tree = self.filled(code, path.parent, depth + 1)
                    self._read[asked] = _own_constants(code) if tree is None else _top_constants(tree)
                except (SyntaxError, ValueError, RecursionError):
                    pass
        return self._read[asked]


def _either(given: list[Constants]) -> Constants:
    """What the modules of one name give between them: each value any of them gives a name."""
    if len(given) <= 1:
        return given[0] if given else {}
    found: Constants = {}
    for name in dict.fromkeys(name for each in given for name in each):
        told = [each[name] for each in given if name in each]
        values = list(dict.fromkeys(value for each in told for value in ((each.text, each.is_string), *each.others)))
        may_be_else = len(told) < len(given) or any(each.may_be_else for each in told)
        found[name] = Constant(*values[0], tuple(values[1:]), may_be_else)
    return found


#: One reading of the modules for each list of folders they are looked for in.
_filling = functools.lru_cache(maxsize=None)(_Filling)


@functools.lru_cache(maxsize=None)
@text_reads.kept("module_imports", encode=lambda found: [[each.module, each.level, each.names] for each in found],
                 decode=lambda kept: tuple(Import(module, level, tuple((name, spelled) for name, spelled in names))
                                           for module, level, names in kept))
def _imports(code: str) -> tuple[Import, ...]:
    """The import statements of `code`, wherever they stand; none for code that does not parse."""
    try:
        nodes = walked_of(parsed(code), ast.Import, ast.ImportFrom)
    except (SyntaxError, ValueError, RecursionError):
        return ()
    found = []
    for node in nodes:
        names = tuple((alias.name, alias.asname or alias.name) for alias in node.names)
        found.append(Import(node.module or "", node.level, names) if isinstance(node, ast.ImportFrom)
                     else Import(None, 0, names))
    return tuple(found)


@functools.lru_cache(maxsize=None)
@text_reads.kept("module_constants",
                 encode=lambda given: {name: [each.text, each.is_string] for name, each in given.items()},
                 decode=lambda kept: {name: Constant(text, is_string) for name, (text, is_string) in kept.items()})
def _own_constants(code: str) -> Constants:
    """What the top of a module gives where nothing is written into it; nothing for one that does not parse."""
    try:
        return _top_constants(parsed(code))
    except (SyntaxError, ValueError, RecursionError):
        return {}


def _top_constants(tree: ast.Module) -> Constants:
    """Each name the top of a module gives one composed value, and each it may give any of several because it takes
    what more than one module of a name gives: those go on to the code that takes it."""
    given = [each for each in tree.body if isinstance(each, (ast.Assign, ast.AnnAssign)) and _may_be_a_path(each.value)]
    if not given:
        return {}
    values = path_values.PathValues(tree, code_walks._imports(tree))
    chosen = any(isinstance(each, ast.Name) and each.id == EITHER for each in ast.walk(tree))
    found: Constants = {}
    for statement in given:
        for target in statement.targets if isinstance(statement, ast.Assign) else [statement.target]:
            if not isinstance(target, ast.Name):
                continue
            if _is_choice(statement.value):
                if told := _chosen(statement.value):
                    found[target.id] = told
                continue
            composed = values.of(ast.Name(id=target.id, ctx=ast.Load()))
            if composed is None or not composed or (len(composed) != 1 and not chosen):
                continue
            first, *others = sorted(composed)
            is_string = isinstance(statement.value, ast.Constant)
            found[target.id] = Constant(first, is_string, tuple((each, is_string) for each in others))
    return found


def _is_choice(value: ast.expr | None) -> bool:
    """Whether an expression is a choice Constant.expression wrote."""
    return isinstance(value, ast.IfExp) and isinstance(value.test, ast.Name) and value.test.id == EITHER


def _chosen(value: ast.expr) -> Constant | None:
    """The constant a written choice holds, read back from it; None where none of it is told."""
    told, may_be_else = [], False
    while _is_choice(value):
        told.append(value.body)
        value = value.orelse
    read = []
    for each in (*told, value):
        if isinstance(each, ast.Constant) and isinstance(each.value, str):
            read.append((each.value, True))
        elif isinstance(each, ast.Call) and isinstance(each.func, ast.Attribute) and \
                isinstance(each.func.value, ast.Name) and each.func.value.id == PATHLIB:
            read.append((each.args[0].value, False))
        else:
            may_be_else = True
    return Constant(*read[0], tuple(read[1:]), may_be_else) if read else None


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
                               value=given[alias.name].expression()) for alias in taken]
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
                return given[node.attr].expression()
        return self.generic_visit(node)
