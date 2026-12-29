"""The commands that code handed to an interpreter runs, each as a command line and the folder it runs in, read for
area-guard.py (code_sends): where hand writes are told, a commit or a push written in code is judged as one written on
the command line. Pure: it reads no file and runs nothing.

Python is read as a syntax tree: the calls that run a command, the folder each runs in (`cwd=`, an `os.chdir` before
it) and what the words are made of, through assignments, loops, the arguments of the code's own functions and the path
calls. What cannot be told stays as UNTOLD, which the send reading takes as it takes a `$X` of a command line. Another
language's code is read for a list of literal words that starts with `git`; the whole strings it hands a shell are
read by area-guard.py (code_command_lines).
"""

from __future__ import annotations

import ast
import itertools
import os
import posixpath
import re
import shlex
import tempfile
from typing import NamedTuple

from code_writes.python import RUNS_COMMAND, RUNS_COMMAND_TOO
from syntax_trees import parsed, walked

#: A part of a command or a folder the code does not hold.
UNTOLD = "${UNTOLD_IN_CODE}"
#: How many values one expression is read as, and how many names and calls are followed to reach one.
MAX_VALUES = 24
MAX_DEPTH = 12
#: How many expressions one code is evaluated for before what is left counts as untold.
MAX_STEPS = 20000

#: Calls that give back the path or the string they are handed.
_SAME_VALUE = frozenset({"str", "os.fspath", "pathlib.Path", "pathlib.PurePath", "os.path.expanduser",
                         "os.path.expandvars", "os.path.abspath", "os.path.realpath", "os.path.normpath",
                         "os.path.join", "posixpath.join"})
_SAME_METHOD = frozenset({"expanduser", "resolve", "absolute", "as_posix", "strip", "rstrip", "decode", "copy"})
_FRESH_FOLDER = frozenset({"tempfile.mkdtemp", "tempfile.TemporaryDirectory"})
_FOLDER_MOVES = frozenset({"os.chdir", "contextlib.chdir"})
#: The calls that take away the path they are handed first, and the methods of a path that take the path itself away
#: (`rename` and `replace` handed one word, which a string's `replace` is not).
_TAKES_FIRST = frozenset({"os.remove", "os.rename", "os.renames", "os.replace", "os.removedirs", "os.rmdir",
                          "os.unlink", "shutil.move", "shutil.rmtree"})
_TAKES_ITSELF = {"rename": 1, "replace": 1, "rmdir": 0, "unlink": 0}
#: Code that makes another path of a path (its folder, a sibling, a cut of its text): what it takes away there is
#: named by no literal of the code.
_MAKES_A_PATH = re.compile(r"\b(?:parents?|dirname|pardir|normpath|with_name|removesuffix|replace|rsplit)\b|\[\s*-?\d*\s*:")
#: The methods that make another path of a path or a string, with how many words each is handed.
_EDITS = {"removesuffix": 1, "replace": 2, "with_name": 1}
#: Names that stand for a word: this Python, the way up.
_NAMED_WORDS = {"os.pardir": "..", "sys.executable": "python3"}

#: `'git', ['push', …]` or `'git', 'push'` in the code of another interpreter.
_LISTED_GIT = re.compile(r"""(['"])git\1\s*,\s*\[?((?:\s*(['"])(?:(?!\3).)*\3\s*,?)+)""")
_LITERAL = re.compile(r"""(['"])((?:(?!\1).)*)\1""")
_OTHER_FOLDER = re.compile(r"""\bcwd\s*:\s*(?:(['"])(.*?)\1)?|\bchdir\s*\(?\s*(?:(['"])(.*?)\3)?""")


class Run(NamedTuple):
    """One command the code runs. `folder` is None for the folder the code itself runs in; it may be relative to that
    one, and holds UNTOLD where the code does not say it."""

    line: str
    folder: str | None


