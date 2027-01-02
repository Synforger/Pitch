"""Which variable each name of Python code is, as Python finds it: a name two functions give a value is two variables,
and what one of them holds says nothing of the other. Asked by run_values.py, which follows what a name is given.

Read without recursion, so that how deep the code nests does not reach the depth of the program's.
"""

from __future__ import annotations

import ast
from typing import NamedTuple

Function = ast.Lambda | ast.FunctionDef | ast.AsyncFunctionDef
Comprehension = ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp


class Variable(NamedTuple):
    """A name in the part of the code that holds it: a function, a class, a comprehension, or None for the module."""

    holder: ast.AST | None
    name: str


class NameScopes:
    """The variables of one tree."""

    def __init__(self, tree: ast.Module) -> None:
        self._module = _Scope(None, None)
        self._standing: dict[ast.AST, _Scope] = {}      # a name, or a def or a class -> the part it is written in
        self._found: dict[tuple[_Scope, str], tuple[Variable, ...]] = {}
        waiting: list[tuple[ast.AST, _Scope]] = [(tree, self._module)]
        while waiting:
            waiting.extend(self._read(*waiting.pop()))

    def variables(self, name: ast.Name) -> tuple[Variable, ...]:
        """The variables `name` may be: one, but in the body of a class, where a name the class does not hold yet is
        looked for around it. A name of no tree read here is taken for one of the module."""
        return self._variables(self._standing.get(name, self._module), name.id)

    def given(self, node: ast.Name | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> Variable:
        """The variable that `node`, a name written to or a def or a class, gives a value."""
        name = node.id if isinstance(node, ast.Name) else node.name
        return self._variables(self._standing.get(node, self._module), name)[0]

    def _variables(self, scope: _Scope, name: str) -> tuple[Variable, ...]:
        found = self._found.get((scope, name))
        if found is None:
            found = self._found[scope, name] = tuple(_looked_up(scope, name))
        return found

    def _read(self, node: ast.AST, scope: _Scope) -> list[tuple[ast.AST, _Scope]]:
        """Keep what `node`, written in `scope`, binds there, and give the nodes below it with the part each is in."""
        if isinstance(node, ast.Name):
            self._standing[node] = scope
            if not isinstance(node.ctx, ast.Load):
                scope.bound.add(node.id)
            return []
        if isinstance(node, ast.NamedExpr):     # a comprehension hands it to the function around
            holds = scope
            while isinstance(holds.node, Comprehension) and holds.outer is not None:
                holds = holds.outer
            return [(node.target, holds), (node.value, scope)]
        if isinstance(node, Function):
            return self._read_function(node, scope)
        if isinstance(node, ast.ClassDef):
            self._standing[node] = scope
            scope.bound.add(node.name)
            inner = _Scope(node, scope)
            return [*((each, scope) for each in (*node.decorator_list, *node.bases, *node.keywords)),
                    *((each, inner) for each in node.body)]
        if isinstance(node, Comprehension):
            inner = _Scope(node, scope)
            first = node.generators[0].iter     # read before the comprehension begins
            self._read_target(node, inner)
            return [(first, scope), *((each, inner) for each in _parts_of(node) if each is not first)]
        if isinstance(node, ast.Global):
            scope.of_module.update(node.names)
        elif isinstance(node, ast.Nonlocal):
            scope.of_outer.update(node.names)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            scope.bound.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            scope.bound.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            scope.bound.add(node.rest)
        return [(each, scope) for each in ast.iter_child_nodes(node)]

    def _read_function(self, node: Function, scope: _Scope) -> list[tuple[ast.AST, _Scope]]:
        inner = _Scope(node, scope)
        parameters = node.args
        every = [each for each in (*parameters.posonlyargs, *parameters.args, *parameters.kwonlyargs,
                                   parameters.vararg, parameters.kwarg) if each]
        inner.bound.update(each.arg for each in every)
        outside = [*parameters.defaults, *(each for each in parameters.kw_defaults if each)]
        if isinstance(node, ast.Lambda):
            return [*((each, scope) for each in outside), (node.body, inner)]
        self._standing[node] = scope
        scope.bound.add(node.name)
        outside += [*node.decorator_list, *(each.annotation for each in every if each.annotation)]
        if node.returns:
            outside.append(node.returns)
        return [*((each, scope) for each in outside), *((each, inner) for each in node.body)]

    def _read_target(self, node: Comprehension, inner: _Scope) -> None:
        for generator in node.generators:
            inner.bound.update(each.id for each in ast.walk(generator.target)
                               if isinstance(each, ast.Name) and isinstance(each.ctx, ast.Store))


class _Scope:
    """A part of the code that holds names of its own, and the part around it."""

    def __init__(self, node: ast.AST | None, outer: _Scope | None) -> None:
        self.node = node
        self.outer = outer
        self.bound: set[str] = set()
        self.of_module: set[str] = set()        # what `global` names
        self.of_outer: set[str] = set()         # what `nonlocal` names


def _parts_of(node: Comprehension) -> list[ast.AST]:
    made = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
    return [*made, *(part for each in node.generators for part in (each.target, each.iter, *each.ifs))]


def _looked_up(scope: _Scope, name: str) -> list[Variable]:
    """Where `name`, written in `scope`, is looked for, the first place first."""
    found: list[Variable] = []
    at: _Scope | None = scope
    while at is not None and at.node is not None:
        if name in at.of_module:
            break
        if isinstance(at.node, ast.ClassDef):       # seen by what stands right in its body alone
            if at is scope and name in at.bound:
                found.append(Variable(at.node, name))
        elif name in at.bound and name not in at.of_outer:
            return [*found, Variable(at.node, name)]
        at = at.outer
    return [*found, Variable(None, name)]
