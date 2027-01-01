"""Whether a value of Python's code is made of what files hold and nothing else, for code_writes/python.py: a call the
guard does not know is handed no path by such a value, so the file it was read from is not one the call writes.

A value that can be changed after it is made (a list of rows, what a parser answers) counts only while nothing can have
put a path into it: every use of its name, and of every name it goes on to, is one of those listed here."""

from __future__ import annotations

import ast
import builtins
import functools
from collections.abc import Callable

#: The methods that answer with what a file or a stream holds.
READ_IN_METHODS = frozenset({"read", "read_text", "read_bytes", "readline", "readlines", "get_text"})
#: The methods that cut a text a file holds into pieces of it.
TEXT_CUTS = frozenset({"split", "strip", "splitlines"})
#: The calls that run the text they are handed as code: what such a text names is not told by where it was read.
RUNS_ITS_TEXT = frozenset({"eval", "exec"})
#: The reads whose answer nothing can be put into afterwards (a text or bytes; `readlines` answers with a list).
_FIXED_READS = READ_IN_METHODS - {"readlines"}
#: The calls that reach a value by the spelling of its name, so its uses are not all in sight (`vars()` too).
_BY_SPELLING = frozenset({"eval", "exec", "globals", "locals"})
#: The modules whose calls may answer with a path though they are handed none (`os.getcwd()`, `Path.home()`).
_PATH_SOURCES = ("os.", "pathlib.", "tempfile.")
#: What a written-out text holds where it may name a place.
_PLACE_MARKS = ("/", "~")


