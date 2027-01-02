"""What Python code puts into the files it writes, for the reading of a file the same command line runs
(calls.texts). It reads the code alone: what a file held before is asked of the caller.

A file's text is put together to the letter where the code gives no doubt of it: statements run one after
another, strings and the names given them, `+`, `sys.argv[n]`, what `open(p).read()` and `read_text()` give,
`str.replace`, and `write` and `write_text`. Where it cannot be (a loop, a function, a slice, a value the code
takes in), the strings of the code that may go into a file are given in its place. A string that is not in the
code (put together of pieces, decoded, read from another file) is not seen.
"""

from __future__ import annotations

import ast
import posixpath
import re
import textwrap
from collections.abc import Callable, Iterable
from typing import NamedTuple

from shell_commands import _tokens
from shell_lines import HEREDOC

#: What a code that writes no file holds none of: asked before it is read as a tree.
WRITE_WORDS = ("write", "file=")
#: Calls whose first argument is what they look for, not what they put anywhere.
SEARCHING = frozenset({"replace", "index", "rindex", "find", "rfind", "split", "rsplit", "count", "startswith",
                       "endswith", "partition", "rpartition", "sub", "subn", "search", "match", "fullmatch", "compile",
                       "findall", "finditer"})
#: Calls whose arguments name a file, and put nothing into one.
NAMING = frozenset({"open", "Path", "PurePath", "expanduser", "read_text"})
PATHS = frozenset({"Path", "PurePath", "pathlib.Path", "pathlib.PurePath"})
#: What stands in a string for a value the code fills in as it runs, as a shell's variable does.
FILLED = "${_}"
#: Where a line of shell or Python code ends: not at a newline a backslash takes into the line.
LINE_END = re.compile(r"(?<!\\)\n")


class Puts(NamedTuple):
    """What a code puts into files."""

    texts: dict[str, str | None]    # the name the code writes, as it spells it -> the file's text at the end, or None
    unsettled: bool                 # it writes somewhere that cannot be told
    named: tuple[str, ...]          # the strings that may name the file written where that cannot be told
    added: tuple[str, ...]          # the strings that may go into a file


def may_write(code: str) -> bool:
    return any(word in code for word in WRITE_WORDS)


def puts(code: str, words: tuple[str, ...], read: Callable[[str], str | None]) -> Puts | None:
    """What `code`, handed `words` as `sys.argv[1:]`, puts into files; None where it writes none or is no code that
    can be read. `read` gives the text a name holds before the code runs, or None."""
    try:
        tree = ast.parse(code)
        walk = _Walk(words, read)
        walk.run(tree.body, straight=True)
        if not walk.texts and not walk.unsettled:
            return None
        added, strings = _strings(tree)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    return Puts(walk.texts, walk.unsettled, (*words, *strings), added)


def to_read(puts: Puts, names: list[str], held: str | None, as_python: bool) -> list[str]:
    """What the code puts into a file, as texts read beside what the file holds (`held`). Where its text is put
    together, for each of the `names` the code writes it by, that text is taken; else each string that may go in. Of
    either, the lines the file does not hold now are given, since a file read twice takes twice as long to judge. Each
    text reads by itself, so nothing given here stops the rest of the file from being read."""
    whole = [puts.texts[name] for name in names]
    taken = whole if whole and all(text is not None for text in whole) else puts.added
    there = set() if held is None else set(LINE_END.split(held))
    return list(dict.fromkeys(read_alone((run for text in taken for run in _runs_not_in(text, there)), as_python)))


def _runs_not_in(text: str, there: set[str]) -> Iterable[str]:
    """The lines of `text` that are not `there`, those that follow one another together. A blank line ends none."""
    run: list[str] = []
    for line in LINE_END.split(text):
        if line not in there or run and not line.strip():
            run.append(line)
        elif run:
            yield "\n".join(run)
            run = []
    if run:
        yield "\n".join(run)


def read_alone(strings: Iterable[str], as_python: bool) -> Iterable[str]:
    """Each string that reads by itself, and of one that does not, each of its lines that does."""
    for string in strings:
        if (found := _alone(string, as_python)) is not None:
            yield found
        elif "\n" in string:
            yield from filter(None, (_alone(line, as_python) for line in string.split("\n")))


def _alone(text: str, as_python: bool) -> str | None:
    """`text` as it may stand beside other text, or None where it does not read by itself."""
    if as_python:
        text = textwrap.dedent(text)
    elif (len(text) - len(text.rstrip("\\"))) % 2:
        text = text[:-1]    # a last backslash would take the text after it into its line
    return text if text.strip() and _reads(text, as_python) else None


