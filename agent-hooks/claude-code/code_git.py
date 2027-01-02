"""The commands that code handed to an interpreter runs, each as a command line and the folder it runs in, read for
area-guard.py (code_lines): in a session that read inside an area, a commit, a push or another send written in code is
judged as one written on the command line. It runs nothing, and reads no file but what was kept of the same code
(text_reads).

Python is read as a syntax tree: the calls that run a command, the folder each runs in (`cwd=`, an `os.chdir` before
it) and what the words are made of, through assignments, loops, the arguments of the code's own functions and the path
calls. What cannot be told stays as UNTOLD, which a line spells as a `"$X"`, so the send readings take it as they take
that on a command line. Code that
is not read as a tree (another language's, Python that does not parse here) is read for the strings area-guard.py takes
from it, for a list of literal words that starts with `git`, and for a list of words or a command quoted by marks of the
language's own (`qw(…)`, `%w[…]`, `qx{…}`, `%x(…)`).
"""

from __future__ import annotations

import ast
import contextlib
import functools
import itertools
import json
import os
import posixpath
import re
import shlex
from collections.abc import Callable, Iterator
from typing import NamedTuple

import code_writes
import text_reads
from calls import run_values
from code_writes.python import RUNS_COMMAND, RUNS_COMMAND_TOO
from syntax_trees import parsed, walked

#: A variable inside a value, apart from a `$` the code writes out: a NUL on each side of its name.
_VARIABLE = re.compile("\x00(\\w+)\x00")
#: A part of a command or a folder the code does not hold.
_UNTOLD_NAME = "UNTOLD_IN_CODE"
UNTOLD = f"\x00{_UNTOLD_NAME}\x00"
#: How a line starts whose program is not told (_word).
_UNTOLD_PROGRAM = f'"${{{_UNTOLD_NAME}}}"'
#: How many values one expression is read as, and how many names and calls are followed to reach one.
MAX_VALUES = 24
MAX_DEPTH = 12
#: How many expressions one code is evaluated for before what is left counts as untold.
MAX_STEPS = 20000
#: What each command is still read with once those are spent, so that a short one is read as written.
STEPS_EACH = 200

#: The classes of a path as code names them; one made of nothing is the current folder.
_PATH_CLASSES = frozenset({"pathlib.Path", "pathlib.PurePath", "pathlib.PosixPath", "pathlib.PurePosixPath"})
#: Calls that give back the path or the string they are handed.
_SAME_VALUE = _PATH_CLASSES | {"str", "os.fspath", "os.path.expanduser", "os.path.expandvars", "os.path.abspath",
                               "os.path.realpath", "os.path.normpath", "os.path.join", "posixpath.join"}
#: Those of them that name the current folder when they are handed an empty string.
_EMPTY_IS_HERE = _PATH_CLASSES | {"os.path.abspath", "os.path.realpath", "os.path.normpath"}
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
#: Code that may take a path away: it names a function or a method that does (`replace` is among _MAKES_A_PATH). Such a
#: call may take the folder the code stands in, which no literal names (`"."`, `os.getcwd()`, `Path("")`).
_TAKES_A_PATH = re.compile(r"\b(?:remove|unlink|rmdir|removedirs|rmtree|rename|renames|move)\b")
#: The methods that make another path of a path or a string, with how many words each is handed.
_EDITS = {"removesuffix": 1, "replace": 2, "with_name": 1}
#: Values that name no file: nothing, a folder itself or its parent, a number, a constant's name, bytes as written,
#: and what lies under a temporary folder the code makes, whose name only the run tells.
_NO_PATH = re.compile(r"\.{0,2}|-?\d+(?:\.\d+)?|None|True|False|b['\"].*|.*/made-by-the-code(?:/.*)?", re.DOTALL)
#: Names that stand for a word: this Python, the folder it stands in, the way up.
_NAMED_WORDS = {"os.curdir": ".", "os.pardir": "..", "sys.executable": "python3"}

#: `'git', ['push', …]` or `'git', 'push'` in the code of another interpreter.
_LISTED_GIT = re.compile(r"""(['"])git\1\s*,\s*\[?((?:\s*(['"])(?:(?!\3).)*\3\s*,?)+)""")
_LITERAL = re.compile(r"""(['"])((?:(?!\1).)*)\1""")
_OTHER_FOLDER = re.compile(r"""\bcwd\s*[:=](?!=)\s*(?:(['"])(.*?)\1)?|\bchdir\s*\(?\s*(?:(['"])(.*?)\3)?""")
#: What stands between a pair of marks, one group for each pair.
_BETWEEN = r"\s*(?:\(([^)]*)\)|\[([^\]]*)\]|\{([^}]*)\}|<([^>]*)>|/([^/\n]*)/)"
#: `qw(git push)`, `%w[git push]`: a list of words.
_WORD_LIST = re.compile(r"(?:\bqw|%[wW])" + _BETWEEN)
#: `qx{git push}`, `%x(git push)`: a command line the shell is handed.
_COMMAND_QUOTE = re.compile(r"(?:\bqx|%x)" + _BETWEEN)
#: A commit or a push as code that cannot be parsed spells it, its words apart or together.
_SPELLED_SEND = re.compile(r"(?<![\w./-])git\b[^\n]{0,60}?\b(commit|push)\b")
#: A string that is that command already.
_SEND_LINE = re.compile(r"\s*git\b.*\b(?:commit|push)\b")