def python_runs(code: str, file: str | None) -> list[Run]:
    """The commands Python `code` runs. `file` is the file it was read from (`__file__`), None for code written into
    a command. Code that does not parse runs nothing."""
    try:
        reading = _Python(parsed(code), file)
        return list(dict.fromkeys(reading.runs()))
    except (SyntaxError, ValueError, RecursionError):
        return []


def python_taken(code: str) -> list[str]:
    """The paths Python `code` moves away or removes, each as the code makes it, for code that makes a path of a path
    (`.parent`, `os.path.dirname`, `with_name`, a cut or a replacement of its text); none for other code, whose
    literals name what it takes."""
    if not _MAKES_A_PATH.search(code):
        return []
    try:
        return list(dict.fromkeys(posixpath.normpath(path) for path in _Python(parsed(code), None).taken()))
    except (SyntaxError, ValueError, RecursionError):
        return []


def listed_runs(code: str) -> list[Run]:
    """The lists of literal words that start with `git` in the code of another interpreter, each as a command, run in
    the folder the code names (`cwd:`, `chdir`) where it names one."""
    folders = [UNTOLD if (named := found[2] or found[4]) is None else named for found in _OTHER_FOLDER.finditer(code)]
    runs = []
    for found in _LISTED_GIT.finditer(code):
        words = ["git", *(literal[2] for literal in _LITERAL.finditer(found[2]))]
        runs += [Run(shlex.join(words), folder) for folder in dict.fromkeys(folders or [None])]
    return runs


def _some(values) -> list:
    """The first MAX_VALUES different values; UNTOLD among them when there were more."""
    found = list(dict.fromkeys(itertools.islice(values, MAX_VALUES + 1)))
    return found if len(found) <= MAX_VALUES else [*found[:MAX_VALUES], UNTOLD]


def _joined(parts: list) -> str:
    texts = [part for part in parts if isinstance(part, str)]
    return posixpath.join(*texts) if texts and len(texts) == len(parts) else UNTOLD


def _added(left, right):
    """`left + right`; a list added to what is not told keeps its words, with one untold in that place."""
    if isinstance(left, tuple) or isinstance(right, tuple):
        words = [value if isinstance(value, tuple) else (UNTOLD,) for value in (left, right)]
        return words[0] + words[1]
    return left + right


def _parent(path, times: int = 1):
    if not isinstance(path, str) or path == UNTOLD:
        return UNTOLD
    for _ in range(times):
        path = posixpath.dirname(path.rstrip("/")) or "."
    return path


