"""What the calls of Python code put into the files they write, as far as the code's own text tells it.

Asked by the entry guard (`area-guard.py`, code_settings_change) about the files git reads its settings from: a text the
code holds can be judged as it stands, one that only the run brings cannot.

Judgement of a syntax tree: it reads no file and asks no one.
"""

from __future__ import annotations

import ast
import copy
import re
from collections.abc import Iterator
from typing import NamedTuple

from code_writes import python
from code_writes.python_tables import _COPYING_CALLS, _FILE_READS, _FILE_WRITES, _OPENERS, _PATH_READS, _PATH_WRITES
from code_writes.table_calls import mode_writes

#: The methods of a path that put what another file holds, or a link, in a place: those that name the place in their
#: one argument, and those called on it.
MOVED_TO_ARGUMENT = frozenset({"rename", "replace"})
LINKED_AT_RECEIVER = frozenset({"symlink_to", "hardlink_to"})
#: Stands, in the tree read again, for what a written file held before the code ran.
HELD = "\0held"
#: The calls that change a text by what they find in it, (what they look for, what they put) in their first arguments.
REPLACING_METHODS = frozenset({"replace"})
REPLACING_CALLS = frozenset({"re.sub", "re.subn"})
#: A text that says which setting it is: a key with its `=`, or a section's header.
NAMES_A_KEY = re.compile(r"[A-Za-z][\w-]*\s*=|\[\s*[A-Za-z][\w.-]*(?:\s+\"[^\"]*\")?\s*\]")


class Written(NamedTuple):
    call: ast.Call              # the call that writes
    target: ast.expr            # what names the file, as code_git.python_paths takes it
    source: ast.expr | None     # what a copy, a move or a link takes, None for a content written


class PythonContents:
    """Each call of `code` that puts a content in a file (`found`): a path's `write_text`, an `open` for writing with
    what is written through it, and a copy, a move or a link onto a path. Code that does not parse gives none. Whether
    one is told is asked for one at a time (`told`), since each file asked about is a reading of the code of its own."""

    def __init__(self, code: str) -> None:
        self.found: list[Written] = []
        self._trees: dict[frozenset[str], dict[str, bool]] = {}
        try:
            reader = self._reader = python._reader(code)
            calls = list(reader.written_nodes())
            linked = [call for call in reader._calls if _is_link(reader, call)]
            self.found = [Written(call, target, None) for call, target in calls if _is_content_write(reader, call)]
            self.found += [Written(call, ends[1], ends[0])
                           for call in dict.fromkeys([*(call for call, _ in calls), *linked])
                           if (ends := _transfer(reader, call)) is not None]
        except (SyntaxError, ValueError, RecursionError):
            pass

    def told(self, write: Written) -> bool:
        """Whether all `write` puts in its file is made of what the code holds, or of what that file held. A copy or a
        move is told where what it takes is a file the code writes whole, all of it told (an atomic write)."""
        try:
            if write.source is None:
                return self._told_in(_key(self._reader, write.target))
            key = _key(self._reader, write.source)
            whole = any(each.source is None and _key(self._reader, each.target) == key
                        and _writes_whole(self._reader, each.call) for each in self.found)
            return whole and self._told_in(key)
        except (SyntaxError, ValueError, RecursionError):
            return False

    def _told_in(self, file: str) -> bool:
        """Whether all that is written into `file` is told, where what `file`, and a file it is put in place of, held
        before is no new content."""
        reader = self._reader
        held = frozenset({file, *(_key(reader, each.target) for each in self.found
                                  if each.source is not None and _key(reader, each.source) == file)})
        if held not in self._trees:
            tree = _HeldBefore(reader, held).visit(copy.deepcopy(reader._tree))
            self._trees[held] = _contents(python._reader(ast.unparse(ast.fix_missing_locations(tree))))
        return self._trees[held].get(file, False)


def _writes_whole(reader, call: ast.Call) -> bool:
    """Whether a write replaces all the file holds: `write_text`, or an `open` whose mode spells `w` or `x`."""
    method = _method(reader, call)
    if method in _PATH_WRITES:
        return True
    position = 0 if method == "open" else 1
    mode = next((k.value for k in call.keywords if k.arg == "mode"),
                call.args[position] if len(call.args) > position else None)
    return isinstance(mode, ast.Constant) and isinstance(mode.value, str) and bool(set(mode.value) & {"w", "x"})


def spelled_strings(code: str) -> list[str]:
    """Every string and bytes the code spells, as Python reads it."""
    try:
        tree = python._reader(code)._tree
    except (SyntaxError, ValueError, RecursionError):
        return []
    return [node.value if isinstance(node.value, str) else node.value.decode(errors="replace")
            for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes))]


def _method(reader, call: ast.Call) -> str | None:
    """The method a call is of a value, None for a function."""
    return call.func.attr if isinstance(call.func, ast.Attribute) and reader._dotted(call.func) is None else None


def _opened_by(reader, call: ast.AST) -> ast.expr | None:
    """What names the file an `open` call, or a path's `.open()`, opens."""
    if not isinstance(call, ast.Call):
        return None
    if reader._dotted(call.func) in _OPENERS:
        return call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == "file"), None)
    return call.func.value if _method(reader, call) == "open" else None


def _is_content_write(reader, call: ast.Call) -> bool:
    return _method(reader, call) in _PATH_WRITES or _opened_by(reader, call) is not None


def _is_link(reader, call: ast.Call) -> bool:
    return _method(reader, call) in LINKED_AT_RECEIVER or reader._dotted(call.func) in ("os.symlink", "os.link")


