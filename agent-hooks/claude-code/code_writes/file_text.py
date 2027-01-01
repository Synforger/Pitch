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
#: What runs what it is handed as code: a text, bytes, a file or a module it names. By method name whatever it is
#: called on (an interpreter, a profiler, a debugger, a tracer, a loader, a database, an event loop), the builtins,
#: the standard modules every call of which counts, and the other dotted names. A shell command is not here: a call that
#: runs one (RUNS_COMMAND) counts every word as it is.
_RUNNING_METHODS = frozenset({
    "eval", "exec", "execute", "executemany", "executescript", "runsource", "runcode", "push", "runstring", "run",
    "runcall", "runctx", "runeval", "runfunc", "run_code", "timeit", "repeat", "Timer", "exec_module", "load_module",
    "loadTestsFromName", "loadTestsFromNames", "discover", "load_extension", "subprocess_shell", "subprocess_exec",
})
_RUNNING_BUILTINS = frozenset({"eval", "exec", "compile", "__import__", "help"})
_RUNNING_MODULES = frozenset({
    # what is loaded from bytes or a text runs what they say
    "pickle", "_pickle", "marshal", "yaml", "dill", "cloudpickle", "joblib", "shelve", "jsonpickle",
    # a file, a folder or a module that is named is run or imported; a library loaded runs as it loads
    "runpy", "importlib", "zipimport", "pkgutil", "pydoc", "site", "ctypes", "unittest",
    # a text is compiled, run, timed, profiled, traced or debugged
    "code", "codeop", "doctest", "timeit", "cProfile", "profile", "pdb", "bdb", "trace", "pty",
})
_RUNNING_NAMES = frozenset({"types.FunctionType", "types.CodeType", "logging.config.fileConfig",
                            "logging.config.dictConfig", "logging.config.listen", "os.startfile"})
#: The reads of a path, whose answer nothing can be put into (a text or bytes), and those of an open file.
_PATH_READS = frozenset({"read_text", "read_bytes"})
_HANDLE_READS = frozenset({"read", "readline"})
#: The methods that only look something up in what they are called on: what they are handed stays out of it.
_LOOKUPS = frozenset({"get", "keys", "values", "items", "count", "index", "startswith", "endswith"}) | TEXT_CUTS
#: How long a written-out text handed to a cut may be to be a separator and no name of a file.
_SEPARATOR_CHARS = 2
#: The calls that reach a value by the spelling of its name, so its uses are not all in sight (`vars()` too).
_BY_SPELLING = frozenset({"eval", "exec", "globals", "locals", "builtins.eval", "builtins.exec"})
#: The modules whose calls may answer with a path though they are handed none (`os.getcwd()`, `Path.home()`).
_PATH_SOURCES = ("os.", "pathlib.", "tempfile.")


