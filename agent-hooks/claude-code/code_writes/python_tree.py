"""Reading a syntax tree, for the reading of what Python code writes (code_writes.python)."""

from __future__ import annotations

import ast
import copy
import functools
import importlib
import posixpath
import re
import shlex
import sys
import types
import typing
import warnings

from calls import run_values
from collections.abc import Iterator
from escaped_dollars import as_split
from code_writes.python_tables import (
    ARGUMENT_ALONE, ARGUMENT_REFERENCE, BUILT_OF, DATA_DUNDERS, GROWS, LOCAL_MODULES, MODULE_VALUES, NOT_PLAIN_SHELL,
    PATH_CLASSES, PATH_TRANSFERS, PURE_FUNCTIONS, PURE_METHODS, PYTHON_PROGRAM, STAT_FIELD, SYSTEM_PYTHON,
    VALUE_ATTRIBUTES)

class _PathWord(typing.NamedTuple):
    """A word an option of `type=pathlib.Path` took out: the path `maker` (the code's own name for the type)
    makes of `word`, which is how argparse hands it to the code."""

    maker: ast.expr
    word: str

def _slice_of(index: ast.Slice) -> slice | None:
    """The slice a slice of literal integers (or none) stands for, else None."""
    bounds = (index.lower, index.upper, index.step)
    if not all(bound is None or (isinstance(bound, ast.Constant) and isinstance(bound.value, int)) for bound in bounds):
        return None
    try:
        return slice(*(bound.value if bound is not None else None for bound in bounds))
    except ValueError:
        return None

def _constant_of(value: object) -> ast.expr | None:
    """The node that writes a value an option took out (text, a number, a flag, `None`, a path its `type` made of a
    word, a list of those), else None."""
    if isinstance(value, _PathWord):
        return ast.Call(copy.deepcopy(value.maker), [ast.Constant(value.word)], [])
    if value is None or isinstance(value, (str, int, float, bool)):
        return ast.Constant(value)
    if isinstance(value, list):
        items = [_constant_of(part) for part in value]
        return ast.List(items, ast.Load()) if None not in items else None
    return None

