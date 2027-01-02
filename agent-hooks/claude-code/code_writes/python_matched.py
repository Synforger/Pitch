"""The strings Python code only matches other text with, for the reading of what it writes (code_writes.python, which
gives these out): a glob among them is a pattern the code compares, so it names no place (`line.endswith("/*")`)."""

from __future__ import annotations

import ast
import re

from syntax_trees import parsed, walked

#: Methods of a string whose first argument is what they look for in it. `replace` is one only where a second argument
#: follows: a path's `replace` takes one, the place it moves the file to.
LOOKING_METHODS = frozenset({"count", "endswith", "find", "index", "lstrip", "partition", "removeprefix",
                             "removesuffix", "replace", "rfind", "rindex", "rpartition", "rsplit", "rstrip", "split",
                             "startswith", "strip"})
#: The calls of `re` whose first argument is the pattern.
RE_CALLS = frozenset({"compile", "findall", "finditer", "fullmatch", "match", "search", "split", "sub", "subn"})
#: A character that makes a string a pattern.
PATTERN_SIGN = re.compile(r"[*?\[]")
#: The comparisons that hold a string against another.
MATCHES = (ast.Eq, ast.NotEq, ast.In, ast.NotIn)


def blanked(code: str, strings: list[ast.expr]) -> str:
    """`code` with each of `strings`, nodes of its tree, written as an empty string."""
    source = code.encode("utf-8", "surrogatepass")
    starts = [0]        # where each line starts, in bytes, as the tree counts its columns
    for line in source.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    for text in sorted(strings, key=lambda node: (node.lineno, node.col_offset), reverse=True):
        start = starts[text.lineno - 1] + text.col_offset
        end = starts[text.end_lineno - 1] + text.end_col_offset
        source = source[:start] + b'""' + source[end:]
    return source.decode("utf-8", "surrogatepass")


def without_matched_globs(code: str) -> str:
    """`code` with every pattern it only matches with written as an empty string: a string that holds `*`, `?` or `[`
    and is a statement of its own (a docstring), an operand of `==`, `!=`, `in` or `not in`, what a string's method
    looks for, or the pattern of a call of `re`. A string kept under a name, or handed to any other call, stays. Code
    that does not parse is given as it is."""
    try:
        tree = parsed(code)
    except (SyntaxError, ValueError):
        return code
    nodes = walked(tree)
    modules = {(alias.asname or alias.name).partition(".")[0]: alias.name for node in nodes
               if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
    found: dict[int, ast.Constant] = {}
    for node in nodes:
        for each in _matched(node, modules):
            if isinstance(each, ast.Constant) and isinstance(each.value, str) and PATTERN_SIGN.search(each.value):
                found[id(each)] = each
    return blanked(code, list(found.values())) if found else code


def _matched(node: ast.AST, modules: dict[str, str]) -> list[ast.expr]:
    """The expressions `node` only matches with; `modules` maps a name bound by an import to what it imports."""
    if isinstance(node, ast.Expr):
        return [node.value]
    if isinstance(node, ast.Compare) and all(isinstance(operator, MATCHES) for operator in node.ops):
        return _items([node.left, *node.comparators])
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args):
        return []
    holder = node.func.value.id if isinstance(node.func.value, ast.Name) else None
    if holder in modules:       # `shlex.split(line)` is handed the line it cuts, not what it looks for
        return node.args[:1] if modules[holder] == "re" and node.func.attr in RE_CALLS else []
    if holder in ("str", "bytes") or node.func.attr not in LOOKING_METHODS \
            or node.func.attr == "replace" and len(node.args) < 2:
        return []
    return _items(node.args[:1])


def _items(expressions: list[ast.expr]) -> list[ast.expr]:
    """`expressions`, a tuple, list or set written among them given as what it holds."""
    return [each for expression in expressions
            for each in (expression.elts if isinstance(expression, (ast.Tuple, ast.List, ast.Set)) else [expression])]
