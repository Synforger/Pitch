"""Whether a function of a local module only reads, told from the module's text. read_only_imports asks.

A module is found where exactly one file stands for its name in every folder the call looks in. It is taken only
when importing it only reads, it cannot change what a name or an import stands for (import_folders), no class of it
may run something unseen (class_hands), and nothing of it is known to write: a function nothing asks about may be
called beside the one asked, handed no value. A function
of it only reads when everything it runs does: every call is one the reader knows as reading, or one of a function
of such a module, followed the same way, it hands nothing on that writes, and it puts nothing into a value its
caller or its module holds (a path put into a list could be written from there, where no call of the code shows
it). Anything else, and anything this cannot tell, is no.
"""

from __future__ import annotations

import ast
import functools
import importlib
import importlib.machinery
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import NamedTuple

from calls import texts
from code_writes import class_hands, import_folders, python
from programs import registry
from syntax_trees import parsed, walked_of

#: How many local modules one call's imports are followed through, and how many characters of them are read.
MAX_MODULES = 16
MAX_CHARACTERS = 512 * 1024
#: How many functions one proof runs through.
MAX_FUNCTIONS = 64
#: Functions of a module that run when a name it does not have is asked of it.
RUN_BY_ASKING = frozenset({"__getattr__", "__dir__"})
#: Methods a class is made with that run as the module is imported.
RUN_AS_CLASS_IS_MADE = frozenset({"__init_subclass__", "__set_name__", "__class_getitem__"})
#: Modules Python imports by itself from a folder of PYTHONPATH.
STARTUP_MODULES = ("sitecustomize", "usercustomize")


class _Module(NamedTuple):
    reader: python._Reader
    functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef]     # those of its top
    classes: frozenset[str]
    modules: dict[str, str]                     # a name `import x` binds -> the module
    symbols: dict[str, tuple[str, str]]         # a name `from x import y` binds from a local module -> (x, y)


def local_imports(nodes: Iterable[ast.AST]) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    """What the imports among `nodes` bind of modules that are not the standard library's: the names of modules,
    and the names taken from one."""
    modules: dict[str, str] = {}
    symbols: dict[str, tuple[str, str]] = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            modules.update({alias.asname or alias.name.split(".")[0]: alias.name for alias in node.names
                            if python._outside_standard_library(alias.name)})
        elif isinstance(node, ast.ImportFrom) and python._outside_standard_library(node.module or ""):
            symbols.update({alias.asname or alias.name: (node.module or "", alias.name) for alias in node.names})
    return modules, symbols


