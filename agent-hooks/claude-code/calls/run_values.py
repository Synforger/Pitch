"""Which calls of Python code run a command through a value: a runner kept in a name, a dict or an attribute, got by
`getattr`, built into a `partial`, or handed to a call that runs it (`map`, `submit`, a thread). Asked beside the
calls that name a runner themselves, by code_git.py (the command lines the code runs) and code_writes/python.py (the
ways to skip the hooks).

What a value may be is read from the whole tree, whatever the order and the scope: every assignment of a name counts,
so a value is taken to hold every runner any of them gives it. Only what such a value would run is added to what is
read; nothing is taken for a run because it cannot be told.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Iterator
from typing import NamedTuple

from syntax_trees import walked, walked_of

#: The functions that run a command. A name of `subprocess` beside these (`PIPE`, `CalledProcessError`) is none.
RUNNER = re.compile(r"subprocess\.(?:run|call|check_call|check_output|Popen|getoutput|getstatusoutput)"
                    r"|os\.(?:system|popen|exec\w*|spawn\w*|posix_spawnp?)|pty\.\w*spawn|asyncio\.create_subprocess_\w+")
#: A module `getattr` is asked of -> the runner it is taken to give where the code does not write the name.
GOT_FROM = {"subprocess": "subprocess.run", "os": "os.system", "pty": "pty.spawn",
            "asyncio": "asyncio.create_subprocess_shell"}
#: The methods of a dict or a list that give one of what it holds.
GIVE_ONE = frozenset({"get", "pop", "setdefault"})
#: How many names, containers and calls are followed to reach a runner.
MAX_DEPTH = 8


class Held(NamedTuple):
    """A runner a value may be, with what a `partial` already handed it."""

    name: str
    args: tuple[ast.expr, ...] = ()
    keywords: tuple[ast.keyword, ...] = ()


class ValueRun(NamedTuple):
    """One way `call` of the code runs a command through a value: the runner, and what it is handed."""

    call: ast.Call
    name: str
    args: list[ast.expr]
    keywords: list[ast.keyword]


def runs_by_value(tree: ast.Module, read: Callable[[ast.Call], bool]) -> Iterator[ValueRun]:
    """The runs of `tree` through a value, for each call the reader does not already `read` as a run."""
    modules = _imported(tree)
    if not _lets_a_runner_go(tree, modules):
        return
    values = _Values(tree, modules)
    for call in values.calls:
        if not read(call):
            for held in values.held(call.func):
                yield ValueRun(call, held.name, [*held.args, *call.args], [*held.keywords, *call.keywords])
        if values.dotted(call.func) == "functools.partial":      # it runs nothing until the value it gives is called
            continue
        handed = [*call.args, *(keyword.value for keyword in call.keywords)]
        for at, value in enumerate(handed):
            for held in values.held(value):
                for other in [*handed[:at], *handed[at + 1:]]:
                    for words in (other, *values.elements(other)):
                        yield ValueRun(call, held.name, [*held.args, words], list(held.keywords))


def _imported(tree: ast.Module) -> dict[str, str]:
    """Each name an import of `tree` binds, with the dotted name it stands for."""
    names: dict[str, str] = {}
    for node in walked_of(tree, ast.Import, ast.ImportFrom):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif node.module:
            for alias in node.names:
                names[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return names


def _lets_a_runner_go(tree: ast.Module, modules: dict[str, str]) -> bool:
    """Whether the code anywhere takes a runner for a value (`map(subprocess.run, ...)`), or a module that has one
    (`sp = subprocess`, `getattr(subprocess, name)`). Where it does neither, no value can be a runner and nothing more
    is read. Asked of the imports and the names alone, before anything is bound: most code does neither."""
    if not any(name.split(".")[0] in GOT_FROM for name in modules.values()):
        return False
    called = {id(node.func) for node in walked_of(tree, ast.Call)}
    bases = {id(node.value) for node in walked_of(tree, ast.Attribute)}
    for node in walked_of(tree, ast.Name, ast.Attribute):
        if not isinstance(node.ctx, ast.Load):
            continue
        if isinstance(node, ast.Name):
            name = modules.get(node.id, "")
            if name in GOT_FROM and id(node) not in bases:
                return True
        else:
            name = f"{modules.get(node.value.id)}.{node.attr}" if isinstance(node.value, ast.Name) else ""
        if id(node) not in called and RUNNER.fullmatch(name):
            return True
    return False


class _Values:
    """What the names, attributes and parameters of one tree are given."""

    def __init__(self, tree: ast.Module, modules: dict[str, str]) -> None:
        nodes = walked(tree)
        self.calls = [node for node in nodes if isinstance(node, ast.Call)]
        self._modules = modules
        self._given: dict[str, list[tuple[str, ast.AST]]] = {}       # a name -> ("is" | "each" | "holds", node)
        self._attributes: dict[str, list[ast.AST]] = {}             # an attribute's name -> what it is given
        self._parameters: dict[str, list[tuple[str, int]]] = {}     # a parameter -> (its function, its place)
        self._sites: dict[str, list[ast.Call]] = {}                 # a function's or a method's name -> its calls
        methods = {id(item) for node in nodes if isinstance(node, ast.ClassDef) for item in node.body}
        for node in nodes:
            self._bind(node, methods)
        for call in self.calls:
            if isinstance(call.func, (ast.Name, ast.Attribute)):
                name = call.func.id if isinstance(call.func, ast.Name) else call.func.attr
                self._sites.setdefault(name, []).append(call)
        self._found: dict[ast.AST, list[Held]] = {}
        self._elements: dict[ast.AST, list[ast.expr]] = {}

    def _bind(self, node: ast.AST, methods: set[int]) -> None:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                self._give(target, "is", node.value)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            self._give(node.target, "is", node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            self._give(node.target, "each", node.iter)
        elif isinstance(node, ast.ClassDef):
            for item in node.body:      # `run = subprocess.run` in the body is read as `self.run`
                if isinstance(item, ast.Assign):
                    for target in item.targets:
                        if isinstance(target, ast.Name):
                            self._attributes.setdefault(target.id, []).append(item.value)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            places = [*node.args.posonlyargs, *node.args.args]
            if id(node) in methods and places and places[0].arg in ("self", "cls"):
                places = places[1:]
            for at, parameter in enumerate(places):
                self._parameters.setdefault(parameter.arg, []).append((node.name, at))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr in ("append", "insert") and isinstance(node.func.value, ast.Name) and node.args:
            self._given.setdefault(node.func.value.id, []).append(("holds", node.args[-1]))

    def _give(self, target: ast.AST, how: str, value: ast.AST) -> None:
        waiting = [(target, how, value)]
        while waiting:
            target, how, value = waiting.pop()
            if isinstance(target, ast.Name):
                self._given.setdefault(target.id, []).append((how, value))
            elif isinstance(target, ast.Attribute):
                self._attributes.setdefault(target.attr, []).append(value)
            elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                self._given.setdefault(target.value.id, []).append(("holds", value))
            elif isinstance(target, (ast.Tuple, ast.List)):
                written = value.elts if isinstance(value, (ast.Tuple, ast.List)) \
                    and len(value.elts) == len(target.elts) else [value] * len(target.elts)
                waiting.extend((each, how, part) for each, part in zip(target.elts, written))

    def dotted(self, node: ast.AST) -> str | None:
        """The dotted name `node` stands for, through imports and a name given one module or attribute alone."""
        parts: list[str] = []
        followed: set[str] = set()
        while True:
            while isinstance(node, ast.Attribute):
                parts.append(node.attr)
                node = node.value
            if not isinstance(node, ast.Name):
                return None
            if (root := self._modules.get(node.id)) is None:
                given = self._given.get(node.id, [])
                alias = given[0][1] if len(given) == 1 and given[0][0] == "is" else None
                if node.id not in followed and (isinstance(alias, ast.Attribute)
                                                or isinstance(alias, ast.Name) and alias.id in self._modules):
                    followed.add(node.id)
                    node = alias
                    continue
            return ".".join([root or node.id, *reversed(parts)])

    def held(self, node: ast.AST, depth: int = 0) -> list[Held]:
        """The runners `node` may be."""
        if depth > MAX_DEPTH:
            return []
        if (found := self._found.get(node)) is None:
            self._found[node] = []      # a value that is made of itself adds nothing
            found = self._found[node] = list(dict.fromkeys(self._held(node, depth + 1)))
        return found

    def _held(self, node: ast.AST, depth: int) -> Iterator[Held]:
        if isinstance(node, (ast.Name, ast.Attribute)):
            if RUNNER.fullmatch(name := self.dotted(node) or ""):
                yield Held(name)
                return
            for value in self._values_of(node, depth):
                yield from self.held(value, depth)
        elif isinstance(node, ast.Subscript):
            for value in self.elements(node.value, depth):
                yield from self.held(value, depth)
        elif isinstance(node, (ast.IfExp, ast.BoolOp, ast.NamedExpr)):
            parts = [node.body, node.orelse] if isinstance(node, ast.IfExp) \
                else node.values if isinstance(node, ast.BoolOp) else [node.value]
            for part in parts:
                yield from self.held(part, depth)
        elif isinstance(node, ast.Call):
            yield from self._given_by(node, depth)

    def _given_by(self, call: ast.Call, depth: int) -> Iterator[Held]:
        """The runners what `call` gives may be."""
        name = self.dotted(call.func)
        if name == "getattr" and len(call.args) > 1 and (module := self.dotted(call.args[0])) in GOT_FROM:
            written = call.args[1].value if isinstance(call.args[1], ast.Constant) else None
            if not isinstance(written, str):
                yield Held(GOT_FROM[module])
            elif RUNNER.fullmatch(f"{module}.{written}"):
                yield Held(f"{module}.{written}")
        elif name == "functools.partial" and call.args:
            for held in self.held(call.args[0], depth):
                yield Held(held.name, (*held.args, *call.args[1:]), (*held.keywords, *call.keywords))
        elif isinstance(call.func, ast.Attribute) and call.func.attr in GIVE_ONE:
            for value in self.elements(call.func.value, depth):
                yield from self.held(value, depth)

    def elements(self, node: ast.AST, depth: int = 0) -> list[ast.expr]:
        """What a container `node` is written to hold."""
        if depth > MAX_DEPTH:
            return []
        if (found := self._elements.get(node)) is None:
            self._elements[node] = []       # a container that is taken from itself adds nothing
            found = self._elements[node] = list(dict.fromkeys(self._written_in(node, depth + 1)))
        return found

    def _written_in(self, node: ast.AST, depth: int) -> Iterator[ast.expr]:
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            yield from node.elts
        elif isinstance(node, ast.Dict):
            yield from node.values
        elif isinstance(node, ast.Call) and self.dotted(node.func) == "dict":
            yield from (*node.args, *(keyword.value for keyword in node.keywords))
        elif isinstance(node, (ast.Name, ast.Attribute)):
            if isinstance(node, ast.Name):
                yield from (value for how, value in self._given.get(node.id, []) if how == "holds")
            for value in self._values_of(node, depth):
                yield from self.elements(value, depth)

    def _values_of(self, node: ast.Name | ast.Attribute, depth: int) -> Iterator[ast.AST]:
        """What a name or an attribute is given: assigned, taken by a loop, or handed to a parameter of the name."""
        if isinstance(node, ast.Attribute):
            yield from self._attributes.get(node.attr, [])
            return
        for how, value in self._given.get(node.id, []):
            if how == "is":
                yield value
            elif how == "each":
                yield from self.elements(value, depth)
        for function, place in self._parameters.get(node.id, []):
            for site in self._sites.get(function, []):
                if place < len(site.args):
                    yield site.args[place]
                yield from (keyword.value for keyword in site.keywords if keyword.arg == node.id)
