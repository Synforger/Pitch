"""What a call of the code writes: a part of code_writes.python's reader."""

from __future__ import annotations

import ast
import functools
import path_values
import posixpath

from code_writes import handed_values, table_calls
from code_writes.file_text import FileText
from collections.abc import Iterable, Iterator
from syntax_trees import walked, walked_of
from code_writes.python_tables import (
    DATE_PARTS, DOT_NAMES, FOLDER_CALLS, FOLDER_MOVES, PATH_CLASSES, PATH_MAKERS, PATH_MOVES, PATH_TRANSFERS,
    RUNS_COMMAND, RUNS_COMMAND_TOO, TAKES_OUT, TEXT_OR_DATE_CALLS, TEXT_OR_DATE_METHODS, TREE_MAKERS, UNTAKEN_FOLDER,
    _KEEPS_PATHS, _LISTING_METHODS, _LOGGER_METHODS, _PATH_CLASS_MAKERS, _PATH_PARTS, _PATH_STEPS, _PATH_TARGET_KEYWORDS,
    _PLAIN_LOGGING, _READ_PATH_KEYWORDS, _SAME_PATH, _SIBLING_METHODS, _SPELLING_CALLS, _TEMPORARY_MAKERS,
    _command_writers, _local_takes_away, _local_writes, _only_writes, _opens, _reading_calls, _reading_methods,
    _reading_prefixes, _receiver_moves, _receiver_writes)
from code_writes.python_tree import (
    EVERY_NAME, LIST_RUNNERS, MOST_PARENTS, PLAIN_RUN_KEYWORDS, UNFILED, _canonical, _chooses, _is_name, _matched_all_of,
    _may_give_itself, _pure, _spelled_list)