class _Python:
    """One reading of a tree. A value is a string or, for a list of words, a tuple of strings."""

    def __init__(self, tree: ast.Module, file: str | None) -> None:
        self._file = file
        self._nodes = walked(tree)
        self._modules: dict[str, str] = {}
        self._given: dict[str, list[tuple[str, ast.AST, int | None]]] = {}    # name -> (how, node, place in a tuple)
        self._functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        self._inside: dict[int, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        self._sites: dict[str, list[ast.Call]] = {}
        self._named_elsewhere: set[str] = set()     # names the code reads, as a name or as an attribute
        self._resolving: dict[str, list] = {}       # a name being followed -> its values so far (`x = x + more`)
        self._bound_to: dict[str, list] = {}        # _environments, by function
        self._steps = 0
        self._bind()

    def _bind(self) -> None:
        for node in self._nodes:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self._modules[alias.asname or alias.name.split(".")[0]] = \
                        alias.name if alias.asname else alias.name.split(".")[0]
            elif isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    self._modules[alias.asname or alias.name] = f"{node.module}.{alias.name}"
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._functions[node.name] = node
                for inner in ast.walk(node):        # an inner function comes later in the walk and wins
                    if inner is not node:
                        self._inside[id(inner)] = node
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    self._give(target, "is", node.value)
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                self._give(node.target, "is", node.value)
            elif isinstance(node, ast.AugAssign):
                self._give(node.target, "more", node.value)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                self._give(node.target, "each", node.iter)
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                self._give(node.optional_vars, "is", node.context_expr)
        for node in self._nodes:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                self._named_elsewhere.add(node.id)
            elif isinstance(node, ast.Attribute):
                self._named_elsewhere.add(node.attr)
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name) and node.func.id in self._functions:
                self._sites.setdefault(node.func.id, []).append(node)
            elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                    and node.func.attr in ("append", "extend", "insert") and node.args:
                how = "extend" if node.func.attr == "extend" else "append"
                self._give(node.func.value, how, node.args[-1])

    def _give(self, target: ast.AST, how: str, value: ast.AST, place: int | None = None) -> None:
        if isinstance(target, ast.Name):
            self._given.setdefault(target.id, []).append((how, value, place))
        elif isinstance(target, (ast.Tuple, ast.List)):
            for at, each in enumerate(target.elts):
                self._give(each, how, value, at)

    def _dotted(self, node: ast.AST, followed: frozenset[str] = frozenset()) -> str | None:
        parts: list[str] = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return None
        root = self._modules.get(node.id)
        if root is None:
            given = self._given.get(node.id, [])
            if node.id not in followed and len(given) == 1 and given[0][0] == "is" \
                    and isinstance(given[0][1], ast.Attribute):
                root = self._dotted(given[0][1], followed | {node.id})
        return ".".join([root or node.id, *reversed(parts)])

    # --- values ---

    def _values(self, node: ast.AST | None, env: dict[str, list], depth: int = 0) -> list:
        """What `node` may be, as the code says it."""
        self._steps += 1
        if node is None or depth > MAX_DEPTH or self._steps > MAX_STEPS:
            return [UNTOLD]
        deeper = depth + 1
        if isinstance(node, ast.Constant):
            return [node.value if isinstance(node.value, str) else str(node.value)]
        if isinstance(node, ast.Name):
            return self._named(node.id, env, deeper)
        if isinstance(node, (ast.List, ast.Tuple)):
            return self._words(node.elts, env, deeper)
        if isinstance(node, ast.Starred):
            return self._values(node.value, env, deeper)
        if isinstance(node, ast.JoinedStr):
            return _some("".join(parts) for parts in self._product(
                [self._texts(part, env, deeper) for part in node.values]))
        if isinstance(node, ast.FormattedValue):
            return self._texts(node.value, env, deeper)
        if isinstance(node, ast.IfExp):
            return _some([*self._values(node.body, env, deeper), *self._values(node.orelse, env, deeper)])
        if isinstance(node, ast.BoolOp):
            return _some(value for part in node.values for value in self._values(part, env, deeper))
        if isinstance(node, ast.BinOp):
            return self._operation(node, env, deeper)
        if isinstance(node, ast.Attribute) and (word := _NAMED_WORDS.get(self._dotted(node) or "")):
            return [word]
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            return _some(_parent(value) for value in self._values(node.value, env, deeper))
        if isinstance(node, ast.Subscript):
            return self._subscript(node, env, deeper)
        if isinstance(node, ast.Call):
            return self._call(node, env, deeper)
        return [UNTOLD]

    def _texts(self, node: ast.AST, env: dict[str, list], depth: int) -> list[str]:
        return [value if isinstance(value, str) else UNTOLD for value in self._values(node, env, depth)]

    def _product(self, choices: list[list]) -> list[tuple]:
        return list(itertools.islice(itertools.product(*choices), MAX_VALUES))

    def _words(self, elements: list[ast.expr], env: dict[str, list], depth: int) -> list:
        """The values of a list of words, a `*list` put in its place."""
        choices = []
        for element in elements:
            values = self._values(element, env, depth)
            if isinstance(element, ast.Starred):
                choices.append([value if isinstance(value, tuple) else (value,) for value in values])
            else:
                choices.append([(value if isinstance(value, str) else UNTOLD,) for value in values])
        return _some(tuple(itertools.chain.from_iterable(chosen)) for chosen in self._product(choices))

    def _named(self, name: str, env: dict[str, list], depth: int) -> list:
        if name in env:
            found = env[name]
        elif name == "__file__":
            return [self._file or UNTOLD]
        elif name in self._resolving:
            return list(self._resolving[name]) or [UNTOLD]
        else:
            found = self._resolving[name] = []
            for how, node, place in self._given.get(name, []):
                if how == "is":
                    values = self._values(node, env, depth)
                    if place is not None:
                        values = [value[place] if isinstance(value, tuple) and place < len(value) else UNTOLD
                                  for value in values]
                    found += values
                elif how == "each":
                    found += self._each(node, place, env, depth)
            del self._resolving[name]
        for how, node, _ in self._given.get(name, []):
            if how not in ("append", "extend", "more"):
                continue
            more = self._values(node, env, depth)[0]
            if how != "append" and isinstance(more, tuple):
                found = [value + more if isinstance(value, tuple) else value for value in found]
            elif how == "append":
                word = more if isinstance(more, str) else UNTOLD
                found = [(*value, word) if isinstance(value, tuple) else value for value in found]
        return _some(found) or [UNTOLD]

    def _each(self, iterable: ast.AST, place: int | None, env: dict[str, list], depth: int) -> list:
        """What a loop's name takes from a list the code writes out."""
        while isinstance(iterable, ast.Name) and depth <= MAX_DEPTH:
            given = [node for how, node, _ in self._given.get(iterable.id, []) if how == "is"]
            if iterable.id in env or len(given) != 1:
                return [UNTOLD]
            iterable, depth = given[0], depth + 1
        if not isinstance(iterable, (ast.List, ast.Tuple, ast.Set)):
            return [UNTOLD]
        found = []
        for element in iterable.elts:
            if place is not None:
                element = element.elts[place] if isinstance(element, (ast.List, ast.Tuple)) \
                    and place < len(element.elts) else None
            found += self._values(element, env, depth)
        return _some(found)

    def _operation(self, node: ast.BinOp, env: dict[str, list], depth: int) -> list:
        left, right = self._values(node.left, env, depth), self._values(node.right, env, depth)
        if isinstance(node.op, ast.Add):
            return _some(_added(a, b) for a, b in self._product([left, right]))
        if isinstance(node.op, ast.Div):
            return _some(_joined([a, b]) for a, b in self._product([left, right]))
        if isinstance(node.op, ast.Mod):
            return _some(_filled(a, b, r"%[sdr]") for a, b in self._product([left, right]))
        return [UNTOLD]

    def _subscript(self, node: ast.Subscript, env: dict[str, list], depth: int) -> list:
        key = node.slice.value if isinstance(node.slice, ast.Constant) else None
        if self._dotted(node.value) == "os.environ" and isinstance(key, str):
            return [f"${{{key}}}"]
        if isinstance(node.value, ast.Attribute) and node.value.attr == "parents" and isinstance(key, int):
            return _some(_parent(value, key + 1) for value in self._values(node.value.value, env, depth))
        if isinstance(node.slice, ast.Slice):
            return _some(_cut(value, node.slice) for value in self._values(node.value, env, depth))
        if key == 0 and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute) \
                and node.value.func.attr == "rsplit" and [getattr(arg, "value", None) for arg in node.value.args] == ["/", 1]:
            return _some(_parent(value) for value in self._values(node.value.func.value, env, depth))
        return [UNTOLD]

    def _call(self, node: ast.Call, env: dict[str, list], depth: int) -> list:
        name = self._dotted(node.func)
        if name in _SAME_VALUE and node.args:
            return _some(_joined(list(parts)) for parts in self._product(
                [self._values(argument, env, depth) for argument in node.args]))
        if name == "shutil.which" and node.args:
            return self._values(node.args[0], env, depth)
        if name == "os.path.dirname" and node.args:
            return _some(_parent(value) for value in self._values(node.args[0], env, depth))
        if name == "pathlib.Path.home":
            return ["~"]
        if name in ("pathlib.Path.cwd", "os.getcwd"):
            return ["."]
        if name in ("os.environ.get", "os.getenv") and node.args and isinstance(node.args[0], ast.Constant):
            return [f"${{{node.args[0].value}}}"]
        if name in _FRESH_FOLDER:
            return [posixpath.join(tempfile.gettempdir(), "made-by-the-code")]
        if name == "shlex.split" and node.args:
            return _some(_split(value) for value in self._values(node.args[0], env, depth))
        if name == "shlex.join" and node.args:
            return _some(shlex.join(value) if isinstance(value, tuple) else UNTOLD
                         for value in self._values(node.args[0], env, depth))
        if not isinstance(node.func, ast.Attribute):
            return [UNTOLD]
        method, receiver = node.func.attr, self._values(node.func.value, env, depth)
        if method in _SAME_METHOD:
            return receiver
        if _EDITS.get(method) == len(node.args):
            words = [self._texts(argument, env, depth)[0] for argument in node.args]
            return _some(_edited(value, method, words) for value in receiver)
        if method == "joinpath":
            choices = [receiver, *(self._values(argument, env, depth) for argument in node.args)]
            return _some(_joined(list(parts)) for parts in self._product(choices))
        if method == "split" and not node.args:
            return _some(_split(value) for value in receiver)
        if method == "join" and len(node.args) == 1:
            listed = self._values(node.args[0], env, depth)
            return _some(sep.join(words) if isinstance(sep, str) and isinstance(words, tuple) else UNTOLD
                         for sep, words in self._product([receiver, listed]))
        if method == "format" and not node.keywords:
            choices = [self._texts(argument, env, depth) for argument in node.args]
            return _some(_filled(template, values, r"\{\d*\}") for template in receiver
                         for values in self._product(choices))
        return [UNTOLD]

    def taken(self):
        for call in self._nodes:
            if not isinstance(call, ast.Call):
                continue
            method = call.func.attr if isinstance(call.func, ast.Attribute) else None
            if self._dotted(call.func) in _TAKES_FIRST and call.args:
                target = call.args[0]
            elif _TAKES_ITSELF.get(method or "") == len(call.args):
                target = call.func.value
            else:
                continue
            for env, _ in self._environments(self._inside.get(id(call)), 0):
                yield from (value for value in self._values(target, env)
                            if isinstance(value, str) and UNTOLD not in value and not value.startswith("$"))

    # --- the commands ---

    def runs(self):
        moves = sorted(((node.lineno, node.col_offset), node) for node in self._nodes
                       if isinstance(node, ast.Call) and node.args and self._dotted(node.func) in _FOLDER_MOVES)
        for call in self._nodes:
            if not isinstance(call, ast.Call) or not (name := self._dotted(call.func)):
                continue
            if not (RUNS_COMMAND.fullmatch(name) or RUNS_COMMAND_TOO.fullmatch(name)):
                continue
            function = self._inside.get(id(call))
            before = [move for at, move in moves if at < (call.lineno, call.col_offset)]
            cwd = next((keyword.value for keyword in call.keywords if keyword.arg == "cwd"), None)
            for env, called in self._environments(function, 0):
                folders = self._folders(before[-1] if before else None, cwd, env)
                for line in self._lines(name, call, env):
                    for folder in folders:
                        # A function the code never names may never run: what only its caller would say is not judged.
                        if called or UNTOLD not in f"{line} {folder}":
                            yield Run(line, folder)

    def _environments(self, function, depth: int) -> list[tuple[dict[str, list], bool]]:
        """(what the parameters of `function` are, whether the code may run it) for each of its calls; where no call
        of it is read (a method, a callback), once with every parameter untold."""
        if function is None:
            return [({}, True)]
        if (known := self._bound_to.get(function.name)) is None:
            self._bound_to[function.name] = []      # a function that calls itself binds nothing more
            known = self._bound_to[function.name] = self._bind_calls(function, depth)[:MAX_VALUES]
        return known

    def _bind_calls(self, function, depth: int) -> list[tuple[dict[str, list], bool]]:
        arguments = function.args
        positional = [argument.arg for argument in (*arguments.posonlyargs, *arguments.args)]
        unbound = [*positional, *(argument.arg for argument in arguments.kwonlyargs),
                   *(argument.arg for argument in (arguments.vararg, arguments.kwarg) if argument)]
        defaults = dict(zip(reversed(positional), reversed(arguments.defaults)))
        defaults.update({argument.arg: value for argument, value in
                         zip(arguments.kwonlyargs, arguments.kw_defaults) if value is not None})
        sites = self._sites.get(function.name, []) if depth < 3 else []
        found = []
        for site in sites[:MAX_VALUES]:
            outer = self._inside.get(id(site))
            for around, runs in self._environments(outer, depth + 1)[:MAX_VALUES]:
                env = {name: [UNTOLD] for name in unbound}
                env.update({name: self._values(value, around) for name, value in defaults.items()})
                for name, value in zip(positional, site.args):
                    env[name] = self._values(value, around)
                if arguments.vararg:
                    env[arguments.vararg.arg] = self._words(site.args[len(positional):], around, 0)
                env.update({keyword.arg: self._values(keyword.value, around)
                            for keyword in site.keywords if keyword.arg in unbound})
                found.append((env, runs))    # a call inside a function nothing names runs no more than it
        if found:
            return found
        env = {name: [UNTOLD] for name in unbound}
        env.update({name: self._values(value, {}) for name, value in defaults.items()})
        return [(env, function.name in self._named_elsewhere)]

    def _folders(self, move: ast.Call | None, cwd: ast.expr | None, env: dict[str, list]) -> list[str | None]:
        moved = [None] if move is None else self._texts(move.args[0], env, 0)
        if cwd is None or (isinstance(cwd, ast.Constant) and cwd.value is None):
            return moved
        return _some(value if folder is None or value.startswith(("/", "~", "$")) else posixpath.join(folder, value)
                     for folder in moved for value in self._texts(cwd, env, 0))

    def _lines(self, name: str, call: ast.Call, env: dict[str, list]) -> list[str]:
        method = name.rsplit(".", 1)[-1]
        if name.startswith("os.") and method.startswith(("exec", "spawn", "posix_spawn")):
            skip = 2 if method.startswith("spawn") else 1
            if method.endswith(("v", "vp", "ve", "vpe")) or method.startswith("posix_spawn"):
                values = self._values(call.args[skip], env) if len(call.args) > skip else []
            else:
                values = self._words(call.args[skip:], env, 0)
        elif name == "asyncio.create_subprocess_exec":
            values = self._words(call.args, env, 0)
        else:
            node = call.args[0] if call.args else next(
                (keyword.value for keyword in call.keywords if keyword.arg in ("args", "cmd")), None)
            values = [] if node is None else self._values(node, env)
        return [shlex.join(value) if isinstance(value, tuple) else value for value in values]


def _split(value) -> tuple | str:
    if not isinstance(value, str):
        return UNTOLD
    try:
        return tuple(shlex.split(value))
    except ValueError:
        return tuple(value.split())


def _cut(value, part: ast.Slice):
    """`value[lower:upper]` where both ends are numbers the code writes."""
    try:
        ends = [None if end is None else int(ast.literal_eval(end)) for end in (part.lower, part.upper)]
    except (TypeError, ValueError):
        return UNTOLD
    return UNTOLD if part.step is not None or value == UNTOLD else value[slice(*ends)]


def _edited(value, method: str, words: list[str]):
    """`value` after `with_name`, `removesuffix` or `replace`."""
    if not isinstance(value, str) or UNTOLD in value or any(UNTOLD in word for word in words):
        return UNTOLD
    if method == "with_name":
        return posixpath.join(_parent(value), words[0])
    return value.removesuffix(words[0]) if method == "removesuffix" else value.replace(*words)


def _filled(template, values, placeholder: str) -> str:
    """`template` with each placeholder taking the next of `values`."""
    if not isinstance(template, str):
        return UNTOLD
    given = iter(values if isinstance(values, tuple) else (values,))
    return re.sub(placeholder, lambda _: os.fspath(next(given, UNTOLD)), template)