def _reads(text: str, as_python: bool) -> bool:
    """Whether the text reads as Python code, or as shell code with its quotes and heredocs closed."""
    try:
        if as_python:
            ast.parse(text)
            return True
        _tokens(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    lines = {line.strip() for line in text.split("\n")}
    return all(match.group(3) in lines for match in HEREDOC.finditer(text))


def _called(node: ast.Call) -> str:
    return node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")


def _strings(tree: ast.Module) -> tuple[tuple[str, ...], list[str]]:
    """(the strings that may go into a file, every string of the code)."""
    left_out: set[int] = set()
    strings: list[str] = []
    added: list[str] = []
    for node in ast.walk(tree):     # a node is met before what it holds
        if isinstance(node, ast.Call):
            name = _called(node)
            if name in SEARCHING and node.args:
                left_out.update(map(id, ast.walk(node.args[0])))
            # `os.path.join` names a file where `"".join` makes a text, and a `print` with no `file=` only says
            if name in NAMING or name == "join" and ast.unparse(node.func).endswith("path.join") \
                    or name == "print" and not any(each.arg == "file" for each in node.keywords):
                left_out.update(id(inner) for each in node.args for inner in ast.walk(each))
            left_out.update(id(inner) for each in node.keywords if each.arg in ("encoding", "errors", "mode", "newline")
                            for inner in ast.walk(each.value))
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            left_out.add(id(node.value))    # a docstring: a string that stands alone is put nowhere
        elif isinstance(node, ast.Assert) and node.msg is not None:
            left_out.update(map(id, ast.walk(node.msg)))
        elif isinstance(node, ast.JoinedStr):
            text = "".join(part.value if isinstance(part, ast.Constant) else FILLED for part in node.values)
            if id(node) not in left_out:
                added.append(text)
            left_out.update(map(id, node.values))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            strings.append(node.value)
            if id(node) not in left_out:
                added.append(node.value)
    # a string of one word is a name or a path far more often than a command line
    return tuple(dict.fromkeys(text for text in added if len(text.split()) > 1)), strings


class _Handle(NamedTuple):
    name: str | None    # the file `open` was given, None where it cannot be told
    mode: str


class _Walk:
    def __init__(self, words: tuple[str, ...], read: Callable[[str], str | None]) -> None:
        self.words, self.read = words, read
        self.names: dict[str, str] = {}             # the names whose string is known
        self.handles: dict[str, _Handle] = {}
        self.texts: dict[str, str | None] = {}
        self.unsettled = False
        self._started: set[str] = set()             # the handles written to since they were opened

    # --- values -------------------------------------------------------------------------------------

    def value(self, node: ast.AST | None) -> str | None:
        """The string or path `node` gives, where the code leaves no doubt of it."""
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else None
        if isinstance(node, ast.Name):
            return self.names.get(node.id)
        if isinstance(node, ast.Subscript):
            index = node.slice.value if isinstance(node.slice, ast.Constant) else None
            if ast.unparse(node.value) == "sys.argv" and isinstance(index, int) and 0 < index <= len(self.words):
                return self.words[index - 1]
            return None
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Div)):
            left, right = self.value(node.left), self.value(node.right)
            if left is None or right is None:
                return None
            return left + right if isinstance(node.op, ast.Add) else posixpath.join(left, right)
        if isinstance(node, ast.JoinedStr):
            parts = [part.value if isinstance(part, ast.Constant) else
                     self.value(part.value) if part.conversion == -1 and part.format_spec is None else None
                     for part in node.values]
            return None if None in parts else "".join(parts)
        return self._of_a_call(node) if isinstance(node, ast.Call) else None

    def _of_a_call(self, node: ast.Call) -> str | None:
        name = _called(node)
        if isinstance(node.func, ast.Attribute):
            receiver = node.func.value
            if name == "replace" and len(node.args) in (2, 3) and not node.keywords:
                text, old, new = self.value(receiver), self.value(node.args[0]), self.value(node.args[1])
                count = node.args[2] if len(node.args) == 3 else ast.Constant(-1)
                # a count that is no number written out leaves the text unknown, as `replace` would fail on it
                if None in (text, old, new) or not (isinstance(count, ast.Constant) and isinstance(count.value, int)):
                    return None
                return text.replace(old, new, count.value)
            if name == "read" and not node.args:
                handle = self.handle(receiver)
                return None if handle is None or handle.name is None else self.held(handle.name)
            if name == "read_text":
                path = self.value(receiver)
                return None if path is None else self.held(path)
        parts = [self.value(each) for each in node.args]
        if not parts or None in parts:
            return "~" if ast.unparse(node.func).endswith("Path.home") and not node.args else None
        if ast.unparse(node.func) in PATHS or ast.unparse(node.func) == "os.path.join":
            return posixpath.join(*parts)
        return parts[0] if ast.unparse(node.func) in ("str", "os.fspath", "os.path.expanduser") else None

    def held(self, name: str) -> str | None:
        """The text the file of a name holds where the walk stands."""
        return self.texts[name] if name in self.texts else self.read(name)

    def handle(self, node: ast.AST) -> _Handle | None:
        """The open file `node` is: an `open` call, or a name given one."""
        if isinstance(node, ast.Name):
            return self.handles.get(node.id)
        if not isinstance(node, ast.Call) or _called(node) != "open":
            return None
        plain = ast.unparse(node.func) in ("open", "io.open", "codecs.open")
        if plain:
            target, mode = node.args[0] if node.args else None, node.args[1] if len(node.args) > 1 else None
        else:
            target, mode = node.func.value, node.args[0] if node.args else None
        mode = next((each.value for each in node.keywords if each.arg == "mode"), mode)
        return _Handle(self.value(target), "r" if mode is None else self.value(mode) or "w")

    # --- writes -------------------------------------------------------------------------------------

    def put(self, name: str | None, text: str | None, *, after: bool) -> None:
        """A write of `text` to the file of `name`, `after` what it holds or in its place."""
        if name is None:
            self.unsettled = True
            return
        if after:
            before = self.held(name) or ""
            text = None if text is None or name in self.texts and self.texts[name] is None else before + text
        elif name in self.texts and self.texts[name] is None:
            text = None         # a write that could not be told may come again after this one
        self.texts[name] = text

    def writes_of(self, node: ast.AST, straight: bool) -> None:
        """The writes the calls inside `node` make."""
        for call in (each for each in ast.walk(node) if isinstance(each, ast.Call)):
            name = _called(call)
            if name == "print":
                for keyword in call.keywords:
                    if keyword.arg == "file" and (handle := self.handle(keyword.value)) is not None:
                        self.put(handle.name, None, after=False)
                continue
            if not isinstance(call.func, ast.Attribute):
                continue
            receiver = call.func.value
            given = self.value(call.args[0]) if straight and len(call.args) == 1 else None
            if name in ("write_text", "write_bytes") and call.args:
                given = self.value(call.args[0]) if straight and name == "write_text" else None
                self.put(self.value(receiver), given, after=False)
            elif name in ("write", "writelines") and call.args:
                handle = self.handle(receiver)
                if handle is None:
                    self.unsettled = self.unsettled or ast.unparse(receiver) not in ("sys.stdout", "sys.stderr")
                    continue
                if not set("wax+") & set(handle.mode):
                    continue
                key = receiver.id if isinstance(receiver, ast.Name) else ""
                after = "a" in handle.mode or key in self._started
                self.put(handle.name, given if name == "write" else None, after=after)
                self._started.add(key) if key else None
            elif name == "dump" and len(call.args) > 1 and (handle := self.handle(call.args[1])) is not None:
                self.put(handle.name, None, after=False)

    # --- statements ---------------------------------------------------------------------------------

    def give(self, target: ast.AST, value: ast.AST | None, straight: bool) -> None:
        if not isinstance(target, ast.Name):
            for each in ast.walk(target):
                if isinstance(each, ast.Name) and isinstance(each.ctx, ast.Store):
                    self.names.pop(each.id, None)
            if isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
                self.names.pop(target.value.id, None)
            return
        found = self.value(value) if straight else None
        self.names.pop(target.id, None)
        if found is not None:
            self.names[target.id] = found
        if value is not None and (handle := self.handle(value)) is not None:
            self.handles[target.id] = handle
            self._started.discard(target.id)

    def run(self, body: list[ast.stmt], *, straight: bool) -> None:
        for node in body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                if node.value is not None:
                    self.writes_of(node.value, straight)
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    self.give(target, node.value, straight)
            elif isinstance(node, ast.AugAssign):
                self.writes_of(node.value, straight)
                added = self.value(node.value) if straight and isinstance(node.op, ast.Add) else None
                if isinstance(node.target, ast.Name):
                    before = self.names.pop(node.target.id, None)
                    if before is not None and added is not None:
                        self.names[node.target.id] = before + added
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    self.writes_of(item.context_expr, straight)
                    if item.optional_vars is not None:
                        self.give(item.optional_vars, item.context_expr, straight)
                self.run(node.body, straight=straight)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.While, ast.If, ast.Try, ast.Match, ast.TryStar,
                                   ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self._may_run(node)
            else:
                self.writes_of(node, straight)

    def _may_run(self, node: ast.stmt) -> None:
        """A statement whose body may run any number of times: what it writes is not put together, and what it gives
        a name is not known."""
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for argument in ast.walk(node.args):
                if isinstance(argument, ast.arg):
                    self.names.pop(argument.arg, None)
        for name, value in ast.iter_fields(node):
            if name in ("body", "orelse", "finalbody"):
                self.run(value, straight=False)
            elif name in ("handlers", "cases"):
                for each in value:
                    self.run(each.body, straight=False)
            elif name == "target":
                self.give(value, None, False)
            elif isinstance(value, ast.expr):
                self.writes_of(value, False)
