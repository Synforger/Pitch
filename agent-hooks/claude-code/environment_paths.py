"""The paths Python code composes from a value of the environment that the command line holds
(`export D=<folder>; python3 -c 'open(os.environ["D"] + "/x")'`): the code alone spells no such path.
area-guard.py (said) names them as it names a path the command spells. path_values composes."""

from __future__ import annotations

import ast
import functools
from collections.abc import Iterator, Mapping, Sequence

import code_walks
import path_values

#: Calls that read one value of the environment, the name their first argument.
READS = frozenset({"os.environ.get", "os.getenv"})


class _Written(ast.NodeTransformer):
    """The reads of the environment of one tree, each name of `environment` written as its value."""

    def __init__(self, values: path_values.PathValues, environment: Mapping[str, str]) -> None:
        self._values = values
        self._environment = environment
        self.written: set[str] = set()

    def _value(self, name: ast.expr, read: ast.expr) -> ast.expr:
        given = self._environment.get(name.value) if isinstance(name, ast.Constant) else None
        if given is None:
            return read
        self.written.add(given)
        return ast.copy_location(ast.Constant(given), read)

    def visit_Subscript(self, node: ast.Subscript) -> ast.expr:
        self.generic_visit(node)
        return self._value(node.slice, node) if self._values.dotted(node.value) == "os.environ" else node

    def visit_Call(self, node: ast.Call) -> ast.expr:
        self.generic_visit(node)
        return self._value(node.args[0], node) if node.args and self._values.dotted(node.func) in READS else node


#: What changes the environment code reads, so that the environment of the call is not what a later read gets.
CHANGES = frozenset({"os.environ.update", "os.environ.setdefault", "os.environ.pop", "os.environ.clear", "os.putenv",
                     "os.unsetenv"})


def with_values(code: str, environment: Mapping[str, str]) -> str:
    """`code` with each read of a name of `environment` written as its value; as it is where it reads none, changes the
    environment it reads, or does not parse."""
    if not environment or ("environ" not in code and "getenv" not in code):
        return code
    try:
        tree = ast.parse(code)
        values = path_values.PathValues(tree, code_walks._imports(tree))
        if any(isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load) and values.dotted(node.value) == "os.environ"
               or isinstance(node, ast.Call) and values.dotted(node.func) in CHANGES for node in ast.walk(tree)):
            return code
        reads = _Written(values, environment)
        tree = reads.visit(tree)
        return ast.unparse(ast.fix_missing_locations(tree)) if reads.written else code
    except (SyntaxError, ValueError, RecursionError):
        return code


def _filled(code: str, environment: Mapping[str, Sequence[str]]) -> Iterator[tuple[ast.AST, set[str]]]:
    """(the tree of `code` with each read of a name of `environment` written as its value, the values written), once
    for each choice of what the names may hold; none where it reads none of them, or does not parse."""
    if "environ" not in code and "getenv" not in code:
        return
    for at in range(max(map(len, environment.values()), default=0)):
        held = {name: values[min(at, len(values) - 1)] for name, values in environment.items() if values}
        try:
            tree = ast.parse(code)
            reads = _Written(path_values.PathValues(tree, code_walks._imports(tree)), held)
            tree = reads.visit(tree)
        except (SyntaxError, ValueError, RecursionError):
            return
        if reads.written:       # the places of the new nodes are filled in only where the tree is used
            yield ast.fix_missing_locations(tree), reads.written


@functools.lru_cache(maxsize=None)
def _strings(code: str) -> frozenset[str]:
    """The strings `code` writes out, none where it does not parse."""
    try:
        return frozenset(node.value for node in ast.walk(ast.parse(code))
                         if isinstance(node, ast.Constant) and isinstance(node.value, str))
    except (SyntaxError, ValueError, RecursionError):
        return frozenset()


def _named(code: str, environment: Mapping[str, Sequence[str]]) -> dict[str, Sequence[str]]:
    """What of `environment` can change the reading of `code`: the names it may read of the environment and writes as
    strings (`_Written` fills no other). A line holds many names its code never asks for; with them each code would
    be parsed and written out again for every value they take."""
    if "environ" not in code and "getenv" not in code:
        return {}
    strings = _strings(code)
    return {name: values for name, values in environment.items() if name in strings}


def composed(code: str, environment: Mapping[str, Sequence[str]]) -> list[str]:
    """The paths `code` composes with a value of `environment` (each name and what it may hold); none where it
    reads none of those names, or does not parse."""
    found: list[str] = []
    for tree, written in _filled(code, _named(code, environment)):
        try:
            values = path_values.PathValues(tree, code_walks._imports(tree), widely=True)
            for node in ast.walk(tree):
                if isinstance(node, (ast.BinOp, ast.JoinedStr, ast.Call)):
                    found += [path for path in values.of(node) or () if any(value in path for value in written)]
        except (SyntaxError, ValueError, RecursionError):
            return []
    return list(dict.fromkeys(found))


def written_out(code: str, environment: Mapping[str, Sequence[str]]) -> list[str]:
    """`code` with the values of `environment` written where it reads them, for the readers of what code writes;
    none where it reads none of those names."""
    if not (named := _named(code, environment)):
        return []
    return list(_written_out(code, tuple(sorted((name, tuple(values)) for name, values in named.items()))))


@functools.lru_cache(maxsize=None)
def _written_out(code: str, held: tuple[tuple[str, tuple[str, ...]], ...]) -> tuple[str, ...]:
    """written_out, worked out once a call of the hook for each code and what it may read: a line that hands the same
    code on is read many times over, and each time would parse and write it out again."""
    try:
        return tuple(dict.fromkeys(ast.unparse(tree) for tree, _ in _filled(code, dict(held))))
    except (ValueError, RecursionError):
        return ()
