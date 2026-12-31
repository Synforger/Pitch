"""Whether a class of a code, or an object it makes by name, may run something a reading does not see.
module_proof asks it of every module it loads, read_only_imports of the code of the line.

A reading tells some calls by their name alone (`k.encode(p)` reads), and some code runs where no call is written
(`k[p]`, `p in k`, `with k`, a property). A class that has such a hand makes neither true of its values, so a code
with such a class takes no imported call for reading. The classes are not proven hand by hand: it is enough that
one has such a name, takes a parent this cannot tell, or is made as the code runs. An object whose attributes are
named as it is made (`argparse.Namespace`) counts as such a class.
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterator

from code_writes import python
from syntax_trees import walked_of

#: The builtin types a class may be made of: their hands read the value or change it alone.
DATA_BASES = frozenset({"str", "int", "float", "bytes", "dict", "list", "tuple", "set", "frozenset"})
#: The decorators a method or a class may have: none of them gives a name another thing to run.
PLAIN_METHOD_DECORATORS = frozenset({"staticmethod", "classmethod"})
PLAIN_CLASS_DECORATORS = frozenset({"dataclasses.dataclass"})
#: Calls that make an object, or a class, with attributes of the names they are handed.
NAMING_MAKERS = frozenset({"argparse.Namespace", "collections.namedtuple", "dataclasses.make_dataclass",
                           "typing.NamedTuple"})


def may_run_unseen(reader: python._Reader, is_loaded_class: Callable[[ast.expr], bool]) -> bool:
    """Whether a class of `reader`'s code, or one it makes as it runs, may run something a reading does not see.
    `is_loaded_class` tells whether a base is a class of a module that was itself asked this."""
    for call in walked_of(reader._tree, ast.Call):
        name = reader._dotted(call.func)
        if name in NAMING_MAKERS or name == "type" and len(call.args) != 1:
            return True
    own = {cls.name for cls in walked_of(reader._tree, ast.ClassDef)}
    return any(_has_a_hand(reader, cls, own, is_loaded_class) for cls in walked_of(reader._tree, ast.ClassDef))


def _runs_unseen(name: str) -> bool:
    """Whether a reading takes a method or an attribute of this name for one that only reads, or Python runs it
    where no call is written."""
    return (name in python.PURE_METHODS or name in python.GROWS or name in python.TEXT_OR_DATE_METHODS
            or name == "open" or name.startswith("is_") or python._data_attribute(name)
            or name.startswith("__") and name.endswith("__") and name != "__init__")


def _has_a_hand(reader: python._Reader, cls: ast.ClassDef, own: set[str],
                is_loaded_class: Callable[[ast.expr], bool]) -> bool:
    if cls.keywords or any(reader._dotted(each.func if isinstance(each, ast.Call) else each)
                           not in PLAIN_CLASS_DECORATORS for each in cls.decorator_list):
        return True
    if not all(isinstance(base, ast.Name) and base.id in own or _is_data_base(reader, base) or is_loaded_class(base)
               for base in cls.bases):
        return True
    for node in ast.walk(cls):
        if node is not cls and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if _runs_unseen(node.name) or not isinstance(node, ast.ClassDef) and any(
                    reader._dotted(each) not in PLAIN_METHOD_DECORATORS for each in node.decorator_list):
                return True
    return _names_a_hand(reader, cls)


def _is_data_base(reader: python._Reader, base: ast.expr) -> bool:
    name = reader._dotted(base)
    if name is None:
        return False
    return (name in DATA_BASES or name in python.PLAIN_BASES or name in python._EXCEPTIONS
            or bool(python.EXCEPTION_CLASS.fullmatch(name.rpartition(".")[2])))


def _names_a_hand(reader: python._Reader, cls: ast.ClassDef) -> bool:
    """Whether the class gives a name that runs unseen something other than data: in its body, a value that is not
    written out (`encode = os.remove`); on a value of its own, one that is neither written out nor a parameter."""
    for node in _class_level(cls):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(target, ast.Name) and _runs_unseen(target.id) for target in targets) \
                    and not _is_written_out(reader, node.value):
                return True
    for method in ast.walk(cls):
        if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        parameters = {part.arg for part in ast.walk(method.args) if isinstance(part, ast.arg)}
        plain = {id(target) for node in ast.walk(method) if isinstance(node, (ast.Assign, ast.AnnAssign))
                 and (isinstance(node.value, ast.Constant)
                      or isinstance(node.value, ast.Name) and node.value.id in parameters)
                 for target in (node.targets if isinstance(node, ast.Assign) else [node.target])}
        if any(isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load) and _runs_unseen(node.attr)
               and id(node) not in plain for node in ast.walk(method)):
            return True
    return False


def _class_level(cls: ast.ClassDef) -> Iterator[ast.AST]:
    """The statements of a class's body, those under an `if` or a `try` too, the bodies of its methods left out."""
    pending: list[ast.AST] = list(cls.body)
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            pending += ast.iter_child_nodes(node)


def _is_written_out(reader: python._Reader, value: ast.expr) -> bool:
    """Whether a value is data as written, or a field of a dataclass (what it is given is judged where it stands)."""
    if isinstance(value, ast.Call):
        return reader._dotted(value.func) == "dataclasses.field"
    return all(isinstance(part, python.BUILT_OF) for part in ast.walk(value))