class ModuleProof:
    """The local modules of one call, loaded as they are asked for. `here` is the folder the call stands in, which a
    relative entry of `sys.path` is taken from, whichever module adds it."""

    def __init__(self, folders: Iterable[Path], here: str) -> None:
        self._folders = list(dict.fromkeys(folders))
        self._here = here
        self._modules: dict[str, _Module] = {}
        self._places: dict[str, Path] = {}
        self._characters = 0
        self._proven: set[tuple[str, str]] = set()

    def load(self, name: str) -> bool:
        """Whether `name` and what it imports can be taken: found, and only reading as it is imported."""
        if name in self._places:
            return True
        path = self._place(name)
        if path is None or len(self._places) >= MAX_MODULES:
            return False
        text = texts.disk_text(path)
        if text is None:
            return False
        self._characters += len(text)
        if self._characters > MAX_CHARACTERS:
            return False
        try:
            tree = parsed(text)
        except (SyntaxError, ValueError, RecursionError):
            return False
        self._places[name] = path
        reader = python._Reader(text, tree)
        added = import_folders.of(reader, str(path), self._here)
        if added is None:
            return False
        self._folders += [folder for folder in added if folder not in self._folders]
        top = list(_top(tree))
        modules, symbols = local_imports(top)
        functions = {node.name: node for node in top if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                     and node in tree.body}
        classes = [node for node in top if isinstance(node, ast.ClassDef)]
        methods = {id(item) for cls in classes for item in cls.body}
        if any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))       # one under an `if` or a `try`
               and node not in tree.body and id(node) not in methods for node in top):
            return False
        if RUN_BY_ASKING & set(functions) or any(
                cls.keywords or any(getattr(item, "name", None) in RUN_AS_CLASS_IS_MADE for item in cls.body)
                for cls in classes):
            return False
        module = self._modules[name] = _Module(reader, functions, frozenset(cls.name for cls in classes),
                                               modules, symbols)
        # also what a function imports as it runs: a call of the code may bring it in before the one asked about
        anywhere = local_imports(walked_of(tree, ast.Import, ast.ImportFrom))
        imported = [*anywhere[0].values(), *(source for source, _ in anywhere[1].values())]
        return all(map(self.load, imported)) and not self.may_run_unseen(reader, *anywhere) \
            and not _holds_a_writer(reader) and not _calls_a_writer(reader) \
            and self._runs_reading(module, top, _bound(top))

    def may_run_unseen(self, reader: python._Reader, modules: dict[str, str],
                       symbols: dict[str, tuple[str, str]]) -> bool:
        """Whether a class of a code that takes `modules` and `symbols` from loaded modules may run something a
        reading does not see (class_hands)."""
        def is_loaded_class(base: ast.expr) -> bool:
            if isinstance(base, ast.Name) and base.id in symbols:
                source, name = symbols[base.id]
            elif isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name) and base.value.id in modules:
                source, name = modules[base.value.id], base.attr
            else:
                return False
            return source in self._modules and name in self._modules[source].classes

        return class_hands.may_run_unseen(reader, is_loaded_class)

    def only_reads(self, name: str, function: str) -> bool:
        """Whether calling `function` of the loaded module `name` only reads."""
        module = self._modules.get(name)
        # a name bound twice may stand for the other thing it was given
        if module is None or module.reader._counts.get(function) != 1:
            return False
        if function in module.symbols:
            return self.only_reads(*module.symbols[function])
        node = module.functions.get(function)
        if node is None \
                or any(module.reader._dotted(each) not in python.WRAPPING_DECORATORS for each in node.decorator_list):
            return False
        if (name, function) in self._proven:
            return True
        if len(self._proven) >= MAX_FUNCTIONS:
            return False
        inside = [part for statement in node.body for part in ast.walk(statement)]
        if any(isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Global, ast.Nonlocal,
                                 ast.Import, ast.ImportFrom))
               or isinstance(part, ast.Delete) and not all(isinstance(each, ast.Name) for each in part.targets)
               for part in inside) or _fills_what_it_was_not_given_new(node, inside):
            return False
        proven = set(self._proven)
        self._proven.add((name, function))      # ahead of the walk, so that a function that calls itself ends
        parts = [*inside, *(part for default in [*node.args.defaults, *filter(None, node.args.kw_defaults)]
                            for part in ast.walk(default))]
        if self._runs_reading(module, parts, _bound(list(ast.walk(node)))):
            return True
        self._proven = proven       # what was proven meanwhile may have taken this one for reading
        return False

    def settled(self) -> bool:
        """Whether every module loaded is still the one file of its name, now that all added folders are known."""
        return all(self._place(name) == path for name, path in self._places.items())

    def _place(self, name: str) -> Path | None:
        """The one source file importing `name` can run: None for a package, compiled code, an installed module,
        a second file of the name, or a folder that stands a file in for one Python would take itself."""
        if not name.isidentifier() or name in sys.stdlib_module_names or _installed(name):
            return None
        found: dict[Path, Path] = {}
        for folder in self._folders:
            if not folder.exists():
                continue
            try:
                entries = list(folder.iterdir())
            except OSError:
                return None
            for entry in entries:
                stem, _, ending = entry.name.partition(".")
                is_code = ending.rpartition(".")[2] in ("py", "pyc", "so", "pyd")
                if is_code and (stem in STARTUP_MODULES or stem in sys.stdlib_module_names):
                    return None
                if stem == name and (entry.is_dir() or is_code):
                    found[entry.resolve()] = entry
        if len(found) != 1:
            return None
        path = next(iter(found.values()))
        return path if path.name == f"{name}.py" and path.is_file() else None

    def _runs_reading(self, module: _Module, parts: Iterable[ast.AST], bound: set[str]) -> bool:
        """Whether running `parts` of `module`, where `bound` are the names given values there, only reads."""
        parts = list(parts)
        reader = module.reader
        called = {id(part.func) for part in parts if isinstance(part, ast.Call)}
        inner = {id(part.value) for part in parts if isinstance(part, ast.Attribute)}
        annotations = reader._never_handed()
        for part in parts:
            if isinstance(part, ast.Call):
                if not self._call_reads(module, part, bound):
                    return False
            elif isinstance(part, (ast.Name, ast.Attribute)) and isinstance(part.ctx, ast.Load) \
                    and id(part) not in called | inner | annotations \
                    and not self._hand_reads(module, part, bound):
                return False
        return True

    def _call_reads(self, module: _Module, call: ast.Call, bound: set[str]) -> bool:
        function, reader = call.func, module.reader
        if isinstance(function, ast.Name):
            if function.id in bound or function.id in module.classes:
                return False
            if function.id in module.functions or function.id in module.symbols:
                return self._own_reads(module, function.id)
        elif isinstance(function, ast.Attribute):
            if isinstance(function.value, ast.Name) and function.value.id in module.modules \
                    and function.value.id not in bound:
                alias = function.value.id
                return reader._counts.get(alias) == 1 and self.only_reads(module.modules[alias], function.attr)
        else:
            return False
        name = reader._dotted(function)
        if name is None and isinstance(function, ast.Attribute):
            if function.attr in python.PATH_TRANSFERS and (call.args or call.keywords):
                return False
            if function.attr in python.TEXT_OR_DATE_METHODS:
                return True
        return name in python.BASE_FOLDERS or reader._only_reads(call)

    def _own_reads(self, module: _Module, name: str) -> bool:
        """only_reads of a function `module` names."""
        own = next(key for key, value in self._modules.items() if value is module)
        return self.only_reads(own, name)

    def _taken_reads(self, source: str, name: str) -> bool:
        """Whether handing on `name`, taken from the loaded module `source`, hands on nothing that may write."""
        origin = self._modules.get(source)
        if origin is None or name in origin.modules:
            return False
        if name in origin.functions or name in origin.symbols:
            return self.only_reads(source, name)
        if name in origin.classes:
            return bool(python.EXCEPTION_CLASS.fullmatch(name))
        if name in origin.reader._modules:         # what it takes of the standard library itself
            return _is_reading_name(python._canonical(origin.reader._modules[name]))
        return True

    def _hand_reads(self, module: _Module, part: ast.Name | ast.Attribute, bound: set[str]) -> bool:
        """Whether naming `part` other than to call it hands on nothing that may write."""
        reader = module.reader
        if isinstance(part, ast.Name):
            if part.id in bound:
                return True
            if part.id in module.functions:
                return self._own_reads(module, part.id)
            if part.id in module.symbols:
                return reader._counts.get(part.id) == 1 and self._taken_reads(*module.symbols[part.id])
            if part.id in module.classes:
                return bool(python.EXCEPTION_CLASS.fullmatch(part.id))
            if part.id not in reader._modules:
                return part.id not in python._opens()
        elif isinstance(part.value, ast.Name) and part.value.id in module.modules and part.value.id not in bound:
            alias = part.value.id
            return reader._counts.get(alias) == 1 and self._taken_reads(module.modules[alias], part.attr)
        name = reader._dotted(part)
        if name is None:
            attribute = part.attr
            if attribute in python._receiver_writes() or attribute == "open" or attribute in python.PATH_TRANSFERS:
                return False
            return attribute in python.PURE_METHODS or attribute in python.GROWS \
                or python._data_attribute(attribute) or reader._used_up(part)
        return _is_reading_name(name)