def _import_names(nodes: list[ast.AST]) -> dict[str, str]:
    """The dotted name each import binds its name to (`import a.b as c`: `c` is `a.b`; `from a import b`:
    `b` is `a.b`)."""
    names: dict[str, str] = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                first = alias.name.split(".")[0]
                names[alias.asname or first] = alias.name if alias.asname else first
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                names[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return names

def _outside_standard_library(module: str) -> bool:
    """Whether a module's name is none of the standard library's: a file beside the code or a package."""
    return module.split(".")[0] not in sys.stdlib_module_names

def _joins_text(function: ast.expr) -> bool:
    """Whether `function` is the `join` of a text written out, which makes a text of what it is handed and calls none
    of it."""
    return (isinstance(function, ast.Attribute) and function.attr == "join"
            and isinstance(function.value, ast.Constant) and isinstance(function.value.value, str))

@functools.lru_cache(maxsize=None)
def _canonical(name: str) -> str:
    """The dotted name as the modules it passes through name themselves: each step that lands on a
    module starts the name again at that module's own name (`glob.os.system` is `os.system`,
    `os.path.join` is `posixpath.join`), the name PURE_FUNCTIONS is read by.
    Only LOCAL_MODULES are imported, all of the standard library; a name under none of them is kept.
    A step this Python does not have is unknown (`?.` in front), since the code's Python may have it; a path's
    copy and move, which came with 3.14, are known to every Python."""
    parts = name.split(".")
    owner, _, method = name.rpartition(".")
    if owner in PATH_CLASSES and method in PATH_TRANSFERS:
        return name
    module = None
    for size in range(len(parts), 0, -1):
        prefix = ".".join(parts[:size])
        if _local_module(prefix):
            try:
                module = importlib.import_module(prefix)
                break
            except ImportError:
                continue
    if module is None:
        return name
    value: object = module
    canonical = [module.__name__]
    for part in parts[size:]:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if (not hasattr(value, part) and isinstance(value, types.ModuleType)
                    and _local_module(value.__name__)):
                try:
                    importlib.import_module(f"{value.__name__}.{part}")
                except ImportError:
                    pass
            if not hasattr(value, part):
                return f"?.{name}"
            value = getattr(value, part)
        canonical = [value.__name__] if isinstance(value, types.ModuleType) else [*canonical, part]
    return ".".join(canonical)

def _plain_text(node: ast.AST) -> bool:
    """Whether the expression is a string as written, or an f-string that calls and binds nothing."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    return isinstance(node, ast.JoinedStr) \
        and not any(isinstance(inner, (ast.Call, ast.NamedExpr)) for inner in ast.walk(node))

def _member_names(cls: ast.ClassDef) -> Iterator[str]:
    """The names `cls` gives a method, or a value in its body."""
    yield from (node.name for node in ast.walk(cls) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)))
    yield from (name for name, _ in run_values.class_gives(cls))

def _pure(name: str) -> bool:
    """Whether the dotted name is a function or a method of a known value that writes no file."""
    owner, _, method = name.rpartition(".")
    return (name in PURE_FUNCTIONS
            or (owner in MODULE_VALUES and (method in PURE_METHODS or method in GROWS)))

def _held_by_module(name: str) -> bool:
    """Whether the dotted name of a module's thing is a value the code holds: a pure function or a module's data
    (or a part of one, `sys.version_info.major`), but not `sys.argv`, the words the command hands the code."""
    return name != "sys.argv" and (_pure(name) or name in MODULE_VALUES or _part_of_module_value(name))

#: What of `os.environ` only reads it. Its other methods (`update`, `setdefault`, `pop`, `clear`) change the
#: environment the later subprocesses run in (`GIT_CONFIG_GLOBAL`, a `GUARD_*` switch), so they stay calls the guard
#: does not know.
ENVIRON_READS = frozenset({"get", "keys", "items", "values", "copy", "__contains__"})

#: The names of the environment a program's commands inherit, and of the calls that set it past them.
ENVIRONS = frozenset({"os.environ", "os.environb", "posix.environ"})

ENVIRON_SETTERS = frozenset({"os.putenv", "os.unsetenv", "posix.putenv", "posix.unsetenv"})

#: The calls whose run of a list is taken for what the list spells, and the options that leave it so.
LIST_RUNNERS = frozenset({"subprocess.run", "subprocess.check_output", "subprocess.check_call", "subprocess.call",
                          "subprocess.Popen"})

PLAIN_RUN_KEYWORDS = frozenset({"capture_output", "text", "universal_newlines", "encoding", "errors", "check",
                                "stdout", "stderr", "stdin", "input", "timeout", "cwd"})

#: Where an output of a run may go without going to a file.
UNFILED = frozenset({"subprocess.PIPE", "subprocess.DEVNULL", "subprocess.STDOUT"})

#: What a plain code imports (_Reader._plain): modules that hand it no frame, no loader and no memory.
PLAIN_IMPORTS = frozenset({"collections", "datetime", "fnmatch", "glob", "hashlib", "itertools", "json", "os",
                           "os.path", "pathlib", "re", "shutil", "subprocess", "sys", "textwrap", "time"})

#: What a code that shows every call imports (_Reader._shows_every_call): none of these calls a function by its name.
SIGHT_IMPORTS = PLAIN_IMPORTS | {"__future__", "tempfile"}

#: What of `sys` a plain code reads: data and the streams.
SYS_DATA = frozenset({"argv", "executable", "exit", "maxsize", "platform", "prefix", "stderr", "stdin", "stdout",
                      "version", "version_info"})

#: The names a module keeps another under that reaches what a plain code may not (`os.sys`, `shutil.os`).
OTHER_MODULES = frozenset({"builtins", "ctypes", "gc", "importlib", "inspect", "modules", "os", "shutil",
                           "subprocess", "sys"})

PLAIN_DUNDERS = frozenset({"__doc__", "__file__", "__name__"})

#: What moves the code to another folder, where an import then looks.
FOLDER_CHANGERS = frozenset({"chdir", "fchdir"})

#: The attributes that lead to a frame and what it holds (`gen.gi_frame.f_back.f_locals`).
FRAME_FIELD = re.compile(r"(?:f|gi|cr|ag|tb)_\w+")

def _reaches_in(name: str) -> bool:
    """Whether an attribute or a name imported from a module leads to another module or to what a module hides."""
    return name in OTHER_MODULES | FOLDER_CHANGERS or name.startswith("_") and name not in PLAIN_DUNDERS \
        or FRAME_FIELD.fullmatch(name) is not None

def _spelled_list(node: ast.AST | None) -> bool:
    """Whether `node` is a list or tuple written out, with no `*` in it."""
    return isinstance(node, (ast.List, ast.Tuple)) and not any(isinstance(each, ast.Starred) for each in node.elts)

def _written_out(value: ast.AST) -> Iterator[ast.AST]:
    """What of a value is written out: the parts made of BUILT_OF, reached through lists, tuples, sums and
    f-strings, with what a `*` spreads or a sum adds by name. Each node is looked at once, without recursion, so a
    sum of thousands of terms neither takes long nor breaks."""
    waiting = [(value, False)]      # (a node, whether a sum adds it)
    while waiting:
        node, added = waiting.pop()
        if isinstance(node, ast.Starred):
            yield node.value
        elif isinstance(node, (ast.List, ast.Tuple)):
            waiting.extend((each, False) for each in reversed(node.elts))
        elif isinstance(node, ast.JoinedStr):
            waiting.extend((each, False) for each in reversed(node.values))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            waiting.extend([(node.right, True), (node.left, True)])
        elif added and isinstance(node, ast.Name) or all(isinstance(part, BUILT_OF) for part in ast.walk(node)):
            yield node

def _part_of_module_value(name: str) -> bool:
    """Whether the dotted name is an attribute of one of MODULE_VALUES (`sys.version_info.major`). Those values
    are data and the standard streams, and what they hold is data or one of their pure methods; of `os.environ`,
    only what reads it (ENVIRON_READS)."""
    owner, _, attribute = name.rpartition(".")
    if owner == "os.environ":
        return attribute in ENVIRON_READS
    return owner != "sys.argv" and owner in MODULE_VALUES

def _data_attribute(attribute: str) -> bool:
    """Whether the attribute of a value is data, which handed on is not a method a known call may call: one of
    VALUE_ATTRIBUTES, a field of a stat result (STAT_FIELD) or a dunder that holds text (DATA_DUNDERS)."""
    return attribute in VALUE_ATTRIBUTES or attribute in DATA_DUNDERS or STAT_FIELD.fullmatch(attribute) is not None

def _with_handed(code: str, words: list[str]) -> str:
    """A shell's code with `$1`, `$@` and the like written out from the words it is handed."""
    from calls.arguments import shell_variants   # loaded here: calls reads Python through this module
    from calls.source import Source

    def alone(match: re.Match[str]) -> str:
        number = int(match[1] or match[2])
        return shlex.quote(words[number - 1]) if number <= len(words) else match[0]

    source = Source("bash", ARGUMENT_ALONE.sub(alone, code), tuple(words), None, True)
    return "\n".join(shell_variants(source)[0])

def _plain_commands(code: str) -> list[list[str]]:
    """The commands of shell code that is nothing but commands joined by `;`, `&&`, `||`, `|` and line ends, each as
    its words, a word it was handed written `_`; none when the code holds anything more (NOT_PLAIN_SHELL)."""
    code = ARGUMENT_REFERENCE.sub("_", code)
    if NOT_PLAIN_SHELL.search(code):
        return []
    commands: list[list[str]] = [[]]
    for line in code.split("\n"):
        lexer = shlex.shlex(as_split(line), posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            for token in lexer:
                if token in (";", "&&", "||", "|"):
                    commands.append([])
                else:
                    commands[-1].append(token)
        except ValueError:
            return []
        commands.append([])
    return [words for words in commands if words]

def _is_an_interpreter(word: str) -> bool:
    """Whether a word that names the program of a command line is an interpreter the command does not bring: a
    name with no `/` (the PATH finds it, as `python3`), a system interpreter by its whole path (SYSTEM_PYTHON), or
    one of the platform's environments, `<root>/envs/<tool>/bin/python`. A word with any other `/` (`./python`,
    `bin/python3`) is a file of the folder the command stands in, which the command may have written."""
    if "/" not in word:
        return PYTHON_PROGRAM.fullmatch(word) is not None
    if SYSTEM_PYTHON.fullmatch(word):
        return True
    try:
        import guard_places
    except ImportError:
        return False
    root = guard_places.platform_root()
    if root is None:
        return False
    prefixes = {str(root), str(root.resolve())}
    return any(re.fullmatch(re.escape(prefix) + r"/envs/(?!\.)[\w.-]+/bin/" + PYTHON_PROGRAM.pattern, word)
               for prefix in prefixes)

def _rebound_names(nodes: list[ast.AST]) -> set[str]:
    """The names something binds other than one `def` or one import: an assignment, a loop, a `with`,
    an `except`, a parameter, `global`, `del`, a pattern, a class, or a second def or import."""
    names: set[str] = set()
    defined: dict[str, int] = {}
    imported: dict[str, set[str]] = {}
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            names.update(node.names)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names.add(node.rest)
        elif isinstance(node, ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defined[node.name] = defined.get(node.name, 0) + 1
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.name.split(".")[0]
                imported.setdefault(alias.asname or bound, set()).add(alias.name if alias.asname else bound)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.setdefault(alias.asname or alias.name, set()).add(f"{node.module}.{alias.name}")
    names.update(name for name, count in defined.items() if count > 1 or name in imported)
    names.update(name for name, sources in imported.items() if len(sources) > 1)
    return names

def _string_annotations(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    """The text of the function's annotations written as strings, which `typing.get_type_hints` and the
    like evaluate as code: a path quoted inside one is a path that code names, not a word of a string."""
    arguments = function.args
    annotations = [a.annotation for a in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs,
                                          *([arguments.vararg] if arguments.vararg else []),
                                          *([arguments.kwarg] if arguments.kwarg else []))]
    return [a.value for a in (*annotations, function.returns)
            if isinstance(a, ast.Constant) and isinstance(a.value, str)]

def _body_nodes(function: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[ast.AST]:
    """The nodes of a function's body that read and give names as the function does: a function, class or lambda
    inside it is given as it stands, its body left out."""
    pending: list[ast.AST] = list(function.body)
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            pending.extend(ast.iter_child_nodes(node))

def _held_alone(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """The names a function's body gives values to that nothing outside the body reaches: not a parameter (a
    caller the reading does not follow may hand one anything), not `global` or `nonlocal`, not named by a
    function, class or lambda inside it, and not bound by a comprehension."""
    given: set[str] = set()
    shared = {each.arg for each in ast.walk(function.args) if isinstance(each, ast.arg)}
    for node in _body_nodes(function):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            given.add(node.id)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            shared.update(node.names)
        elif isinstance(node, ast.comprehension):
            shared.update(each.id for each in ast.walk(node.target) if isinstance(each, ast.Name))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            for inner in ast.walk(node):
                if isinstance(inner, ast.Name):
                    shared.add(inner.id)
                elif isinstance(inner, ast.Nonlocal):
                    shared.update(inner.names)
    return given - shared

def _binding_counts(nodes: list[ast.AST]) -> dict[str, int]:
    """How many bindings each name has: an assignment, a loop, a parameter, `global` (counted twice, since
    it reaches another scope), `del`, an `except`, a pattern, a class, a def or an import."""
    bindings: dict[str, int] = {}

    def bind(name: str) -> None:
        bindings[name] = bindings.get(name, 0) + 1

    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bind(node.id)
        elif isinstance(node, ast.arg):
            bind(node.arg)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                bind(name)
                bind(name)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bind(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            bind(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bind(node.rest)
        elif isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            bind(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bind(alias.asname or alias.name.split(".")[0])
    return bindings

#: The patterns that match every name of a folder (`glob`, `rglob`, the last part of what `glob.glob` is given).
EVERY_NAME = frozenset({"*", "**", ".*", "**/*", "**/.*"})

#: The questions that tell what kind of entry a path is and nothing of which one it is.
KIND_QUESTIONS = frozenset({"is_dir", "is_file", "is_symlink", "exists", "isdir", "isfile", "islink", "lexists"})

#: The most folders `parents[N]` is followed up: no path goes deeper.
MOST_PARENTS = 64

def _is_name(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name

def _matched_all_of(pattern: str) -> str:
    """The folder every entry of which `pattern` matches (`/a/*`, `/a/**/*`), or "" for one that chooses."""
    folder, last = posixpath.split(pattern)
    if last not in EVERY_NAME:
        return ""
    while posixpath.basename(folder) == "**":
        folder = posixpath.dirname(folder)
    return folder

def _tells_apart(test: ast.AST, names: set[str]) -> bool:
    """Whether `test` asks something of one of `names` that tells one entry from another: more than its kind."""
    of_kind = {id(inner) for node in ast.walk(test)
               if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in KIND_QUESTIONS
               for inner in ast.walk(node)}
    return any(isinstance(node, ast.Name) and node.id in names and id(node) not in of_kind for node in ast.walk(test))

def _chooses(loop: ast.AST, call: ast.Call, names: set[str]) -> bool:
    """Whether `loop` runs `call` for the entries it picks by what `names` hold and not for every one: a condition
    the call stands under, one that skips or leaves the round before it, or the condition of a comprehension."""
    nodes = list(ast.walk(loop))
    held = set(names)
    for node in nodes:
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None \
                and any(isinstance(each, ast.Name) and each.id in held for each in ast.walk(node.value)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            held.update(each.id for target in targets for each in ast.walk(target) if isinstance(each, ast.Name))

    def holds(node: ast.AST) -> bool:
        return any(inner is call for inner in ast.walk(node))

    for node in nodes:
        if isinstance(node, (ast.If, ast.IfExp, ast.While)):
            skips = isinstance(node, ast.If) and node.lineno <= call.lineno \
                and any(isinstance(inner, (ast.Continue, ast.Break, ast.Return)) for inner in ast.walk(node))
            if (skips or holds(node)) and _tells_apart(node.test, held):
                return True
        elif isinstance(node, ast.comprehension):
            if any(_tells_apart(test, held) for test in node.ifs):
                return True
        elif isinstance(node, ast.BoolOp):
            if holds(node.values[-1]) and any(_tells_apart(value, held) for value in node.values[:-1]):
                return True
        elif isinstance(node, ast.Match) and holds(node) and _tells_apart(node.subject, held):
            return True
    return False

def _aliases(nodes: list[ast.AST], bindings: dict[str, int]) -> dict[str, ast.expr]:
    """The names one plain assignment of a name or an attribute binds and nothing else binds
    (`esc = html.escape`): such a name stands for what it is given, wherever it is called. A name any
    other binding also touches (a second assignment, a loop, a parameter, `global`, `del`, a def, an
    import) is not one. `bindings` are the counts of `_binding_counts` of the same nodes."""
    return {node.targets[0].id: node.value for node in nodes
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, (ast.Name, ast.Attribute)) and bindings.get(node.targets[0].id) == 1}

def _given_once(nodes: list[ast.AST], bindings: dict[str, int]) -> dict[str, ast.expr]:
    """The names one plain assignment (`name = value`, annotated or not) binds and nothing else binds, with the value.
    `bindings` are the counts of `_binding_counts` of the same nodes."""
    given: dict[str, ast.expr] = {}
    for node in nodes:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if len(targets) == 1 and isinstance(targets[0], ast.Name) and bindings.get(targets[0].id) == 1 \
                and node.value is not None:
            given[targets[0].id] = node.value
    return given


def _is_number(node: ast.AST) -> bool:
    """Whether `node` is a number written out (`8`, `0.5`), no truth value."""
    return isinstance(node, ast.Constant) and type(node.value) in (int, float)


def _asks_if_true(node: ast.AST, part: ast.AST) -> bool:
    """Whether `node` only asks whether its `part` is true, and hands it on to nothing."""
    return isinstance(node, (ast.If, ast.While, ast.IfExp, ast.Assert)) and part is node.test \
        or isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) \
        or isinstance(node, ast.comprehension) and part in node.ifs


def _plain_targets(target: ast.AST) -> set[str] | None:
    """The names a loop's target binds, or None when it also puts a value elsewhere (`for self.x in ...`)."""
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, ast.Starred):
        return _plain_targets(target.value)
    if not isinstance(target, (ast.Tuple, ast.List)):
        return None
    found: set[str] = set()
    for element in target.elts:
        if (names := _plain_targets(element)) is None:
            return None
        found |= names
    return found

def _self_name(method: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """What a method calls the value it is called on, or None for one that is called on the class or on nothing."""
    first = [*method.args.posonlyargs, *method.args.args][:1]
    if not first or any(isinstance(each, ast.Name) and each.id in ("staticmethod", "classmethod")
                        for each in method.decorator_list):
        return None
    return first[0].arg

def _given_in(function: ast.AST) -> Iterator[tuple[ast.AST, ast.AST | None]]:
    """Each name, attribute and place a function gives a value, with the value; None for one that is a part of what it
    is given (a loop's name, an unpacking, a `with`)."""
    plain: set[int] = set()
    for node in ast.walk(function):
        targets = node.targets if isinstance(node, ast.Assign) else \
            [node.target] if isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None else []
        for target in targets:
            plain.add(id(target))
            yield target, node.value
        if isinstance(node, ast.AugAssign):
            plain.add(id(node.target))          # what it adds to is judged where it stands
    for node in ast.walk(function):
        if isinstance(getattr(node, "ctx", None), ast.Store) and id(node) not in plain:
            yield node, None

def _is_new(value: ast.AST | None) -> bool:
    """Whether a value is made where it stands, so nothing else of the code holds it: a constant, a list or the like
    written out or built by a comprehension, or an empty call of `list`, `dict` or `set`."""
    return isinstance(value, (ast.Constant, ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)) \
        or isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in ("list", "dict", "set") \
        and not value.args and not value.keywords

def _path_source(path: str) -> str:
    """`path` as code spells it. One under the home folder is spelled from `Path.home()`: in a string of code a `~`
    is a name like any other, and the readers of the source take no home folder from it."""
    if path == "~":
        return "Path.home()"
    return f"Path.home() / {path[2:]!r}" if path.startswith("~/") else repr(path)

def _may_give_itself(pattern: str) -> bool:
    """Whether a pattern of `glob` or `rglob` may give the folder it is asked of (`**`, `**/`, an empty one)."""
    parts = [part for part in pattern.split("/") if part not in ("", ".")]
    return not parts or parts[-1] == "**"

def _lines_of(code: str) -> list[str]:
    """The lines of `code` with their ends, split where the tree counts a new line."""
    return re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+", code)

def _local_module(name: str) -> bool:
    return any(name == m or name.startswith(f"{m}.") for m in LOCAL_MODULES)