class Run(NamedTuple):
    """One command the code runs, its line spelled as typed. `folder` is None for the folder the code itself runs in;
    it may be relative to that one, and holds UNTOLD where the code does not say it."""

    line: str
    folder: str | None


def command_line(run: Run, here: str) -> str:
    """`run.line` as one typed in `here`: with a `cd` first where the code runs it from another folder."""
    if run.folder is None:
        return run.line
    folder = os.path.expanduser(run.folder)
    if not folder.startswith(("/", "\x00")):
        folder = os.path.join(here, folder)
    return f"cd {quoted(folder)} && {run.line}"


#: A module that runs a command: code naming none of them runs none.
_RUNNERS = re.compile(r"\b(?:subprocess|os|asyncio|pty)\b")


@functools.lru_cache(maxsize=None)
@text_reads.kept("is_parsed")
def is_parsed(code: str) -> bool:
    """Whether `code` is Python this interpreter reads."""
    try:
        parsed(code)
    except (SyntaxError, ValueError, RecursionError):
        return False
    return True


def words_tell(words: tuple[str, ...]) -> bool:
    """Whether the words code is handed can tell something of what it runs: not where they are flags alone, nor where
    one is a value the calling code does not hold."""
    return not all(word.startswith("-") for word in words) and not any(_UNTOLD_NAME in word for word in words)


def python_runs(code: str, file: str | None, words: tuple[str, ...] = ()) -> tuple[Run, ...]:
    """The commands Python `code` runs. `file` is the file it was read from (`__file__`), None for code written into
    a command, and `words` what it is handed (`sys.argv`). Code that does not parse runs nothing.

    The words are put into the code only where they can tell something (words_tell). What is left unfilled is untold,
    so it passes nothing that filling would stop by its folder or address, and a script started with many sets of such
    words is read once."""
    told = words if words_tell(words) else ()
    return _runs_alone(code) if file is None and not told else _runs(code, file, told)


@functools.lru_cache(maxsize=None)
@text_reads.kept("python_runs", encode=lambda runs: [list(run) for run in runs],
                 decode=lambda kept: tuple(Run(line, folder) for line, folder in kept))
def _runs_alone(code: str) -> tuple[Run, ...]:
    """What `code` runs as its text alone says it, with no file it was read from and no words handed to it."""
    return _runs(code, None, ())


@functools.lru_cache(maxsize=None)
def _runs(code: str, file: str | None, words: tuple[str, ...]) -> tuple[Run, ...]:
    if not _RUNNERS.search(code):
        return ()
    # as its writer wrote it: written out anew, the lines of a text stand on one and words far apart read as a send
    spelled = "\n".join((code, " ".join(words)))
    if words:
        code = code_writes.python.with_arguments(code, list(words))
    try:
        tree = parsed(code)
        readings = [_Python(tree, file)]
        runs = list(readings[0].runs())
        if readings[0].more_to_read:    # read again with every value, behind the first, which loses none of its lines
            readings.append(_Python(tree, file, every=True))
            more = list(readings[1].runs())
            if readings[1].spent and not readings[0].spent:
                # a program left untold by the steps alone is one the first reading told
                more = [run for run in more if not run.line.startswith(_UNTOLD_PROGRAM)]
            runs += more
        if any(reading.spent for reading in readings):
            # what was left untold may be a send: each the code spells also counts as run in a folder not told
            runs += [Run(f"git {found[1]}", UNTOLD) for found in _SPELLED_SEND.finditer(spelled)]
        return tuple(dict.fromkeys(runs))
    except (SyntaxError, ValueError, RecursionError):
        return ()


#: A word after which Python is handed no file to run: `-c CODE`, `-m MODULE`, also bundled behind its flags.
_RUNS_NO_FILE = re.compile(r"-[bBdEiIOPqRsSuvx]*[cm]")