class _Targets:
    """What a call of the code writes: a part of code_writes.python's reader."""

    def _emptied_folders(self) -> Iterator[str]:
        """The folders a loop takes every entry away from (`for p in Path.home().iterdir(): shutil.rmtree(p)`, the
        same with `os.listdir`, `os.scandir`, a pattern that matches any name, and `os.walk`): the folder is emptied
        as `rm -rf folder/*` empties it. A loop that chooses what to remove by name or by what the entry holds is not
        one; asking only whether it is a file or a folder chooses nothing."""
        for call in self._calls:      # `map(shutil.rmtree, folder.iterdir())`
            if len(call.args) == 2 and self._dotted(call.func) == "map" \
                    and self._dotted(call.args[0]) in _local_takes_away() - {"os.rmdir", "os.removedirs"} \
                    and (listed := self._listed_entries(call.args[1])) is not None and listed[1]:
                yield from listed[0]
        for loop in walked_of(self._tree, ast.For, ast.AsyncFor, ast.ListComp, ast.SetComp, ast.GeneratorExp,
                              ast.DictComp):
            if isinstance(loop, (ast.For, ast.AsyncFor)):
                rounds = [(loop.target, loop.iter, loop.body)]
            else:
                parts = [loop.key, loop.value] if isinstance(loop, ast.DictComp) else [loop.elt]
                rounds = [(each.target, each.iter, parts) for each in loop.generators]
            for bound, over, body in rounds:
                if isinstance(bound, ast.Name) and (listed := self._listed_entries(over)) is not None:
                    yield from self._emptied_by(loop, body, bound.id, *listed, chosen_by={bound.id})
                elif isinstance(bound, ast.Tuple) and len(bound.elts) == 3 \
                        and all(isinstance(each, ast.Name) for each in bound.elts) \
                        and isinstance(over, ast.Call) and over.args and self._dotted(over.func) == "os.walk":
                    root, folders, files = (each.id for each in bound.elts)
                    walked = set(self._whole_paths(over.args[0]))
                    for inner in (node for part in body for node in ast.walk(part)):
                        if isinstance(inner, (ast.For, ast.AsyncFor)) and isinstance(inner.target, ast.Name) \
                                and isinstance(inner.iter, ast.Name) and inner.iter.id in (folders, files):
                            yield from self._emptied_by(loop, inner.body, inner.target.id, walked, False,
                                                        chosen_by={root, inner.target.id}, under=root)

    def _emptied_by(self, loop: ast.AST, body: list[ast.AST], entry: str, folders: set[str], whole: bool, *,
                    chosen_by: set[str], under: str | None = None) -> Iterator[str]:
        """`folders`, when a call in `body` takes away the entry named `entry` of them and `loop` does not choose
        which. `whole` says the entry is the path of the file and not its name alone; `under` is the name that holds
        the folder of the entry (`os.walk`'s root)."""
        for call in (node for part in body for node in ast.walk(part) if isinstance(node, ast.Call)):
            if self._takes_empty_folders_only(call):
                continue
            if any(self._is_entry(target, entry, folders, whole, under) for target in self._taken_away(call)) \
                    and not _chooses(loop, call, chosen_by):
                yield from folders
                return

    def _takes_empty_folders_only(self, call: ast.Call) -> bool:
        name = self._dotted(call.func)
        if name is None:
            return isinstance(call.func, ast.Attribute) and call.func.attr == "rmdir"
        return name in ("os.rmdir", "os.removedirs")

    def _listed_entries(self, node: ast.expr, followed: frozenset[str] = frozenset()) -> tuple[set[str], bool] | None:
        """(the folders `node` lists every entry of, whether an entry is a path and not a name alone), or None where
        it is no such listing."""
        if isinstance(node, ast.Name):
            if node.id in followed:
                return None
            given = self._given_once.get(node.id) or self._entered(node.id)
            return None if given is None else self._listed_entries(given, followed | {node.id})
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
            only = node.generators[0]
            if len(node.generators) == 1 and not only.ifs and isinstance(node.elt, ast.Name) \
                    and isinstance(only.target, ast.Name) and node.elt.id == only.target.id:
                return self._listed_entries(only.iter, followed)
            return None
        if not isinstance(node, ast.Call):
            return None
        name = self._dotted(node.func)
        if name is None and isinstance(node.func, ast.Name):
            name = node.func.id
        if name in path_values.SAME_ELEMENTS and len(node.args) == 1:
            return self._listed_entries(node.args[0], followed)
        if name in ("os.listdir", "os.scandir"):        # handed no folder, they list the current one
            folders = set(self._whole_paths(node.args[0])) if node.args else {"."}
            # what `scandir` gives stands for the path of the file, as its `.path` does
            return (folders, name == "os.scandir") if folders else None
        if name in ("glob.glob", "glob.iglob") and node.args:
            folders = {folder for path in self._whole_paths(node.args[0]) if (folder := _matched_all_of(path))}
            return (folders, True) if folders else None
        if isinstance(node.func, ast.Attribute):
            method = node.func.attr
            every = method == "iterdir" and not node.args or method in ("glob", "rglob") and node.args \
                and isinstance(node.args[0], ast.Constant) and node.args[0].value in EVERY_NAME
            folders = set(self._whole_paths(node.func.value)) if every else set()
            return (folders, True) if folders else None
        return None

    def _entered(self, name: str) -> ast.expr | None:
        """What the one `with ... as name` of the code enters."""
        given = [item.context_expr for node in walked_of(self._tree, ast.With, ast.AsyncWith) for item in node.items
                 if isinstance(item.optional_vars, ast.Name) and item.optional_vars.id == name]
        return given[0] if len(given) == 1 else None

    def _is_entry(self, node: ast.expr, entry: str, folders: set[str], whole: bool, under: str | None) -> bool:
        """Whether `node` is the path of the entry `entry` of one of `folders`: the entry itself or its `.path` where
        it is a path, else its name put after the folder."""
        while isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords \
                and self._is_path_wrapper(node.func):
            node = node.args[0]
        if whole and (_is_name(node, entry) or isinstance(node, ast.Attribute) and node.attr == "path"
                      and _is_name(node.value, entry)):
            return True
        if not whole and _is_name(node, entry) and all(posixpath.normpath(each) == "." for each in folders):
            return True         # in the current folder the name alone is the path
        head, last = self._split_last(node)
        if head is None:
            return False
        named = isinstance(last, ast.Attribute) and last.attr == "name" and _is_name(last.value, entry) \
            if whole else _is_name(last, entry)
        if not named:
            return False
        if under is not None:
            return _is_name(head, under)
        return any(path.rstrip("/") in {folder.rstrip("/") for folder in folders} for path in self._whole_paths(head))

    def _is_path_wrapper(self, function: ast.expr) -> bool:
        name = self._dotted(function) or (function.id if isinstance(function, ast.Name) else None)
        return name == "str" or name == "os.fspath" or name in path_values.PATH_MAKERS

    def _split_last(self, node: ast.expr) -> tuple[ast.expr | None, ast.expr | None]:
        """(the folder, the last part) of a path put together (`os.path.join(a, b)`, `a / b`, `a.joinpath(b)`,
        `a + "/" + b`, `f"{a}/{b}"`), else (None, None)."""
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            return node.left, node.right
        if isinstance(node, ast.JoinedStr) and len(node.values) > 1 and isinstance(node.values[-1], ast.FormattedValue):
            return ast.JoinedStr(values=node.values[:-1]), node.values[-1].value
        if not isinstance(node, ast.Call) or not node.args or node.keywords:
            return None, None
        name = self._dotted(node.func)
        if name in path_values.JOINS or name in path_values.PATH_MAKERS:
            if len(node.args) == 2:
                return node.args[0], node.args[1]
            if len(node.args) > 2:
                return ast.Call(func=node.func, args=node.args[:-1], keywords=[]), node.args[-1]
        if name is None and isinstance(node.func, ast.Attribute) and node.func.attr == "joinpath" \
                and len(node.args) == 1:
            return node.func.value, node.args[0]
        return None, None

    def _whole_paths(self, node: ast.expr) -> Iterable[str]:
        """The paths `node` stands for, the folder above one included (`Path.home().parent`, `os.path.dirname(x)`);
        none where they cannot all be composed."""
        if isinstance(node, ast.Attribute) and node.attr == "parent":      # a path's: `Path("x").parent` is "."
            return [posixpath.dirname(path) or "." for path in self._whole_paths(node.value)]
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents" \
                and isinstance(node.slice, ast.Constant) and type(node.slice.value) is int and node.slice.value >= 0:
            paths = list(self._whole_paths(node.value.value))
            for _ in range(min(node.slice.value + 1, MOST_PARENTS)):
                paths = [posixpath.dirname(path) or "." for path in paths]
            return paths
        if isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords and self._is_path_wrapper(node.func):
            return self._whole_paths(node.args[0])
        if isinstance(node, ast.Call) and node.args and self._dotted(node.func) == "os.path.dirname":
            return [posixpath.dirname(path) for path in self._whole_paths(node.args[0])]
        return self._folders().of(node) or ()

    def _listed_removal(self, call: ast.Call) -> list[ast.expr]:
        """What a command `call` runs as a list takes away (`["rm", "-rf", folder]`; `["mv", source, dest]`)."""
        name = self._dotted(call.func)
        if not (name and RUNS_COMMAND.fullmatch(name) and call.args and isinstance(call.args[0], (ast.List, ast.Tuple))):
            return []
        words = call.args[0].elts
        if not (words and isinstance(words[0], ast.Constant) and words[0].value in ("rm", "mv")):
            return []
        operands = [word for word in words[1:]
                    if not (isinstance(word, ast.Constant) and str(word.value).startswith("-"))]
        return operands if words[0].value == "rm" else operands[:-1]

    def _read_from(self, call: ast.Call) -> list[ast.expr]:
        """What names the file `call` reads: what a function that opens, or one the program table says reads a file
        (`reads_file`), is handed first or by a keyword that names a file; what such a method is called on. Nothing for
        an open that only writes, nor for a call that runs a command (read as the line it runs)."""
        if self._defined_call(call):
            return []
        name = self._dotted(call.func)
        if name is None:
            if not isinstance(call.func, ast.Attribute) or call.func.attr not in _reading_methods():
                return []
            if call.func.attr == "open" and _only_writes(call, self._member_mode_place(call.func.value)):
                return []
            return [call.func.value]
        if name in self._functions or RUNS_COMMAND.fullmatch(name) or RUNS_COMMAND_TOO.fullmatch(name):
            return []
        opens = name in _opens()
        if not (opens or name in _reading_calls() or name.startswith(_reading_prefixes())) \
                or opens and _only_writes(call, 1):
            return []
        return [k.value for k in call.keywords if k.arg in _READ_PATH_KEYWORDS][:1] or call.args[:1]

    def _replaces_text_or_date(self, call: ast.Call, receiver: ast.AST) -> bool:
        """Whether a `replace` is a string's or a date's: it is given the old and the new text, or only the
        parts of a date, or its receiver is a value that is no path. A path's takes the one place it goes to."""
        return self._replaces_by_arguments(call) or self._not_a_path(receiver)

    @staticmethod
    def _replaces_by_arguments(call: ast.Call) -> bool:
        """Whether the arguments of a `replace` are a string's (the old and the new text) or a date's (parts)."""
        return len(call.args) >= 2 or (not call.args and bool(call.keywords)
                                       and all(keyword.arg in DATE_PARTS for keyword in call.keywords))

    def _not_a_path(self, node: ast.AST) -> bool:
        """Whether `node` is text, a date or a number: a constant, a sum, a call that gives one of those, or
        a name that is given only such values. The parts are read with a stack of this function's own, and a
        name met again adds none."""
        pending = [node]
        met: set[str] = set()
        while pending:
            part = pending.pop()
            if isinstance(part, (ast.Constant, ast.JoinedStr)):
                continue
            if isinstance(part, ast.BinOp) and not isinstance(part.op, ast.Div):
                continue
            if isinstance(part, ast.Name) and part.id not in met and self._values.get(part.id):
                met.add(part.id)
                pending.extend(self._values[part.id])
            elif isinstance(part, ast.Name) and part.id in met:
                continue
            elif isinstance(part, ast.Call) and (name := self._dotted(part.func)) is not None:
                if name not in TEXT_OR_DATE_CALLS:
                    return False
            elif isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute):
                if part.func.attr in TEXT_OR_DATE_METHODS or (
                        part.func.attr == "replace" and self._replaces_by_arguments(part)):
                    continue
                if part.func.attr != "replace":
                    return False
                pending.append(part.func.value)
            else:
                return False
        return True

    def _transfers_path(self, function: ast.Attribute) -> bool:
        """Whether `function` is a copy or a move of what can be read as a path."""
        return function.attr in PATH_TRANSFERS and self._is_path(function.value)

    def _is_path(self, node: ast.AST) -> bool:
        """Whether `node` can be read as a path of pathlib, or as holding one: a path class called, what a path's
        methods and attributes give of it, a `/` with a path on a side, a name that any of its values makes one,
        what a function the code defines returns. A dict, a string and what the code does not hold are not. The
        parts are read with a stack of this function's own, and a name met again adds none."""
        pending = [node]
        met: set[str] = set()
        while pending:
            part = pending.pop()
            if isinstance(part, ast.Call):
                name = self._dotted(part.func)
                if name is None:
                    if isinstance(part.func, ast.Attribute) and part.func.attr in _PATH_STEPS:
                        pending.append(part.func.value)
                    continue
                owner, _, method = name.rpartition(".")
                if name in PATH_CLASSES or (owner in PATH_CLASSES and method in _PATH_CLASS_MAKERS):
                    return True
                if name in _KEEPS_PATHS:
                    pending.extend(part.args)
                elif (function := self._function(part.func)) is not None and name not in met:
                    met.add(name)
                    pending.extend(each.value for each in ast.walk(function)
                                   if isinstance(each, ast.Return) and each.value is not None)
                continue
            if (key := self._key(part)) is not None and key not in met:
                met.add(key)
                pending.extend(self._values.get(key, ()))
            if isinstance(part, ast.Attribute) and part.attr in _PATH_PARTS:
                pending.append(part.value)
            elif isinstance(part, ast.BinOp) and isinstance(part.op, ast.Div):
                pending.extend((part.left, part.right))
            elif isinstance(part, (ast.List, ast.Tuple, ast.Set)):
                pending.extend(part.elts)
            elif isinstance(part, ast.IfExp):
                pending.extend((part.body, part.orelse))
            elif isinstance(part, ast.BoolOp):
                pending.extend(part.values)
            elif isinstance(part, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
                pending.append(part.elt)
            elif isinstance(part, (ast.Subscript, ast.Starred, ast.NamedExpr, ast.Await)):
                pending.append(part.value)
        return False

    def _function(self, node: ast.AST) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
        """The function the code defines that a name stands for, through its aliases (`g = f`)."""
        if not isinstance(node, ast.Name):
            return None
        return self._functions.get(self._dotted(node) or "")

    def _dotted(self, node: ast.AST) -> str | None:
        """The dotted name a call's function stands for when it reads off an imported module or is a
        plain name (`osp.relpath` -> `os.path.relpath`), else None (a method of a value).

        A name an alias gives is followed to what it is given, and the attributes read off a module
        are put on after, from the inside out. The two are followed with a stack of this function's
        own (the attributes still to put on, and the aliases being followed, so a cycle stops), so
        that how long a chain of aliases or attributes runs does not reach the depth of the program's."""
        attributes: list[str] = []      # to put on the name found, the last to put on first
        following: list[str] = []       # the aliases being followed
        try:
            while True:
                if isinstance(node, ast.Name):
                    if node.id in self._aliases and node.id not in self._resolving:
                        self._resolving.add(node.id)
                        following.append(node.id)
                        node = self._aliases[node.id]
                        continue
                    if node.id in self._rebound:
                        found = None
                    else:
                        found = _canonical(self._modules[node.id]) if node.id in self._modules else node.id
                    break
                chain: list[str] = []
                root = node
                while isinstance(root, ast.Attribute):
                    chain.append(root.attr)
                    root = root.value
                if (isinstance(root, ast.Name) and root.id in self._modules and root.id not in self._values
                        and root.id not in self._rebound):
                    attributes += chain
                    node = root
                    continue
                found = None
                break
            for attribute in reversed(attributes):
                found = _canonical(f"{found}.{attribute}")
            return found
        finally:
            self._resolving.difference_update(following)

    def _prints(self, call: ast.Call) -> bool:
        """Whether what `call` is handed goes to a standard stream as text: `print` with no `file=` or
        with a standard stream for it, a write to one, `sys.exit`. A `print` the code defines is not."""
        name = self._dotted(call.func)
        if name in ("sys.stdout.write", "sys.stderr.write", "sys.exit"):
            return True
        return name == "print" and "print" not in self._functions and all(
            keyword.arg is not None
            and (keyword.arg != "file" or self._dotted(keyword.value) in ("sys.stdout", "sys.stderr"))
            for keyword in call.keywords)

    def _targets(self, call: ast.Call, *, known_writes_only: bool = False, operands: bool = True) -> list[ast.AST]:
        """What `call` writes (see the module's docstring): what it writes itself, and what a function handed
        to it may write when the call runs it."""
        return [*self._own_targets(call, known_writes_only=known_writes_only, operands=operands), *self._run_on(call),
                *self._folder_destination(call)]

    def _folder_destination(self, call: ast.Call) -> list[ast.AST]:
        """Where a copy or a move puts into, spelled so that no reader takes it for a file (UNTAKEN_FOLDER:
        `shutil.copytree("lib", ".")`, `Path(a).rename("..")`, `shutil.copytree("lib", "sub")`), written so that it
        is read as the folder itself (table_calls.FOLDER_ITSELF)."""
        name = self._dotted(call.func)
        if name in _local_writes():         # a function is handed where it goes second
            goes = table_calls.argument(call, 1, "dst")
        elif isinstance(call.func, ast.Attribute) and (
                name is None and call.func.attr in _receiver_moves() and len(call.args) == 1
                or self._transfers_path(call.func)):
            goes = next((k.value for k in call.keywords if k.arg in _PATH_TARGET_KEYWORDS),
                        call.args[0] if call.args else None)
        else:
            return []
        if goes is None:
            return []
        value = self._value(goes)
        if isinstance(value, ast.Call) and self._dotted(value.func) in FOLDER_CALLS:
            folder = "."
        else:
            folder = DOT_NAMES.get(self._dotted(value) or "") or self._spelled_folder(goes)
        if folder is None or not UNTAKEN_FOLDER.fullmatch(folder):
            return []
        return [ast.Constant(value=table_calls.FOLDER_ITSELF.format(folder.rstrip("/")))]

    def _own_targets(self, call: ast.Call, *, known_writes_only: bool, operands: bool = True) -> list[ast.AST]:
        """What `call` writes itself; with `known_writes_only`, nothing for a call this module does not know
        as one that writes."""
        args = [*call.args, *(k.value for k in call.keywords)]
        name = self._dotted(call.func)
        # A socket's address is opened, not written: that one argument is left out, every other one stays.
        called = f".{call.func.attr}" if name is None and isinstance(call.func, ast.Attribute) else name
        if called is not None and self._is_address(address := table_calls.address_of(called, call)):
            args = [each for each in args if each is not address]
        if name is None and isinstance(call.func, ast.Attribute):
            method, receiver = call.func.attr, call.func.value
            # A logger writes where its handlers were set up to, not where it is handed a word.
            if isinstance(receiver, ast.Name) and receiver.id in self._loggers and method in _LOGGER_METHODS:
                return []
            if method in TAKES_OUT and self._is_own_container(receiver):
                return []
            # A string's replace takes the old and the new text, a date's the parts of the date; a path's takes
            # where it goes.
            if method in _receiver_writes() and not (method == "replace"
                                                     and self._replaces_text_or_date(call, receiver)):
                return [receiver, *(call.args[:1] if method in _receiver_moves() else [])]
            if self._transfers_path(call.func):
                goes = [*call.args[:1], *(k.value for k in call.keywords if k.arg in _PATH_TARGET_KEYWORDS)]
                return [*([receiver] if method in PATH_MOVES and goes else []), *goes]
            if method == "open":
                return [receiver] if table_calls.mode_writes(call, self._member_mode_place(receiver)) else []
            goes = [*call.args[:1], *(k.value for k in call.keywords if k.arg == "file_or_filename")] \
                if method == "write" and self._may_be_tree(receiver) else []
            if goes and self._is_tree(receiver):
                return goes
            if self._pure_method(method) or known_writes_only or table_calls.only_reads(f".{method}", call):
                return goes
            return [*goes, *self._but_file_text(call, args),
                    *table_calls.unpacked_into(f".{method}", call, self._spelled_folder)]
        if self._defined_call(call) or self._runs_reading_lambda(call) or self._runs_reading_function(call):
            return []
        if name in _opens():
            return table_calls.opened_targets(name, call)
        if name is not None and (name in self._functions or _pure(name) or table_calls.only_reads(name, call)):
            return []
        if name == "shutil.which" and self._runs_as_spelled():     # it only looks a program up
            return []
        if name is not None and (RUNS_COMMAND.fullmatch(name) or RUNS_COMMAND_TOO.fullmatch(name)):
            first = call.args[0] if call.args else None
            words = []
            for line in self._handed_lists(call) or ([first] if first is not None else []):
                each = line.elts[1:] if isinstance(line, (ast.List, ast.Tuple)) and line.elts else [line]
                words += each[1:] if self._runs_a_python_file(line) else each
            if (not operands and not self._names_a_writer) \
                    or self._runs_reading_list(call, known_writes_only=known_writes_only):
                return []
            return [*words, *call.args[1:], *(k.value for k in call.keywords if k.arg != "env")]
        # `Path.copy(source, target)`, called off the class, writes as the path's own method does
        owner, _, method = (name or "").rpartition(".")
        writes = name in _local_writes() | FOLDER_MOVES or (owner in PATH_CLASSES and method in PATH_TRANSFERS)
        if known_writes_only and not writes:
            return []
        if known_writes_only or name is None:
            return args
        if not writes:
            args = self._but_file_text(call, args)
        return [*args, *table_calls.unpacked_into(name, call, self._spelled_folder)]

    def _but_file_text(self, call: ast.Call, args: list[ast.expr]) -> list[ast.expr]:
        """`args` of `call`, one this module does not know, without those that are what a file holds (FileText): such a
        call is handed no path by them, so the file they were read from is not one it writes. All of them where the call
        runs what it is handed."""
        if self._file_text.runs_text(call):
            return args
        return [arg for arg in args if not self._file_text.holds(arg)]

    @functools.cached_property
    def _file_text(self) -> FileText:
        return FileText(nodes=self._nodes, parents=self._parents, reads=self._reads, values=self._values,
                        assigned=self._assigned, counts=self._counts, functions=self._functions, classes=self._classes,
                        modules=self._modules, dotted=self._dotted, makes_a_value=self._makes_a_value)

    def _handed_lists(self, run: ast.Call) -> list[ast.expr] | None:
        """The lists a function of the code is handed, where `run` is all that it does with them: `run` runs the one
        parameter of a function of one parameter, which nothing else reads, with no output sent to a file, and every
        use of the function is a call handing it a list written there. None otherwise."""
        if len(run.args) != 1 or not isinstance(run.args[0], ast.Name) or self._dotted(run.func) not in LIST_RUNNERS \
                or any(keyword.arg not in PLAIN_RUN_KEYWORDS
                       or keyword.arg in ("stdout", "stderr") and self._dotted(keyword.value) not in UNFILED
                       for keyword in run.keywords):
            return None
        name = run.args[0].id
        function = next((each for each in self._functions.values()
                         if [arg.arg for arg in ast.walk(each.args) if isinstance(arg, ast.arg)] == [name]
                         and not (each.args.vararg or each.args.kwarg or each.args.defaults or each.decorator_list)
                         and any(node is run for node in ast.walk(each))), None)
        if function is None or not self._used_once(name) or self._counts.get(function.name) != 1:
            return None
        calls = [each for each in self._calls if isinstance(each.func, ast.Name) and each.func.id == function.name]
        named = sum(isinstance(node, ast.Name) and node.id == function.name for node in self._nodes)
        if not calls or named != len(calls) \
                or any(len(each.args) != 1 or each.keywords or not _spelled_list(each.args[0]) for each in calls):
            return None
        return [each.args[0] for each in calls]

    def _spelled_folder(self, node: ast.expr, *, whole: bool = False) -> str | None:
        """The one string `node` stands for as a path: written there, given to a name once, made a path or a string of,
        or put together as `_joined` settles it (with `whole`, also where no name takes part). None where the code
        does not spell it."""
        followed: set[str] = set()
        while True:
            if isinstance(node, ast.Name) and node.id not in followed and node.id in self._given_once:
                followed.add(node.id)
                node = self._given_once[node.id]
            elif isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords \
                    and self._dotted(node.func) in PATH_MAKERS | _SPELLING_CALLS:
                node = node.args[0]
            elif isinstance(node, ast.Constant):
                return node.value if isinstance(node.value, str) else None
            else:
                return self._joined(node, whole=whole)

    @functools.cached_property
    def _handed_values(self) -> handed_values.HandedValues:
        return handed_values.HandedValues(self._nodes)

    def _member_mode_place(self, receiver: ast.expr) -> int:
        """Where `.open` of `receiver` takes its mode (table_calls.member_mode_place). An archive is known only where
        the code makes it there, or where every binding of its name gives it one; any other receiver is read as a
        path."""
        made = [receiver]
        if isinstance(receiver, ast.Name) and not self._reaches_names and not self._takes_all_names:
            made = self._handed_values.of(receiver.id) or made
        places = set()
        for each in made:
            name = self._dotted(each.func) if isinstance(each, ast.Call) else None
            places.add(table_calls.member_mode_place(name) if name is not None else 0)
        return places.pop() if len(places) == 1 else 0

    @functools.cached_property
    def _loggers(self) -> frozenset[str]:
        """The names one plain assignment alone gives a logger of `logging.getLogger`, where the code does nothing with
        `logging` or with a logger that could make its method write what it is handed: of `logging` it takes only such
        loggers, `basicConfig` without a handler or a stream, and the levels, and it uses each logger only by calling
        its methods (_LOGGER_METHODS). A handler or a filter of the code's own, a method put on a logger and a
        `getLogger` put in the place of the real one leave no name here."""
        given = {name: value for name, value in self._given_once.items()
                 if isinstance(value, ast.Call) and self._dotted(value.func) == "logging.getLogger"}
        if not given:
            return frozenset()
        made = {id(value) for value in given.values()}
        for name, module in self._modules.items():
            if module != "logging" and not module.startswith("logging."):
                continue
            for read in self._reads.get(name, ()):
                part: ast.AST = read
                taken = module.partition(".")[2]        # `from logging import getLogger`: the name is the part
                if not taken:
                    part = self._parents[id(read)]
                    taken = part.attr if isinstance(part, ast.Attribute) else ""
                if taken.isupper():
                    continue
                call = self._parents[id(part)]
                if not (isinstance(call, ast.Call) and call.func is part and (
                        taken == "getLogger" and id(call) in made
                        or taken == "basicConfig" and not call.args
                        and all(keyword.arg in _PLAIN_LOGGING for keyword in call.keywords))):
                    return frozenset()
        for name in given:
            for read in self._reads.get(name, ()):
                method = self._parents[id(read)]
                if not (isinstance(method, ast.Attribute) and method.attr in _LOGGER_METHODS
                        and isinstance(call := self._parents[id(method)], ast.Call) and call.func is method):
                    return frozenset()
        return frozenset(given)

    @functools.cached_property
    def _names_a_writer(self) -> bool:
        """Whether a string of the code has a word that is the name of a program that puts files in place
        (_command_writers), with or without its folder (`cp`, `/bin/cp`): however the code builds the list it runs,
        the program is spelled somewhere in it, and what that program is handed is then a write of the code
        (`cp -R build/. scripts`)."""
        writers = _command_writers()
        return any(word.rpartition("/")[2] in writers for node in self._nodes
                   if isinstance(node, ast.Constant) and isinstance(node.value, str) for word in node.value.split())

    def _is_tree(self, node: ast.AST) -> bool:
        """Whether `node` is an XML tree (`ET.ElementTree(root)`, `ET.parse(path)`), or a name one of whose values is."""
        values = self._values.get(node.id, []) if isinstance(node, ast.Name) else [node]
        return any(isinstance(value, ast.Call) and self._dotted(value.func) in TREE_MAKERS for value in values)

    def _may_be_tree(self, node: ast.AST) -> bool:
        """Whether `node` may hold an XML tree further off than _is_tree looks: through the names it is given by (the
        list a `for` takes from) and what a function of the code returns. The parts are read with a stack of this
        function's own, and a name or a function met again adds none."""
        pending = [node]
        met: set[object] = set()
        while pending:
            part = pending.pop()
            if isinstance(part, ast.Call):
                if self._dotted(part.func) in TREE_MAKERS:
                    return True
                if (function := self._function(part.func)) is not None and function not in met:
                    met.add(function)
                    pending.extend(each.value for each in ast.walk(function)
                                   if isinstance(each, ast.Return) and each.value is not None)
            elif isinstance(part, ast.Name) and part.id not in met:
                met.add(part.id)
                pending.extend(self._values.get(part.id, ()))
            elif isinstance(part, (ast.List, ast.Tuple, ast.Set)):
                pending.extend(part.elts)
            elif isinstance(part, ast.IfExp):
                pending.extend((part.body, part.orelse))
            elif isinstance(part, ast.BoolOp):
                pending.extend(part.values)
            elif isinstance(part, (ast.Subscript, ast.Starred, ast.NamedExpr, ast.Await)):
                pending.append(part.value)
        return False

    @functools.cached_property
    def _indexed(self) -> list[ast.AST]:
        """The index of each subscript that runs a `__getitem__` of the code that does more than read (`A()["x"]`):
        what that method is handed, as a call's argument would be."""
        makers = {name for name, cls in self._classes.items()
                  if any(isinstance(item, ast.FunctionDef) and item.name == "__getitem__"
                         and not self._reads_only_member(item) for item in cls.body)}
        if not makers:
            return []
        return [node.slice for node in walked_of(self._tree, ast.Subscript)
                if any(isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in makers
                       for value in (self._values.get(node.value.id, []) if isinstance(node.value, ast.Name)
                                     else [node.value]))]

    def _path(self, node: ast.expr) -> str | None:
        """The path `node` stands for, where the code spells it."""
        return self._spelled_folder(node)

    def _is_address(self, node: ast.AST | None) -> bool:
        """Whether `node`, or what a name one plain assignment alone binds was given, is an internet socket's address
        that brings no path: a tuple of a host, a port that is a number, and what follows them."""
        node = self._given_once.get(node.id, node) if isinstance(node, ast.Name) else node
        return isinstance(node, ast.Tuple) and len(node.elts) > 1 \
            and all(self._brings_no_path(part, set()) for part in node.elts) \
            and self._brings_no_path(node.elts[1], set(), number=True)

    def _brings_no_path(self, node: ast.AST, met: set[str], *, number: bool = False) -> bool:
        """Whether a part of an address can hold no path: a number, a text with neither `/` nor `~` (the words the
        command line hands the code are written out as such texts), `int()` of anything, `str()` of these, each also
        by a name one plain assignment alone binds. With `number`, only a number. A value of the environment is not
        one: the code may have written it."""
        if isinstance(node, ast.Name):
            return node.id in self._given_once and node.id not in met \
                and self._brings_no_path(self._given_once[node.id], met | {node.id}, number=number)
        if isinstance(node, ast.Constant):
            return isinstance(node.value, (int, float)) \
                or not number and isinstance(node.value, str) and not {"/", "~"} & set(node.value)
        if not isinstance(node, ast.Call) or node.keywords:
            return False
        called = self._dotted(node.func)
        if called not in ("int", "str") or called in self._functions:
            return False
        return called == "int" or not number and all(self._brings_no_path(each, met) for each in node.args)

    def _folders(self) -> path_values.PathFolders:
        if self._held_in is None:
            self._held_in = path_values.PathFolders(self._tree, self._modules, self._values_in_sight)
        return self._held_in

    def _stays_in(self, part: ast.AST, beside: bool) -> list[tuple[ast.AST, str | None, bool | None]] | None:
        """What to read for the folder of a target `part` that does not compose whole: the values of a name, each side
        of a choice, what a function of the code returns, or what `part` only goes down from (the left of a `/`, a
        listing of a folder, the same path spelled another way). Each comes with whether the folder holding it is what
        is taken (`p.parent`, `p.with_suffix(s)`), or None for a part put under a folder, which is read as written.
        None for anything else, which may go further up (`p.parent.parent`) and is read as written, with all it names."""
        if isinstance(part, (ast.Name, ast.Attribute)):
            if values := self._values_in_sight(part):
                return [(value, self._key(part), beside) for value in values]
            one_up = isinstance(part, ast.Attribute) and part.attr == "parent"
            return [(part.value, None, True)] if one_up and not beside else None
        if isinstance(part, ast.IfExp):
            # what the condition names is read as written: a string it holds to the value may be the one taken
            return [(part.test, None, None), (part.body, None, beside), (part.orelse, None, beside)]
        if isinstance(part, ast.Subscript):
            return [(part.value, None, beside)] if self._is_listing(part) else None
        if isinstance(part, ast.BinOp):
            # what is put under a folder, and the folder holding that, are both in the folder
            return [(part.left, None, False), (part.right, None, None)] if isinstance(part.op, ast.Div) else None
        if not isinstance(part, ast.Call):
            return None
        name = self._dotted(part.func)
        if name is None and isinstance(part.func, ast.Attribute):
            method, receiver = part.func.attr, part.func.value
            if method == "joinpath":
                return [(receiver, None, False), *((arg, None, None) for arg in part.args)]
            if method in _LISTING_METHODS:
                # A pattern that climbs has a `..` in the code, where no target is read this way at all.
                patterns = [*part.args, *(k.value for k in part.keywords if k.arg == "pattern")]
                if not all(isinstance(each, ast.Constant) and isinstance(each.value, str) for each in patterns):
                    return None
                if beside and method != "iterdir" and any(_may_give_itself(each.value) for each in patterns):
                    return None     # the folder holding what is the folder itself stands above it
                return [(receiver, None, False)]
            if method in _SIBLING_METHODS:
                return None if beside else [(receiver, None, True)]
            return [(receiver, None, beside)] if method in _SAME_PATH and not part.args else None
        if (function := self._function(part.func)) is not None:
            returned = [each.value for each in ast.walk(function) if isinstance(each, ast.Return) and each.value]
            return None if function.decorator_list or not returned else [(each, None, beside) for each in returned]
        if name in _TEMPORARY_MAKERS and (folder := next((k.value for k in part.keywords if k.arg == "dir"), None)):
            # what it makes is in `dir`
            return [(folder, None, False), *((k.value, None, None) for k in part.keywords if k.arg != "dir")]
        if part.args and (name == "posixpath.join" or name in PATH_MAKERS and len(part.args) > 1):
            return [(part.args[0], None, False), *((arg, None, None) for arg in part.args[1:])]
        if len(part.args) == 1 and (name in _SPELLING_CALLS | PATH_MAKERS
                                    or name in path_values.SAME_ELEMENTS and self._is_listing(part.args[0])):
            return [(part.args[0], None, beside)]
        return None