def _is_separator(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and (not isinstance(node.value, (str, bytes))
                                               or 0 < len(node.value) <= _SEPARATOR_CHARS)


class FileText:
    """The values of one tree of code, asked with what its reader knows: the parent of each node, where each name is
    read, what each name is given, what the code defines and imports, and the dotted name a function stands for."""

    def __init__(self, *, nodes: list[ast.AST], parents: dict[int, ast.AST], reads: dict[str, list[ast.Name]],
                 values: dict[str, list[ast.AST]], assigned: dict[str, list[tuple[ast.AST, ast.AST]]],
                 counts: dict[str, int], functions: dict[str, ast.AST], classes: dict[str, ast.ClassDef],
                 modules: dict[str, str], dotted: Callable[[ast.AST], str | None],
                 makes_a_value: Callable[[ast.expr], bool]) -> None:
        self._nodes, self._parents, self._reads = nodes, parents, reads
        self._values, self._assigned, self._counts = values, assigned, counts
        self._functions, self._classes, self._modules, self._dotted = functions, classes, modules, dotted
        self._makes_a_value = makes_a_value

    def runs_text(self, call: ast.Call) -> bool:
        """Whether `call` runs what it is handed as code, or hands something that does to be called
        (`map(exec, lines)`): what such a text names is not told by where it was read."""
        return self._runs(call.func) or any(
            isinstance(part, (ast.Name, ast.Attribute)) and self._runs(part)
            for arg in [*call.args, *(k.value for k in call.keywords)] for part in ast.walk(arg))

    def _runs(self, function: ast.expr) -> bool:
        # a name this Python does not have (`os.startfile` off Windows) is spelled with `?.` in front
        name = (self._dotted(function) or "").removeprefix("?.")
        module, _, last = name.rpartition(".")
        if name in _RUNNING_BUILTINS | _RUNNING_NAMES or module == "builtins" and last in _RUNNING_BUILTINS:
            return True
        if module.partition(".")[0] in _RUNNING_MODULES:
            return not last.startswith(("safe_", "dump"))
        return isinstance(function, ast.Attribute) and function.attr in _RUNNING_METHODS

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
        cut of it, every argument for another call. A read is handed no written-out name and a cut a separator at most
        (`ConfigParser.read(path)` answers with the path). None where the value cannot be one: a method or a function
        the code defines answers with what its body says, what runs a text answers with anything, and a call handed
        nothing answers from elsewhere."""
        method = call.func.attr if isinstance(call.func, ast.Attribute) else None
        if method is not None and (method in self._functions or method in self._values or self._puts_attribute(method)):
            return None
        inputs = [*call.args, *(k.value for k in call.keywords)]
        if method in READ_IN_METHODS:
            named = [arg for arg in inputs if not isinstance(arg, ast.Constant) or isinstance(arg.value, (str, bytes))]
            # `read_text` takes an encoding, `get_text` a separator
            takes = method == "read_text" and all(isinstance(arg, ast.Constant) for arg in named) \
                or method == "get_text" and all(map(_is_separator, named))
            return [] if not named or takes else None
        if method in TEXT_CUTS:
            return [call.func.value] if all(map(_is_separator, inputs)) else None
        name = self._dotted(call.func)
        if name in self._functions or name in self._classes or self.runs_text(call) or name is None and method is None:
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
    def _class_bound(self) -> frozenset[str]:
        """The names the body of a class gives: what they hold is reached as an attribute of the class, where no read
        of the name shows it."""
        found: set[str | None] = set()
        pending: list[ast.AST] = [line for node in self._nodes if isinstance(node, ast.ClassDef) for line in node.body]
        while pending:
            node = pending.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                found.add(node.id)
            elif isinstance(node, (ast.MatchAs, ast.MatchStar)):
                found.add(node.name)
            elif isinstance(node, ast.MatchMapping):
                found.add(node.rest)
            pending.extend(ast.iter_child_nodes(node))
        return frozenset(filter(None, found))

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
                attr, receiver = part.func.attr, part.func.value
                if attr == "strip":
                    pending.append(receiver)
                elif not (attr in _PATH_READS and not self._is_of_a_module(receiver)
                          or attr in _HANDLE_READS and self._is_opened(receiver)):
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

    def _is_of_a_module(self, node: ast.expr) -> bool:
        """Whether `node` is read off an imported module (`part.source`): what such a value is, is not told."""
        while isinstance(node, ast.Attribute):
            node = node.value
        return isinstance(node, ast.Name) and node.id in self._modules

    def _is_opened(self, node: ast.expr) -> bool:
        """Whether `node` is a file the code opened: a call of `open`, or a name only ever given one."""
        if isinstance(node, ast.Name):
            values = self._bindings(node.id)
            return bool(values) and all(isinstance(value, ast.Call) and self._is_opened(value) for value in values)
        if not isinstance(node, ast.Call):
            return False
        if isinstance(node.func, ast.Name):
            return node.func.id == "open" and "open" not in self._counts
        return isinstance(node.func, ast.Attribute) and node.func.attr == "open" \
            and (not self._is_of_a_module(node.func.value) or self._dotted(node.func) in ("io.open", "gzip.open"))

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
            if values is None or name in self._class_bound \
                    or not all(self._brings_no_path(value, pending) for value in values) \
                    or not all(self._is_kept_clean(read, pending) for read in self._reads.get(name, ())):
                return False
        return True

    def _brings_no_path(self, node: ast.AST, pending: list[str]) -> bool:
        """Whether the value of `node` can carry no path. Any written-out text may name a file (`a.jsonl`), and so may
        what is made of one. The names `node` takes part of are added to `pending`, to be held to _takes_no_path."""
        parts = [node]
        while parts:
            part = parts.pop()
            if isinstance(part, ast.Constant):
                if isinstance(part.value, (str, bytes)):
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
                if method in _LOOKUPS and all(map(_is_separator, part.args if method in TEXT_CUTS else [])):
                    parts.extend([part.func.value, *(part.args[1:] if method == "get" else [])])
                    continue
                if self.runs_text(part) or not self._is_plain_callee(part.func, parts):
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
            elif isinstance(above, (ast.Subscript, ast.Expr, ast.Compare, ast.UnaryOp)) \
                    or isinstance(above, (ast.If, ast.While, ast.Assert, ast.IfExp)) and part is above.test \
                    or isinstance(above, ast.Call) and part in above.args and self._makes_a_value(above.func):
                return True     # what is looked up by it, compared with it or made into a text or a number of it
            elif isinstance(above, ast.Call) and not (part is above.func and isinstance(part, ast.Attribute)
                                                      and part.attr in _LOOKUPS):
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
                                        ast.BoolOp, ast.IfExp, ast.JoinedStr, ast.FormattedValue, ast.ListComp,
                                        ast.SetComp, ast.GeneratorExp, ast.DictComp, ast.Call)):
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