def python_starts(code: str, file: str | None) -> list[tuple[str, str, str]]:
    """(command line, folder, "" for the code's own, the file) for each file Python `code` starts with a Python, its
    path as python_runs reads it (`[sys.executable, str(P / "x.py")]`, `cwd=`). Left out where the code does not say
    the file or the folder; an argument it does not say is written `_`."""
    found = []
    for line, folder in python_runs(code, file):
        try:
            words = shlex.split(line)
        except ValueError:
            continue
        if not words or not os.path.basename(words[0]).startswith("python") or "\x00" in (folder or ""):
            continue
        rest = iter(words[1:])
        for word in rest:
            if word in ("-W", "-X"):
                next(rest, None)
            elif _RUNS_NO_FILE.match(word):
                break
            elif not word.startswith("-"):
                if "$" not in word:
                    told = line if "$" not in line else shlex.join("_" if "$" in w else w for w in words)
                    found.append((told, os.path.expanduser(folder or ""), os.path.expanduser(word)))
                break
    return found


#: The files whose starts are being read, one inside the other.
_STARTING: list[str] = []


@contextlib.contextmanager
def starts_read(code: str, file: str | None, base: str) -> Iterator[list[tuple[str, str]]]:
    """(command line, folder) for each file `code`, read from `file` and running in `base`, starts with a Python
    (python_starts), to be read while this holds. Not a file already being read here, which would be read again at
    every level."""
    if file:
        _STARTING.append(os.path.realpath(file))
    try:
        starts = []
        for line, folder, script in python_starts(code, file):
            folder = os.path.join(base, folder) if folder else base     # as the lines read beside it
            path = os.path.realpath(os.path.join(folder, script))
            if path not in _STARTING:
                starts.append((line, folder))
        yield starts
    finally:
        if file:
            _STARTING.pop()


@functools.lru_cache(maxsize=None)
@text_reads.kept("python_taken", encode=list, decode=tuple)
def python_taken(code: str) -> tuple[str, ...]:
    """The paths Python `code` moves away or removes, each as the code makes it, for code that names what takes a path
    away or makes a path of a path (`.parent`, `os.path.dirname`, `with_name`, a cut or a replacement of its text); none
    for other code, whose literals name what it takes."""
    if not (_TAKES_A_PATH.search(code) or _MAKES_A_PATH.search(code)):
        return ()
    try:
        return tuple(dict.fromkeys(posixpath.normpath(path) for path in _Python(parsed(code), None).taken()))
    except (SyntaxError, ValueError, RecursionError):
        return ()


def python_paths(code: str, file: str | None, picked: list[tuple[ast.Call, ast.expr]]) -> list[tuple[str, bool]]:
    """(path, whether it is the one value the code gives its expression) for the paths the expressions of `picked` (a
    call of `code`, and what it is handed) stand for, as the code composes them from what it holds (`..` between parts,
    an f-string, `__file__`), `~` written out. One only the run tells is left out. `file` is the file the code was read
    from (`__file__`), None for code written into a command."""
    if not picked:
        return []
    found: list[tuple[str, bool]] = []
    try:
        reading = _Python(parsed(code), file)
        for call, node in picked:
            values = list(dict.fromkeys(reading.values_at(call, node)))
            found += [(os.path.expanduser(value), len(values) == 1) for value in values
                      if isinstance(value, str) and not _NO_PATH.fullmatch(value) and not _VARIABLE.search(value)]
    except (SyntaxError, ValueError, RecursionError):
        return []
    return list(dict.fromkeys(found))


def unparsed_runs(code: str, strings: list[str], *, python: bool = False) -> list[Run]:
    """The commands in code that is not read as a tree, each run in the folder the code names (`cwd`, `chdir`) where it
    names one. `strings` are those of its strings a shell may be handed. With `python`, the code is Python that does not
    parse here: what it runs cannot be told apart, so a commit or a push it spells in pieces counts as one."""
    lines = list(strings)
    lines += [_spelled(("git", *(literal[2] for literal in _LITERAL.finditer(found[2]))))
              for found in _LISTED_GIT.finditer(code)]
    lines += [_spelled(tuple(_between(found).split())) for found in _WORD_LIST.finditer(code)]
    lines += [_between(found) for found in _COMMAND_QUOTE.finditer(code)]
    if python and not any(_SEND_LINE.match(line) for line in lines):
        lines += [f"git {found[1]}" for found in _SPELLED_SEND.finditer(code)]
    folders = [UNTOLD if (named := found[2] if found[2] is not None else found[4]) is None else named
               for found in _OTHER_FOLDER.finditer(code)]
    return list(dict.fromkeys(Run(line, folder) for line in lines if line for folder in folders or [None]))


def _between(found: re.Match) -> str:
    return next((group for group in found.groups() if group is not None), "")


