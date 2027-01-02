"""The strings a file of Python adds onto the words it is handed (`root + "/name"`, `root += "/name"`), and the
paths the code composes of each with the words the line hands it.

Such a string is no path by itself, though it starts with `/`: where the words give the sum a path the code alone
does not, area-guard (joined_places) looks after the call at that path in its place. Pure: it reads no file.
"""

from __future__ import annotations

import ast
from typing import NamedTuple

import code_git
from syntax_trees import walked

#: Stands in every word the command does not hand, and in the folders above one.
UNGIVEN_MARK = "\x01ungiven"
#: The word written for one the command does not hand: its folder holds the mark too.
UNGIVEN = f"{UNGIVEN_MARK}/{UNGIVEN_MARK}"
#: What ends a text that is set apart from what follows it (`found + ":" + "/usr/bin"`).
_APART = (" ", "\t", "\n", ":", ",", ";", "=")


class Join(NamedTuple):
    """One string added to what the words make."""

    added: str                          # the source of what is added
    wholes: tuple[str | None, ...]      # each path only the words give the sum, None where one names no folder
    alone: tuple[str, ...]              # each path the code gives the sum without them


def joins(code: str, opened: str, file: str | None, untold: tuple[str, ...]) -> tuple[list[Join], str]:
    """(the strings starting with `/` that `code` adds where the words make the sum a path, `code` with each of them
    left empty). A list added, a string after a separator and a sum the code composes nothing of are none of them.
    `opened` is `code` with the words written out (code_writes.python.with_arguments), `file` the file it was read
    from, and `untold` what marks a word of `opened` that names no folder."""
    try:
        tree = ast.parse(code)
        plain, filled = _additions(code_git.parsed(code)), _additions(code_git.parsed(opened))
    except (SyntaxError, ValueError, RecursionError):
        return [], code
    additions = _additions(tree)
    # writing the words out neither adds an addition nor takes one away, so the two come in one order
    if len(filled) != len(additions):
        return [], code
    found: list[Join] = []
    for node, before, after in zip(additions, plain, filled):
        if not _text_at(_added(node), 0).startswith("/") or _text_at(_joined_to(node), -1).endswith(_APART):
            continue
        alone = _sums(code, file, before)
        wholes = tuple(None if any(word in value for word in untold) else value
                       for value in _sums(opened, file, after) if value not in alone)
        if wholes:
            found.append(Join(ast.unparse(_added(node)), wholes, alone))
            setattr(node, "value" if isinstance(node, ast.AugAssign) else "right", ast.Constant(""))
    return found, ast.unparse(tree) if found else code


def _additions(tree: ast.Module) -> list[ast.BinOp | ast.AugAssign]:
    """Each `a + b` of the tree and each `name += b`."""
    return [node for node in walked(tree)
            if isinstance(node, (ast.BinOp, ast.AugAssign)) and isinstance(node.op, ast.Add)
            and (isinstance(node, ast.BinOp) or isinstance(node.target, ast.Name))]


def _added(node: ast.BinOp | ast.AugAssign) -> ast.expr:
    return node.value if isinstance(node, ast.AugAssign) else node.right


def _joined_to(node: ast.BinOp | ast.AugAssign) -> ast.expr:
    """What is added to: the left of `+`, the name of `+=` as it reads."""
    return ast.Name(node.target.id, ast.Load()) if isinstance(node, ast.AugAssign) else node.left


def _text_at(node: ast.expr, end: int) -> str:
    """The text the code writes at the start (`end` 0) or the end (-1) of the string `node` makes, "" where that is
    no text of the code: of a literal, an f-string, a sum, and the format of `%` and `.format`."""
    while True:
        if isinstance(node, ast.JoinedStr) and node.values:
            node = node.values[end]
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            node = node.left if end == 0 else node.right
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            node = node.left
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            node = node.func.value
        else:
            return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""


def _sums(code: str, file: str | None, node: ast.BinOp | ast.AugAssign) -> tuple[str, ...]:
    """The paths `code` composes for `node`, an addition of its tree."""
    whole = ast.copy_location(ast.BinOp(_joined_to(node), ast.Add(), _added(node)), node)
    return tuple(value for value, _ in code_git.python_paths(code, file, [(node, whole)]))