class FileText:
    """The values of one tree of code, asked with what its reader knows: the parent of each node, where each name is
    read, what each name is given, what the code defines and imports, and the dotted name a function stands for."""

    def __init__(self, *, nodes: list[ast.AST], parents: dict[int, ast.AST], reads: dict[str, list[ast.Name]],
                 values: dict[str, list[ast.AST]], assigned: dict[str, list[tuple[ast.AST, ast.AST]]],
                 counts: dict[str, int], functions: dict[str, ast.AST], classes: dict[str, ast.ClassDef],
                 modules: dict[str, str], dotted: Callable[[ast.AST], str | None]) -> None:
        self._nodes, self._parents, self._reads = nodes, parents, reads
        self._values, self._assigned, self._counts = values, assigned, counts
        self._functions, self._classes, self._modules, self._dotted = functions, classes, modules, dotted

    def holds(self, node: ast.AST) -> bool:
        """Whether the value of `node` is what files hold: a call of a method of READ_IN_METHODS whose name the code
        gives nothing of its own, a cut or a subscript of such a text, a call of nothing the code defines whose every
        argument (and, for a method, the value it is called on) is one, or a name whose every binding is an assignment,
        a loop or a `with` that gives it one. A path, a written-out value or anything else that takes part makes it
        none. Read with a stack of this function's own, so that a long chain of names does not reach the depth of the
        program's."""
        pending: list[ast.AST] = [node]
        met: set[str] = set()
        changeable: set[str] = set()
        while pending:
            part = pending.pop()
            if isinstance(part, ast.Subscript):
                pending.append(part.value)
            elif isinstance(part, ast.Call):
                inputs = self._inputs(part)
                if inputs is None:
                    return False
                pending.extend(inputs)
            elif not isinstance(part, ast.Name):
                return False
            elif part.id not in met:
                met.add(part.id)
                values = self._bindings(part.id)
                if not values:
                    return False
                if not all(self._is_fixed(value) for value in values):
                    changeable.add(part.id)
                pending.extend(values)
        return not changeable or self._takes_no_path(changeable)

    def _bindings(self, name: str) -> list[ast.AST] | None:
        """What `name` is given, where every binding of it is in sight; else None."""
        values, assigned = self._values.get(name, []), self._assigned.get(name, [])
        return values if values and len(values) == len(assigned) >= self._counts.get(name, 0) else None

    def _inputs(self, call: ast.Call) -> list[ast.AST] | None:
        """What must be the text of files for the value of `call` to be one (holds): nothing for a read, the text for a
        cut of it, every argument for another call. A read and a cut are handed written-out values alone
        (`ConfigParser.read(path)` answers with the path, a separator may be one). None where the value cannot be one: a
        method or a function the code defines answers with what its body says, and a call handed nothing answers from
        elsewhere."""
        method = call.func.attr if isinstance(call.func, ast.Attribute) else None
        if method is not None and (method in self._functions or method in self._values or self._puts_attribute(method)):
            return None
        inputs = [*call.args, *(k.value for k in call.keywords)]
        written = all(isinstance(arg, ast.Constant) for arg in inputs)
        if method in READ_IN_METHODS:
            return [] if written and not any("/" in str(arg.value) for arg in inputs) else None
        if method in TEXT_CUTS:
            return [call.func.value] if written else None
        name = self._dotted(call.func)
        if name in self._functions or name in self._classes or name in RUNS_ITS_TEXT or name is None and method is None:
            return None
        if name is None:
            inputs.append(call.func.value)
        return inputs or None

    def _puts_attribute(self, attribute: str) -> bool:
        """Whether the code may give a value an `attribute` of its own: it stores one of that name, or calls `setattr`."""
        return attribute in self._stored_attributes or "setattr" in self._called

    @functools.cached_property
    def _stored_attributes(self) -> frozenset[str]:
        return frozenset(node.attr for node in self._nodes
                         if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store))

    @functools.cached_property
    def _called(self) -> frozenset[str | None]:
        """The dotted names of what the code calls."""
        return frozenset(self._dotted(node.func) for node in self._nodes if isinstance(node, ast.Call))

    @functools.cached_property
    def _reaches_by_spelling(self) -> bool:
        """Whether a call of the code may reach a value by the spelling of its name (_BY_SPELLING, `vars()`)."""
        return bool(self._called & _BY_SPELLING) or any(
            isinstance(node, ast.Call) and not node.args and self._dotted(node.func) == "vars" for node in self._nodes)

    def _is_fixed(self, node: ast.AST) -> bool:
        """Whether the value of `node` is a text or bytes, which nothing can be put into."""
        met: set[str] = set()
        pending = [node]
        while pending:
            part = pending.pop()
            if isinstance(part, ast.Subscript):
                pending.append(part.value)
            elif isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute):
                if part.func.attr == "strip":
                    pending.append(part.func.value)
                elif part.func.attr not in _FIXED_READS:
                    return False
            elif not isinstance(part, ast.Name):
                return False
            elif part.id not in met:
                met.add(part.id)
                values = self._bindings(part.id)
                if not values:
                    return False
                pending.extend(values)
        return True

    def _takes_no_path(self, names: set[str]) -> bool:
        """Whether nothing can put a path into what `names` hold: each is given only values that bring none, and read
        only where what it holds goes nowhere or goes on to a name that is held to the same."""
        if self._reaches_by_spelling:
            return False
        pending = list(names)
        met: set[str] = set()
        while pending:
            name = pending.pop()
            if name in met:
                continue
            met.add(name)
            values = self._bindings(name)
            if values is None or not all(self._brings_no_path(value, pending) for value in values) \
                    or not all(self._is_kept_clean(read, pending) for read in self._reads.get(name, ())):
                return False
        return True

    def _brings_no_path(self, node: ast.AST, pending: list[str]) -> bool:
        """Whether the value of `node` can carry no path the code names. The names it takes part of are added to
        `pending`, to be held to _takes_no_path."""
        parts = [node]
        while parts:
            part = parts.pop()
            if isinstance(part, ast.Constant):
                if isinstance(part.value, (str, bytes)) and any(mark in str(part.value) for mark in _PLACE_MARKS):
                    return False
            elif isinstance(part, ast.Name):
                if part.id in self._modules:
                    return False
                if part.id in self._counts or not hasattr(builtins, part.id):
                    pending.append(part.id)
            elif isinstance(part, ast.Call):
                method = part.func.attr if isinstance(part.func, ast.Attribute) else None
                if method in READ_IN_METHODS and self._inputs(part) is not None:
                    continue
                if not self._is_plain_callee(part.func, parts):
                    return False
                inputs = [*part.args, *(k.value for k in part.keywords)]
                if not inputs and (self._dotted(part.func) or "").startswith(_PATH_SOURCES):
                    return False
                parts.extend(inputs)
            elif isinstance(part, (ast.Attribute, ast.Subscript, ast.Slice, ast.Starred, ast.Tuple, ast.List, ast.Set,
                                   ast.Dict, ast.BinOp, ast.BoolOp, ast.UnaryOp, ast.Compare, ast.IfExp, ast.JoinedStr,
                                   ast.FormattedValue, ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp,
                                   ast.comprehension)):
                parts.extend(child for child in ast.iter_child_nodes(part)
                             if isinstance(child, (ast.expr, ast.comprehension))
                             and not isinstance(getattr(child, "ctx", None), ast.Store))
            else:
                return False
        return True

    def _is_plain_callee(self, function: ast.expr, parts: list[ast.AST]) -> bool:
        """Whether `function` is a builtin, something a module gives, or a method of a value (added to `parts`), not
        something the code made to be called."""
        if isinstance(function, ast.Name):
            return function.id not in self._functions and function.id not in self._classes \
                and (function.id in self._modules or function.id not in self._counts)
        if not isinstance(function, ast.Attribute):
            return False
        root: ast.AST = function
        while isinstance(root, ast.Attribute):
            root = root.value
        if not (isinstance(root, ast.Name) and root.id in self._modules):
            parts.append(function.value)
        return True

    def _is_kept_clean(self, read: ast.Name, pending: list[str]) -> bool:
        """Whether no path gets into what the name holds where `read` reads it. What is taken out of it, or made of it
        by a call, is followed to where that goes; a name it goes on to is added to `pending`. A use not listed here
        (returned, handed to a function the code defines) is not one."""
        part: ast.AST = read
        while True:
            above = self._parents[id(part)]
            if isinstance(above, (ast.Subscript, ast.Attribute)) and part is above.value:
                if isinstance(above.ctx, (ast.Store, ast.Del)):
                    return self._stores_no_path(above, pending) \
                        and (isinstance(above, ast.Attribute) or self._brings_no_path(above.slice, pending))
            elif isinstance(above, ast.Subscript) or isinstance(above, ast.Expr) \
                    or isinstance(above, (ast.If, ast.While, ast.Assert)) and part is above.test:
                return True
            elif isinstance(above, ast.Call):
                others = [arg for arg in [*above.args, *(k.value for k in above.keywords)]
                          if arg is not part and getattr(arg, "value", None) is not part]
                callee: list[ast.AST] = []
                if part is not above.func and not self._is_plain_callee(above.func, callee):
                    return False
                if not all(self._brings_no_path(other, pending) for other in [*others, *callee]):
                    return False
            elif isinstance(above, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.NamedExpr)) and part is above.value:
                targets = above.targets if isinstance(above, ast.Assign) else [above.target]
                return all(self._goes_on(target, pending) for target in targets)
            elif isinstance(above, (ast.For, ast.AsyncFor, ast.comprehension)) and part is above.iter:
                return self._goes_on(above.target, pending)
            elif isinstance(above, ast.withitem):
                return above.optional_vars is None or self._goes_on(above.optional_vars, pending)
            elif isinstance(above, ast.comprehension):
                return True     # one of its `if`s
            elif not isinstance(above, (ast.keyword, ast.Starred, ast.Tuple, ast.List, ast.Set, ast.Dict, ast.BinOp,
                                        ast.BoolOp, ast.UnaryOp, ast.Compare, ast.IfExp, ast.JoinedStr,
                                        ast.FormattedValue, ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                return False
            part = above

    def _goes_on(self, target: ast.AST, pending: list[str]) -> bool:
        """Adds to `pending` the names that hold what is given to `target`; False where one is not a name's."""
        if isinstance(target, (ast.Tuple, ast.List)):
            return all(self._goes_on(element, pending) for element in target.elts)
        while isinstance(target, (ast.Starred, ast.Subscript, ast.Attribute)):
            target = target.value
        if not isinstance(target, ast.Name) or target.id in self._modules:
            return False
        pending.append(target.id)
        return True

    def _stores_no_path(self, target: ast.AST, pending: list[str]) -> bool:
        """Whether what is stored at `target`, an item or an attribute, brings no path."""
        above = self._parents[id(target)]
        while isinstance(above, (ast.Tuple, ast.List, ast.Starred)):
            above = self._parents[id(above)]
        if isinstance(above, ast.Delete):
            return True
        if isinstance(above, (ast.For, ast.AsyncFor, ast.comprehension)):
            return self._brings_no_path(above.iter, pending)
        value = getattr(above, "value", None)
        return value is not None and self._brings_no_path(value, pending)