def _calls_a_writer(reader: python._Reader) -> bool:
    """Whether anywhere in a module's code a call known to write stands, or a command is run by a code that spells
    the name of a program that writes or removes."""
    programs = python._command_writers() | registry.names_with_any(["removes"])
    spells_one = any(word.rpartition("/")[2] in programs for node in walked_of(reader._tree, ast.Constant)
                     if isinstance(node.value, str) for word in node.value.split())
    for call in walked_of(reader._tree, ast.Call):
        name = reader._dotted(call.func)
        if name is not None and (python.RUNS_COMMAND.fullmatch(name) or python.RUNS_COMMAND_TOO.fullmatch(name)):
            if spells_one:
                return True
        elif name in python.BEYOND_THE_CODE_CALLS or reader._targets(call, known_writes_only=True):
            return True
    return False


def _holds_a_writer(reader: python._Reader) -> bool:
    """Whether anywhere in a module's code something of the standard library that may write is named other than to
    call it: a function nothing asks about could hand it back, to be called by a name the asked function reads."""
    called = {id(call.func) for call in walked_of(reader._tree, ast.Call)}
    inner = {id(part.value) for part in walked_of(reader._tree, ast.Attribute)}
    skipped = called | inner | reader._never_handed()
    for part in walked_of(reader._tree, ast.Name, ast.Attribute):
        if id(part) in skipped or not isinstance(part.ctx, ast.Load):
            continue
        root = part
        while isinstance(root, ast.Attribute):
            root = root.value
        if not isinstance(root, ast.Name):
            continue
        if root.id in reader._modules and not python._outside_standard_library(reader._modules[root.id]):
            name = reader._dotted(part)
            if name is None or not (_is_reading_name(name) or _is_standard_data(name)):
                return True
        elif part is root and root.id in python._opens() and root.id not in reader._counts:
            return True
    return False


