"""Where Python code puts a given name into a mapping or takes it out of one, whichever mapping: its environment, a
copy of it, or what it hands a run as one. Asked by the entry guard (`area-guard.py`, tab_refusal) over the reading
`python` keeps of the code.

The reading of the environment in python_commands (environment_given) answers with names only, and with none at all
once the environment is copied under another name or changed by `update`; here each place is listed with the value it
gives.

Judgement of a syntax tree: it reads no file and asks no one.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator

from code_writes import python

#: The calls that give the key of their first argument the value of their second, and those that take it out.
GIVING = frozenset({"os.putenv", "posix.putenv"})
TAKING = frozenset({"os.unsetenv", "posix.unsetenv"})
#: The calls that read a variable of the environment back.
READING = frozenset({"os.environ.get", "os.getenv"})


def environment_puts(code: str, keys: tuple[str, ...]) -> list[tuple[str, str | None]] | None:
    """(the key, the word it is given) for each place `code` puts one of `keys` into a mapping, None for the word
    where it takes the key out; None for code that does not parse. The word is `$NAME` where the value is that
    variable of the environment read back, `_` where the code does not hold it."""
    try:
        reader = python._reader(code)
        return [(key, None if value is None else _given(reader, value))
                for node in reader._nodes for spelled, value in _puts(reader, node)
                if (key := spelled if isinstance(spelled, str) else reader._word(spelled)) in keys]
    except (SyntaxError, ValueError, RecursionError):
        return None


def _puts(reader, node: ast.AST) -> Iterator[tuple[str | ast.expr, ast.AST | None]]:
    """(the key as a node or a keyword's name, the value or None) for each key `node` itself puts or takes out."""
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
            if isinstance(target, ast.Subscript) and node.value is not None:
                yield target.slice, node if isinstance(node, ast.AugAssign) else node.value
    elif isinstance(node, ast.Delete):
        yield from ((target.slice, None) for target in node.targets if isinstance(target, ast.Subscript))
    elif isinstance(node, ast.Dict):
        yield from ((key, value) for key, value in zip(node.keys, node.values) if key is not None)
    elif isinstance(node, ast.Call):
        name = reader._dotted(node.func) or ""
        method = node.func.attr if isinstance(node.func, ast.Attribute) else name
        if name in GIVING or method == "setdefault":
            if len(node.args) == 2:
                yield node.args[0], node.args[1]
        elif name in TAKING or method == "pop":
            if node.args:
                yield node.args[0], None
        elif method in ("update", "dict"):
            yield from ((keyword.arg, keyword.value) for keyword in node.keywords if keyword.arg)


def _given(reader, value: ast.AST) -> str:
    value = reader._value(value)
    if isinstance(value, ast.Subscript) and reader._dotted(value.value) == "os.environ":
        return f"${reader._word(value.slice)}"
    if isinstance(value, ast.Call) and reader._dotted(value.func) in READING and value.args:
        return f"${reader._word(value.args[0])}"
    return reader._word(value)
