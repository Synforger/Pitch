"""Every value a name of Python's code may hold, followed through the calls that hand it to a function the code
defines. python.py asks it where the `.open` of a name takes its mode: an archive's takes a member's name first,
a path's its mode, so a name is read as an archive's only where every value it may hold is one."""

from __future__ import annotations

import ast
import functools

_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


class HandedValues:
    """The bindings of one tree of code, read once."""

    def __init__(self, nodes: list[ast.AST]) -> None:
        self._nodes = nodes

    def of(self, name: str) -> list[ast.expr] | None:
        """The expressions `name` may hold, none of them a name, under every binding of that spelling; None where
        one of its bindings is not in sight (a loop, an unpacking, a default, a function that is handed on)."""
        found: list[ast.expr] = []
        met = {name}
        pending = [name]
        while pending:
            values = self._bound_to(pending.pop())
            if not values:
                return None
            for value in values:
                if not isinstance(value, ast.Name):
                    found.append(value)
                elif value.id not in met:
                    met.add(value.id)
                    pending.append(value.id)
        return found or None

    def _bound_to(self, name: str) -> list[ast.expr] | None:
        """What each binding of `name` gives it, or None where one of them does not show it."""
        if name in self._bound_unseen:
            return None
        values = [self._given(store) for store in self._stores.get(name, ())]
        for function in self._takers.get(name, ()):
            handed = self.handed_to(function, name)
            values += handed if handed is not None else [None]
        return None if any(value is None for value in values) else values

    def _given(self, store: ast.Name) -> ast.expr | None:
        """The value an assignment or a `with` gives the name it binds, None for any other binding."""
        above = self._parents.get(id(store))
        if isinstance(above, ast.Assign) and store in above.targets \
                or isinstance(above, (ast.AnnAssign, ast.NamedExpr)) and above.target is store:
            return above.value
        if isinstance(above, ast.withitem) and above.optional_vars is store:
            return above.context_expr
        return None

    def handed_to(self, function: ast.AST, parameter: str) -> list[ast.expr] | None:
        """What the calls of `function` hand its `parameter`. None where not every call is in sight (a lambda, a
        method, a decorated function, one whose name is bound twice or named other than to be called, one never
        called) or a call does not show the argument (spread arguments, a default)."""
        if isinstance(function, ast.Lambda) or function.decorator_list \
                or isinstance(self._parents.get(id(function)), ast.ClassDef):
            return None
        name = function.name
        if self._definitions.get(name, 0) != 1 or name in self._stores or name in self._takers \
                or name in self._bound_unseen:
            return None
        calls = [self._parents.get(id(read)) for read in self._loads.get(name, ())]
        if not calls or not all(isinstance(call, ast.Call) and call.func is read
                                for call, read in zip(calls, self._loads[name])):
            return None
        positional = [each.arg for each in (*function.args.posonlyargs, *function.args.args)]
        only_by_position = {each.arg for each in function.args.posonlyargs}
        handed: list[ast.expr] = []
        for call in calls:
            if any(isinstance(arg, ast.Starred) for arg in call.args) or any(k.arg is None for k in call.keywords):
                return None
            if parameter in positional and positional.index(parameter) < len(call.args):
                handed.append(call.args[positional.index(parameter)])
                continue
            given = next((k.value for k in call.keywords
                          if k.arg == parameter and parameter not in only_by_position), None)
            if given is None:
                return None
            handed.append(given)
        return handed

    @functools.cached_property
    def _parents(self) -> dict[int, ast.AST]:
        return {id(child): node for node in self._nodes for child in ast.iter_child_nodes(node)}

    @functools.cached_property
    def _stores(self) -> dict[str, list[ast.Name]]:
        return self._names(ast.Store)

    @functools.cached_property
    def _loads(self) -> dict[str, list[ast.Name]]:
        return self._names(ast.Load)

    def _names(self, context: type[ast.expr_context]) -> dict[str, list[ast.Name]]:
        found: dict[str, list[ast.Name]] = {}
        for node in self._nodes:
            if isinstance(node, ast.Name) and isinstance(node.ctx, context):
                found.setdefault(node.id, []).append(node)
        return found

    @functools.cached_property
    def _takers(self) -> dict[str, list[ast.AST]]:
        """The functions and lambdas that take each name as a parameter."""
        found: dict[str, list[ast.AST]] = {}
        for node in self._nodes:
            if isinstance(node, _DEFINITIONS):
                every = node.args
                for each in (*every.posonlyargs, *every.args, *every.kwonlyargs, every.vararg, every.kwarg):
                    if each is not None:
                        found.setdefault(each.arg, []).append(node)
        return found

    @functools.cached_property
    def _definitions(self) -> dict[str, int]:
        found: dict[str, int] = {}
        for node in self._nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found[node.name] = found.get(node.name, 0) + 1
        return found

    @functools.cached_property
    def _bound_unseen(self) -> set[str]:
        """The names something binds that shows no value: an import, a class, `global`, `except`, a pattern."""
        found: set[str] = set()
        for node in self._nodes:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                found.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, (ast.Global, ast.Nonlocal)):
                found.update(node.names)
            elif isinstance(node, (ast.ClassDef, ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
                found.add(node.name)
            elif isinstance(node, ast.MatchMapping) and node.rest:
                found.add(node.rest)
        return found