def _is_standard_data(name: str) -> bool:
    """Whether a standard module holds a string or a number under the dotted name (`os.devnull`): nothing to call."""
    module, _, attribute = name.rpartition(".")
    return module in python.LOCAL_MODULES \
        and isinstance(getattr(importlib.import_module(module), attribute, None), (str, bytes, int, float))


def _is_reading_name(name: str) -> bool:
    """Whether the dotted name of a standard module's thing is one that writes nothing: a pure function, data, a
    constant or an exception."""
    last = name.rpartition(".")[2]
    return python._pure(name) or name in python.MODULE_VALUES or python._part_of_module_value(name) \
        or last.isupper() or bool(python.EXCEPTION_CLASS.fullmatch(last))


def _top(tree: ast.Module) -> Iterator[ast.AST]:
    """The nodes that run as the module is imported: everything but the bodies of its functions and of
    `if __name__ == "__main__":`."""
    pending: list[ast.AST] = list(tree.body)
    while pending:
        node = pending.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            pending += [*node.decorator_list, *node.args.defaults, *filter(None, node.args.kw_defaults)]
        elif isinstance(node, ast.If) and ast.unparse(node.test) in ("__name__ == '__main__'",
                                                                     "'__main__' == __name__"):
            pending += node.orelse
        else:
            pending += ast.iter_child_nodes(node)


def _fills_what_it_was_not_given_new(function: ast.FunctionDef | ast.AsyncFunctionDef, inside: list[ast.AST]) -> bool:
    """Whether `function` puts into, or changes a part of, a value that is not under a name of its own: a parameter
    or a name of its module."""
    parameters = {part.arg for part in ast.walk(function.args) if isinstance(part, ast.arg)}
    own = {part.id for part in inside if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store)} - parameters
    filled = [part.func.value for part in inside if isinstance(part, ast.Call)
              and isinstance(part.func, ast.Attribute) and part.func.attr in python.GROWS]
    filled += [part.value for part in inside
               if isinstance(part, (ast.Subscript, ast.Attribute)) and not isinstance(part.ctx, ast.Load)]
    for holder in filled:
        while isinstance(holder, (ast.Attribute, ast.Subscript, ast.Call)):
            holder = holder.func if isinstance(holder, ast.Call) else holder.value
        if not (isinstance(holder, ast.Name) and holder.id in own):
            return True
    return False


def _bound(parts: list[ast.AST]) -> set[str]:
    """The names something among `parts` gives a value: a call of one runs what the name was given."""
    return {part.arg for part in parts if isinstance(part, ast.arg)} \
        | {part.id for part in parts if isinstance(part, ast.Name) and not isinstance(part.ctx, ast.Load)}


@functools.lru_cache(maxsize=None)
def _installed(name: str) -> bool:
    """Whether an installed package has the name too: Python would take it ahead of a folder added at the end."""
    packages = [path for path in sys.path if path.endswith(("site-packages", "dist-packages"))]
    return importlib.machinery.PathFinder.find_spec(name, packages) is not None