def _variable(name: object) -> str:
    return f"\x00{name}\x00"


def quoted(word: str) -> str:
    """`word` as one word of a command line, each variable in it left in double quotes for the shell to fill."""
    parts = _VARIABLE.split(word)       # text, name, text, ..., text
    if len(parts) == 1:
        return shlex.quote(word)
    return "".join(f'"${{{part}}}"' if at % 2 else part and shlex.quote(part) for at, part in enumerate(parts))


def _spelled(value: str | tuple) -> str:
    """The command line `value` stands for: a list of words quoted, a string as the shell is handed it, a variable in
    it spelled so that the quotes around its place do not turn it into text."""
    if isinstance(value, tuple):
        return " ".join(quoted(word) for word in value)
    out, quote, at = [], "", 0
    while at < len(value):
        if found := _VARIABLE.match(value, at):
            name = f"${{{found[1]}}}"
            out.append({"": f'"{name}"', '"': name, "'": f"'\"{name}\"'"}[quote])
            at = found.end()
            continue
        taken = 2 if value[at] == "\\" and quote != "'" else 1
        if taken == 1 and value[at] in "'\"" and quote in ("", value[at]):
            quote = "" if quote else value[at]
        out.append(value[at:at + taken])
        at += taken
    return "".join(out)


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


def _summed(values: list):
    """`values` added one after the other as _added adds two: strings to a string, and from the first list on to a
    list of words, each string there (and all those ahead of it) one word not told."""
    first = next((at for at, value in enumerate(values) if isinstance(value, tuple)), None)
    if first is None:
        return "".join(values)
    words = [UNTOLD] if first else []
    for value in values[first:]:
        words += value if isinstance(value, tuple) else (UNTOLD,)
    return tuple(words)


def _grown(value, how: str, more):
    """`value` after `append`, `extend` or `+=` is handed `more`: a list takes a word or words, a text only `+=` of
    a text."""
    if how == "append":
        return (*value, more if isinstance(more, str) else UNTOLD) if isinstance(value, tuple) else value
    if isinstance(value, tuple) and isinstance(more, tuple) \
            or how == "more" and isinstance(value, str) and isinstance(more, str):
        return value + more
    return value


def _parent(path, times: int = 1):
    if not isinstance(path, str) or path == UNTOLD:
        return UNTOLD
    for _ in range(times):
        path = posixpath.dirname(path.rstrip("/")) or "."
    return path


#: The tables _Python._read_bindings fills.
_BOUND_TABLES = ("_modules", "_given", "_functions", "_inside", "_sites", "_methods", "_method_sites", "_attributes",
                 "_named_elsewhere")