def _transfer(reader, call: ast.Call) -> tuple[ast.expr | None, ast.expr] | None:
    """(what is copied, moved or linked, where it is put) for a call that does one of these."""
    name, method = reader._dotted(call.func), _method(reader, call)
    given = {keyword.arg: keyword.value for keyword in call.keywords}
    if name in _COPYING_CALLS:
        ends = [*call.args[:2], *(given[key] for key in ("src", "dst") if key in given)]
        return (ends[0], ends[1]) if len(ends) >= 2 else None
    if method in MOVED_TO_ARGUMENT and len(call.args) == 1:     # `text.replace(old, new)` takes two
        return call.func.value, call.args[0]
    if method in LINKED_AT_RECEIVER and call.args:
        return call.args[0], call.func.value
    return None


def _key(reader, node: ast.expr) -> str:
    """What tells one file of the code from another: its path where the code spells it, else the expression."""
    return reader._path(node) or ast.dump(reader._value(node))


def _files(reader, node: ast.expr) -> set[str]:
    """The files `node` may stand for: those it is open on, for a handle, else the path it is."""
    values = reader._values.get(node.id, []) if isinstance(node, ast.Name) else [node]
    opened = {_key(reader, named) for value in values if (named := _opened_by(reader, value)) is not None}
    return opened or {_key(reader, node)}


class _HeldBefore(ast.NodeTransformer):
    """A read of one of the files `held` put as a mark the code holds, since what it held is no new content, and any
    other file opened to be read put as a value only the run brings."""

    def __init__(self, reader, held: frozenset[str]) -> None:
        self.reader = reader
        self.held = held

    def visit_Call(self, node: ast.Call) -> ast.AST:
        reader, method = self.reader, _method(self.reader, node)
        if method in _PATH_READS | _FILE_READS and _files(reader, node.func.value) <= self.held:
            return ast.copy_location(ast.Constant(HELD), node)
        named = _opened_by(reader, node)
        if named is not None and not mode_writes(node, 0 if method == "open" else 1):
            if _key(reader, named) in self.held:
                return ast.copy_location(ast.Constant(HELD), node)
            return ast.copy_location(ast.Call(ast.Name("input", ast.Load()), [], []), node)
        return self.generic_visit(node)


def _contents(reader) -> dict[str, bool]:
    """(by file) whether all the code writes into it is told."""
    found: dict[str, bool] = {}
    for call, target in reader.written_nodes():
        if _method(reader, call) in _PATH_WRITES:
            parts = [*call.args[:1], *(k.value for k in call.keywords if k.arg == "data")]
            told = all(_told(reader, part) for part in parts)
        elif _opened_by(reader, call) is not None:
            told = _told_through(reader, call)
        else:
            continue
        key = _key(reader, target)
        found[key] = told and found.get(key, True)
    return found


def _told_through(reader, opened: ast.Call) -> bool:
    """Whether all that goes through the handle of `opened` is told. A handle handed to another call (`json.dump`,
    `parser.write`) takes what that call likes, and one that is neither named nor used goes where this does not see."""
    names = {name for name, values in reader._values.items() if any(value is opened for value in values)}

    def is_handle(node: ast.AST) -> bool:
        return node is opened or reader._key(node) in names

    used = False
    for call in reader._calls:
        if isinstance(call.func, ast.Attribute) and is_handle(call.func.value):
            used = True
            if call.func.attr in _FILE_WRITES and not all(_told(reader, part) for part in call.args):
                return False
        elif any(is_handle(part) for part in [*call.args, *(k.value for k in call.keywords)]):
            used = True
            if reader._dotted(call.func) != "print" or not all(_told(reader, part) for part in call.args):
                return False
    return used or bool(names)


def _told(reader, node: ast.expr) -> bool:
    return all(reader._held(part, frozenset()) and not reader._reads_in(part, frozenset())
               for part in (node, *_returned(reader, node))) \
        and not any(_changes_unnamed(reader, part) for part in _made_of(reader, node))


def _made_of(reader, node: ast.expr) -> Iterator[ast.AST]:
    """Every node `node` is made of: through the values of its names and what the code's functions answer with."""
    pending, names = [node], set()
    while pending:
        for part in ast.walk(pending.pop()):
            yield part
            if isinstance(part, ast.Name) and part.id not in names:
                names.add(part.id)
                pending.extend(reader._values.get(part.id, ()))
                if function := reader._functions.get(part.id):
                    pending.extend(_answers(function))


def _answers(function: ast.AST) -> list[ast.expr]:
    return [each.value for each in ast.walk(function) if isinstance(each, ast.Return) and each.value is not None]


def _returned(reader, node: ast.expr) -> Iterator[ast.expr]:
    """What the functions of the code that `node` is made with answer with."""
    for part in _made_of(reader, node):
        if isinstance(part, ast.Name) and (function := reader._functions.get(part.id)):
            yield from _answers(function)


def _changes_unnamed(reader, node: ast.AST) -> bool:
    """Whether `node` changes what a file held by texts neither of which names a setting: which one changes is then in
    the file, not in the code."""
    if not isinstance(node, ast.Call):
        return False
    if _method(reader, node) in REPLACING_METHODS and len(node.args) >= 2:
        changed, texts = node.func.value, node.args[:2]
    elif reader._dotted(node.func) in REPLACING_CALLS and len(node.args) >= 3:
        changed, texts = node.args[2], node.args[:2]
    else:
        return False
    return not any(NAMES_A_KEY.search(reader._word(text)) for text in texts) \
        and any(isinstance(part, ast.Constant) and part.value == HELD for part in _made_of(reader, changed))