class _Python:
    """One reading of a tree. A value is a string or, for a list of words, a tuple of strings. With `every`, a name
    grown by more than one value takes each of them, as an edit does with its words, and a function first met deep
    among its callers is read again from nearer; without, the first is taken and `more_to_read` says there was more."""

    def __init__(self, tree: ast.Module, file: str | None, *, every: bool = False) -> None:
        self._file = file
        self._every = every
        self.more_to_read = False
        self._tree = tree
        self._nodes = walked(tree)
        self._modules: dict[str, str] = {}
        self._given: dict[str, list[tuple[str, ast.AST, int | None]]] = {}    # name -> (how, node, place in a tuple)
        self._functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        self._inside: dict[int, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        self._sites: dict[str, list[ast.Call]] = {}
        self._methods: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        self._method_sites: dict[str, list[ast.Call]] = {}
        self._attributes: dict[str, list[ast.AST]] = {}     # what `self.<name>` is given, in a method or a class body
        self._named_elsewhere: set[str] = set()     # names the code reads, as a name or as an attribute
        self._resolving: dict[str, list] = {}       # a name being followed -> its values so far (`x = x + more`)
        self._bound_to: dict[str, tuple[int, list]] = {}    # _environments, by function, with the depth read at
        self._steps = 0
        self._left_out = False      # whether runs through a value were left out (run_values.MOST_RUNS)
        self._limit = MAX_STEPS
        self._bind()

    def _bind(self) -> None:
        """Take the tables of what the tree binds, read off it once however many readings it has: they follow from
        the tree alone, and no reading changes them."""
        tables = getattr(self._tree, "_bound", None)
        if tables is None:
            self._read_bindings()
            self._tree._bound = {name: getattr(self, name) for name in _BOUND_TABLES}  # type: ignore[attr-defined]
        else:
            self.__dict__.update(tables)

    def _read_bindings(self) -> None:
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
                for inner in walked(node):          # an inner function comes later in the walk and wins
                    if inner is not node:
                        self._inside[id(inner)] = node
            elif isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        self._methods[item.name] = item
                for name, value in run_values.class_gives(node):
                    self._attributes.setdefault(name, []).append(value)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    self._give(target, "is", node.value)
                    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) \
                            and target.value.id == "self":
                        self._attributes.setdefault(target.attr, []).append(node.value)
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
            if isinstance(node.func, ast.Attribute) and node.func.attr in self._methods \
                    and not self._of_a_module(node.func):
                self._method_sites.setdefault(node.func.attr, []).append(node)
            if isinstance(node.func, ast.Name) and node.func.id in self._functions:
                self._sites.setdefault(node.func.id, []).append(node)
            elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                    and node.func.attr in ("append", "extend", "insert") and node.args:
                how = "extend" if node.func.attr == "extend" else "append"
                self._give(node.func.value, how, node.args[-1])

    def _of_a_module(self, called: ast.Attribute) -> bool:
        """Whether `called` is read off an imported module (`subprocess.run`), so it is no method of the code."""
        node = called.value
        while isinstance(node, ast.Attribute):
            node = node.value
        return isinstance(node, ast.Name) and node.id in self._modules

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
                    and (isinstance(given[0][1], ast.Attribute)
                         or isinstance(given[0][1], ast.Name) and given[0][1].id in self._modules):
                root = self._dotted(given[0][1], followed | {node.id})
        return ".".join([root or node.id, *reversed(parts)])

    @property
    def spent(self) -> bool:
        """Whether the steps one code is read with ran out, or runs of it were left out."""
        return self._steps > MAX_STEPS or self._left_out

    # --- values ---

    def _values(self, node: ast.AST | None, env: dict[str, list], depth: int = 0) -> list:
        """What `node` may be, as the code says it."""
        self._steps += 1
        if node is None or depth > MAX_DEPTH:
            return [UNTOLD]
        if self._steps > self._limit:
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
            return self._combined("".join, [self._texts(part, env, deeper) for part in node.values])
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
        if isinstance(node, ast.Attribute) and node.attr in self._attributes and not self._of_a_module(node):
            return self._held_by_class(node.attr, env, deeper)
        if isinstance(node, ast.Subscript):
            return self._subscript(node, env, deeper)
        if isinstance(node, ast.Call):
            return self._call(node, env, deeper)
        return [UNTOLD]

    def _held_by_class(self, attribute: str, env: dict[str, list], depth: int) -> list:
        """What `<attribute>`, read off `self`, a class or one of it, may be: one value not told, since an object may
        be given more than its own class writes, and each value the code puts there. The one not told is first: a
        reader of one value takes it."""
        name = f"self.{attribute}"
        if name in self._resolving:
            return [UNTOLD]
        self._resolving[name] = []
        found = [value for node in self._attributes[attribute] for value in self._values(node, env, depth)]
        del self._resolving[name]
        return _some([UNTOLD, *found])

    def _texts(self, node: ast.AST, env: dict[str, list], depth: int) -> list[str]:
        return [value if isinstance(value, str) else UNTOLD for value in self._values(node, env, depth)]

    def _combined(self, make: Callable, choices: list[list]) -> list:
        """What `make` gives of one value from each of `choices`, for the first MAX_VALUES of the ways to take them,
        and one not told behind where there are more: a list of one word not told where the others are lists."""
        ways = list(itertools.islice(itertools.product(*choices), MAX_VALUES + 1))
        found = list(dict.fromkeys(make(way) for way in ways[:MAX_VALUES]))
        if len(ways) <= MAX_VALUES:
            return found
        left_out = (UNTOLD,) if all(isinstance(value, tuple) for value in found) else UNTOLD
        return list(dict.fromkeys([*found, left_out]))

    def _words(self, elements: list[ast.expr], env: dict[str, list], depth: int) -> list:
        """The values of a list of words, a `*list` put in its place."""
        choices = []
        for element in elements:
            values = self._values(element, env, depth)
            if isinstance(element, ast.Starred):
                choices.append([value if isinstance(value, tuple) else (value,) for value in values])
            else:
                choices.append([(value if isinstance(value, str) else UNTOLD,) for value in values])
        return self._combined(lambda way: tuple(itertools.chain.from_iterable(way)), choices)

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
        grown: list = []    # what any of the values added makes, a text added to among them
        for how, node, _ in self._given.get(name, []):
            if how not in ("append", "extend", "more"):
                continue
            added = self._values(node, env, depth)
            if len(added) > 1 or how == "more" and isinstance(added[0], str):
                self.more_to_read = True
            before = [*found, *grown]
            found = [_grown(value, how, added[0]) if isinstance(value, tuple) else value for value in found]
            if self._every and len(grown) <= MAX_VALUES:    # past that, only that there are more is kept
                grown = _some([*grown, *(_grown(value, how, more) for value in before for more in added)])
        return _some([*found, *grown]) or [UNTOLD]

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
        """What `node` makes, read a level for each operator down its left. A sum nests that way, one node a term, so
        a command put together by more terms than MAX_DEPTH has its first words left untold: such a chain is read
        once more as one level, and what that tells is added behind the first reading, which stays as it was."""
        spine = [node]
        while isinstance(spine[-1].left, ast.BinOp):
            spine.append(spine[-1].left)
        reach = MAX_DEPTH - depth + 2       # a chain this long has a term deeper than is read
        near = spine[:reach]
        found = self._chain(near, env, range(depth, depth + len(near)))
        if len(spine) < reach:
            return found
        return list(dict.fromkeys([*found, *self._chain(spine, env, [depth] * len(spine))]))

    def _chain(self, spine: list[ast.BinOp], env: dict[str, list], depths) -> list:
        """What the operators of `spine`, outermost first, make, the operands of each read at its place in
        `depths`."""
        found = self._values(spine[-1].left, env, depths[-1])
        rights = [self._values(each.right, env, at) for each, at in zip(reversed(spine), reversed(depths))]
        # a sum of one value a term is added up in one pass: two at a time builds the words anew at every term
        if all(isinstance(each.op, ast.Add) for each in spine) and all(len(term) == 1 for term in (found, *rights)):
            return [_summed([term[0] for term in (found, *rights)])]
        for each, right in zip(reversed(spine), rights):
            found = self._applied(each.op, found, right)
        return found

    def _applied(self, operator: ast.operator, left: list, right: list) -> list:
        """What `operator` makes of each choice of the values on its two sides."""
        if isinstance(operator, ast.Add):
            return self._combined(lambda way: _added(*way), [left, right])
        if isinstance(operator, ast.Div):
            return self._combined(_joined, [left, right])
        if isinstance(operator, ast.Mod):
            return self._combined(lambda way: _filled(*way, r"%[sdr]"), [left, right])
        return [UNTOLD]

    def _subscript(self, node: ast.Subscript, env: dict[str, list], depth: int) -> list:
        key = node.slice.value if isinstance(node.slice, ast.Constant) else None
        if self._dotted(node.value) == "os.environ" and isinstance(key, str) and key.isidentifier():
            return [_variable(key)]
        if isinstance(node.value, ast.Attribute) and node.value.attr == "parents" and isinstance(key, int):
            return _some(_parent(value, key + 1) for value in self._values(node.value.value, env, depth))
        if isinstance(node.slice, ast.Slice):
            return _some(_cut(value, node.slice) for value in self._values(node.value, env, depth))
        if key == 0 and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute) \
                and node.value.func.attr == "rsplit" and [getattr(arg, "value", None) for arg in node.value.args] == ["/", 1]:
            return _some(_parent(value) for value in self._values(node.value.func.value, env, depth))
        if isinstance(key, int):        # one word of a list the code holds (`argv[0]`)
            listed = self._values(node.value, env, depth)
            if all(isinstance(value, tuple) for value in listed):
                return _some(value[key] if -len(value) <= key < len(value) else UNTOLD for value in listed)
        return [UNTOLD]

    def _call(self, node: ast.Call, env: dict[str, list], depth: int) -> list:
        name = self._dotted(node.func)
        if name in _PATH_CLASSES and not node.args:
            return ["."]
        if name in _SAME_VALUE and node.args:
            found = self._combined(_joined, [self._values(argument, env, depth) for argument in node.args])
            return [value or "." for value in found] if name in _EMPTY_IS_HERE else found
        if name == "shutil.which" and node.args:
            return self._values(node.args[0], env, depth)
        if name == "os.path.dirname" and node.args:
            return _some(_parent(value) for value in self._values(node.args[0], env, depth))
        if name == "pathlib.Path.home":
            return ["~"]
        if name in ("pathlib.Path.cwd", "os.getcwd"):
            return ["."]
        if name in ("os.environ.get", "os.getenv") and node.args and isinstance(node.args[0], ast.Constant):
            return [_variable(node.args[0].value) if str(node.args[0].value).isidentifier() else UNTOLD]
        if name in _FRESH_FOLDER:
            import tempfile   # loaded where it is used: it brings shutil and the compressors with it
            return [posixpath.join(tempfile.gettempdir(), "made-by-the-code")]
        if name == "json.dumps" and node.args:
            return [self._dumped(node.args[0])]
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
            words = [self._texts(argument, env, depth) for argument in node.args]
            first = [_edited(value, method, [each[0] for each in words]) for value in receiver]
            if any(len(each) > 1 for each in words):
                self.more_to_read = True
            if not self._every:
                return _some(first)
            every = self._combined(lambda way: _edited(way[0], method, list(way[1:])), [receiver, *words])
            return _some([*first, *every])
        if name == "os.path.relpath" and node.args:      # a path made relative to itself is ".", as below
            given = next((k.value for k in node.keywords if k.arg == "start"), None)
            start = given or (node.args[1] if len(node.args) > 1 else ast.Constant(value="."))
            path, start = (self._values(each, env, depth) for each in (node.args[0], start))
            return self._combined(lambda way: "." if _same_path(*way) else UNTOLD, [path, start])
        if method == "relative_to" and len(node.args) == 1:    # only the folder itself is told, not what lies below it
            bases = self._values(node.args[0], env, depth)
            return self._combined(lambda way: "." if _same_path(*way) else UNTOLD, [receiver, bases])
        if method == "joinpath":
            choices = [receiver, *(self._values(argument, env, depth) for argument in node.args)]
            return self._combined(_joined, choices)
        if method == "split" and not node.args:
            return _some(_split(value) for value in receiver)
        if method == "join" and len(node.args) == 1:
            listed = self._values(node.args[0], env, depth)
            return self._combined(lambda way: way[0].join(way[1]) if isinstance(way[0], str)
                                  and isinstance(way[1], tuple) else UNTOLD, [receiver, listed])
        if method == "format" and not node.keywords:
            choices = [self._texts(argument, env, depth) for argument in node.args]
            return self._combined(lambda way: _filled(way[0], way[1:], r"\{\d*\}"), [receiver, *choices])
        return [UNTOLD]

    def taken(self):
        """Each path a call of the code takes away. A function handed an empty string raises and takes nothing, so that
        value is left out; a path object is never empty (`Path("")` is the current folder)."""
        for call in self._nodes:
            if not isinstance(call, ast.Call):
                continue
            method = call.func.attr if isinstance(call.func, ast.Attribute) else None
            if self._dotted(call.func) in _TAKES_FIRST and call.args:
                target, of_a_path = call.args[0], False
            elif _TAKES_ITSELF.get(method or "") == len(call.args):
                target, of_a_path = call.func.value, True
            else:
                continue
            yield from (value for value in self.values_at(call, target)
                        if isinstance(value, str) and (value or of_a_path) and not _VARIABLE.search(value))

    def values_at(self, call: ast.Call, node: ast.AST) -> Iterator:
        """What `node`, handed to `call`, may be, for each way the function around the call is called."""
        for env, _ in self._environments(self._inside.get(id(call)), 0):
            yield from self._values(node, env)

    def _dumped(self, node: ast.AST) -> str:
        """The JSON of a value the code writes out whole, directly or in a name given once."""
        if isinstance(node, ast.Name) and [how for how, _, _ in self._given.get(node.id, [])] == ["is"]:
            node = self._given[node.id][0][1]
        try:
            return json.dumps(ast.literal_eval(node))
        except (ValueError, TypeError):
            return UNTOLD

    # --- the commands ---

    def runs(self):
        moves = sorted(((node.lineno, node.col_offset), node) for node in self._nodes
                       if isinstance(node, ast.Call) and node.args and self._dotted(node.func) in _FOLDER_MOVES)
        for call in self._nodes:
            if isinstance(call, ast.Call) and self._runs_by_name(call):
                yield from self._runs_of(call, self._dotted(call.func), call, moves)
        # after the calls that name a runner, so that reading these takes none of the steps those have
        by_value, whole = run_values.runs_by_value(self._tree, self._runs_by_name)
        self._left_out = self._left_out or not whole
        for found in by_value:
            handed = ast.Call(ast.Name(found.name, ast.Load()), found.args, found.keywords)
            # a value not told is not taken for a command: only what the code writes is judged
            yield from (run for run in self._runs_of(found.call, found.name, handed, moves, found.bound)
                        if not run.line.startswith('"${' + _UNTOLD_NAME))

    def _runs_by_name(self, call: ast.Call) -> bool:
        """Whether `call` names the runner it calls."""
        name = self._dotted(call.func)
        return bool(name and (RUNS_COMMAND.fullmatch(name) or RUNS_COMMAND_TOO.fullmatch(name)))

    def _runs_of(self, at: ast.Call, name: str, call: ast.Call, moves: list, bound: tuple = ()) -> Iterator[Run]:
        """The commands `name` runs with the words of `call`, where the code stands at the call `at`. `bound` is what
        the parameters of the lambdas between hold (run_values.ValueRun)."""
        function = self._inside.get(id(at))
        before = [move for place, move in moves if place < (at.lineno, at.col_offset)]
        cwd = next((keyword.value for keyword in call.keywords if keyword.arg == "cwd"), None)
        self._limit = max(MAX_STEPS, self._steps + STEPS_EACH)
        for env, called in self._environments(function, 0):
            for group in bound:
                env = {**env, **{parameter: self._values(value, env) for parameter, value in group}}
            folders = self._folders(before[-1] if before else None, cwd, env)
            for value in self._values_run(name, call, env):
                words = " ".join(value) if isinstance(value, tuple) else value
                for folder in folders:
                    # A function the code never names may never run: what only its caller would say is not judged.
                    if called or UNTOLD not in f"{words} {folder}":
                        yield Run(_spelled(value), folder)

    def _environments(self, function, depth: int) -> list[tuple[dict[str, list], bool]]:
        """(what the parameters of `function` are, whether the code may run it) for each of its calls; where no call
        of it is read (a method, a callback), once with every parameter untold."""
        if function is None:
            return [({}, True)]
        known = self._bound_to.get(function.name)
        if known is not None and depth < known[0]:
            self.more_to_read = True
        if known is None or self._every and depth < known[0]:   # read from deeper, fewer of its callers were followed
            self._bound_to[function.name] = (depth, [])     # a function that calls itself binds nothing more
            found = self._bind_calls(function, depth)
            if known:       # what was told then stays told
                found += [each for each in known[1] if each not in found]
            known = self._bound_to[function.name] = (depth, found)
        return known[1]

    def _bind_calls(self, function, depth: int) -> list[tuple[dict[str, list], bool]]:
        arguments = function.args
        positional = [argument.arg for argument in (*arguments.posonlyargs, *arguments.args)]
        unbound = [*positional, *(argument.arg for argument in arguments.kwonlyargs),
                   *(argument.arg for argument in (arguments.vararg, arguments.kwarg) if argument)]
        defaults = dict(zip(reversed(positional), reversed(arguments.defaults)))
        defaults.update({argument.arg: value for argument, value in
                         zip(arguments.kwonlyargs, arguments.kw_defaults) if value is not None})
        sites = self._sites.get(function.name, []) if depth < 3 else []
        method = self._methods.get(function.name) is function
        if method and depth < 3:
            sites = [*sites, *self._method_sites.get(function.name, [])]
        found = []
        for site in sites[:MAX_VALUES]:
            # a call on a value (`R().go(words)`) hands the parameters behind the one the value itself takes
            given = positional[1:] if method and isinstance(site.func, ast.Attribute) and positional \
                and positional[0] in ("self", "cls") else positional
            outer = self._inside.get(id(site))
            for around, runs in self._environments(outer, depth + 1):
                env = {name: [UNTOLD] for name in unbound}
                env.update({name: self._values(value, around) for name, value in defaults.items()})
                for name, value in zip(given, site.args):
                    env[name] = self._values(value, around)
                if arguments.vararg:
                    env[arguments.vararg.arg] = self._words(site.args[len(given):], around, 0)
                env.update({keyword.arg: self._values(keyword.value, around)
                            for keyword in site.keywords if keyword.arg in unbound})
                found.append((env, runs))    # a call inside a function nothing names runs no more than it
        if method or not found:
            env = {name: [UNTOLD] for name in unbound}
            env.update({name: self._values(value, {}) for name, value in defaults.items()})
            # a method is read with nothing told too, ahead of its calls, so that no cut of the list drops that
            # reading: it may be called where no call of it is seen
            found = [(env, function.name in self._named_elsewhere), *found]
        if len(sites) > MAX_VALUES or len(found) > MAX_VALUES:
            # what the calls left out hand over is not told
            untold = {name: [UNTOLD] for name in unbound}
            found = [*found[:MAX_VALUES], (untold, any(runs for _, runs in found))]
        return found

    def _folders(self, move: ast.Call | None, cwd: ast.expr | None, env: dict[str, list]) -> list[str | None]:
        moved = [None] if move is None else self._texts(move.args[0], env, 0)
        if cwd is None or (isinstance(cwd, ast.Constant) and cwd.value is None):
            return moved
        return _some(value if folder is None or value.startswith(("/", "~", "\x00")) else posixpath.join(folder, value)
                     for folder in moved for value in self._texts(cwd, env, 0))

    def _values_run(self, name: str, call: ast.Call, env: dict[str, list]) -> list:
        """What `call` runs: a list of words as a tuple, a line for the shell as a string."""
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
        return values


def _same_path(one, other) -> bool:
    """Whether the code says both values and they name one path."""
    return all(isinstance(value, str) and not _VARIABLE.search(value) for value in (one, other)) \
        and posixpath.normpath(one) == posixpath.normpath(other)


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
