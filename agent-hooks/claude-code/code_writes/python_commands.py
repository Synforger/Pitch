"""The commands the code starts: a part of code_writes.python's reader."""

from __future__ import annotations

import ast
import functools
import os
import posixpath
import shlex

from collections.abc import Iterator
from syntax_trees import walked_of
from calls import run_values
from code_writes.python_tables import (
    ASKS_OF_ANY_ENVIRONMENT, ASKS_THE_HOOK, DYNAMIC, ENTRY_HOOK, GIT_SKIP, GIVES_A_MODULE, JOINED_PIECES, PATH_CLASSES,
    PATH_MAKERS, PYTHON_PROGRAM, REPLACED_MODULES, RUNS_COMMAND, RUNS_COMMAND_TOO, RUN_MODULES, SHELL_CODE_OPTION,
    SHELL_PROGRAMS,
    _COPYING_CALLS, _FILE_READS, _FILE_WRITES, _OPENERS, _PATH_READS, _PATH_WRITES, _receiver_writes, _words_only)
from code_writes.python_tree import (
    ENVIRONS, ENVIRON_READS, ENVIRON_SETTERS, LIST_RUNNERS, PLAIN_DUNDERS, PLAIN_RUN_KEYWORDS, SIGHT_IMPORTS, SYS_DATA,
    _is_an_interpreter, _outside_standard_library, _reaches_in, _with_handed, _written_out)


class _Commands:
    """The commands the code starts: a part of code_writes.python's reader."""

    def _runs_a_python_file(self, command: ast.expr) -> bool:
        """Whether `command`, the list a call runs, starts Python on a file, which it reads and does not write: the
        program is `sys.executable` or an interpreter (_is_an_interpreter), and the word after it is no option and
        nothing that makes it names the entry guard (ENTRY_HOOK). What the file writes is read in the file. Told
        from the code alone: a reading kept for an imported file is taken again as it is (text_reads)."""
        if not isinstance(command, (ast.List, ast.Tuple)) or len(command.elts) < 2:
            return False
        program, script = command.elts[:2]
        if isinstance(program, ast.Starred) or isinstance(script, ast.Starred) \
                or not self._is_this_python(program) and not _is_an_interpreter(self._word(program)):
            return False
        word = self._value(script)
        if isinstance(word, ast.Constant) and isinstance(word.value, str) and word.value.startswith("-"):
            return False
        parts: list[str] = []
        self._sources(script, set(), parts)
        return not any(ENTRY_HOOK in part.casefold() for part in parts)

    def _given_alone(self, name: str) -> ast.expr | None:
        """What the one statement that gives `name` a value gives it, where that statement gives it to `name` alone
        (`a = b = [...]` leaves the list a second name) and `name` is read once (_used_once)."""
        if not self._used_once(name):
            return None
        return next((node.value for node in self._nodes if isinstance(node, ast.Assign) and len(node.targets) == 1
                     and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name), None)

    @functools.cached_property
    def _shows_every_call(self) -> bool:
        """Whether no function of the code can be called but by its name: the code reaches nothing it does not
        name (_names_all_it_reaches)."""
        return self._names_all_it_reaches(SIGHT_IMPORTS)

    def _names_all_it_reaches(self, imports: frozenset[str]) -> bool:
        """Whether the code imports only `imports` and binds each imported name once, looks no name up by a string
        and runs none (DYNAMIC, a dunder, `sys.modules`), reads no frame, writes or removes no attribute and hands
        no module on as a value."""
        if any(self._counts.get(name) != 1 for name in self._modules):
            return False
        # the imports first: they tell most large modules apart before the whole of the code is walked
        for node in walked_of(self._tree, ast.Import, ast.ImportFrom):
            if isinstance(node, ast.Import):
                if any(alias.name not in imports for alias in node.names):
                    return False
            elif node.level or node.module not in imports or any(
                    alias.name == "*" or _reaches_in(alias.name)
                    or node.module == "sys" and alias.name not in SYS_DATA for alias in node.names):
                return False
        roots = {id(node.value) for node in self._nodes if isinstance(node, ast.Attribute)}
        for node in self._nodes:
            if isinstance(node, ast.Name):
                if node.id in DYNAMIC or node.id.startswith("__") and node.id not in PLAIN_DUNDERS:
                    return False
                if self._modules.get(node.id) in imports and id(node) not in roots:
                    return False
            elif isinstance(node, ast.Attribute):
                owner, _, rest = (self._dotted(node) or "").partition(".")
                if not isinstance(node.ctx, ast.Load) or _reaches_in(node.attr) \
                        or owner == "sys" and rest.partition(".")[0] not in SYS_DATA:
                    return False
        return True

    @functools.cached_property
    def _environment_put(self) -> frozenset[str] | None:
        """The names the code writes into the variables the commands it runs inherit (`os.environ["X"] = …`, `del`);
        None where it may change them any other way: it calls or hands on `os.putenv` or `os.unsetenv`, names
        `os.environ` in any way but one that only reads it or writes a name it spells (another name for it, handing it
        to a function), or takes every name of `os` (`from os import *`)."""
        if any(isinstance(node, ast.ImportFrom) and node.module in ("os", "posix")
               and any(alias.name == "*" for alias in node.names) for node in self._nodes):
            return None
        read: set[int] = set()              # the nodes standing where they are only read
        put: set[str] = set()
        for node in self._nodes:
            if isinstance(node, ast.Attribute) and node.attr in ENVIRON_READS:
                read.add(id(node.value))
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
                read.add(id(node.value))
            elif isinstance(node, ast.Subscript) and self._dotted(node.value) == "os.environ" \
                    and (name := self._held_word(node.slice)) != "_":
                read.add(id(node.value))
                put.add(name)
            elif isinstance(node, ast.Compare) and all(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
                read.update(map(id, node.comparators))
            elif isinstance(node, ast.Call) and self._dotted(node.func) == "dict":
                read.update(map(id, node.args))
            elif isinstance(node, ast.Call) and RUNS_COMMAND.fullmatch(self._dotted(node.func) or ""):
                read.update(id(keyword.value) for keyword in node.keywords if keyword.arg == "env")      # a child's
            elif isinstance(node, ast.Dict):
                read.update(id(value) for key, value in zip(node.keys, node.values) if key is None)
            elif isinstance(node, (ast.For, ast.comprehension)):
                read.add(id(node.iter))
        if any(named in ENVIRON_SETTERS or named in ENVIRONS and id(node) not in read
               for node in self._nodes if isinstance(node, (ast.Name, ast.Attribute))
               for named in [self._dotted(node)]):
            return None
        return frozenset(put)

    @property
    def _changes_environment(self) -> bool:
        """Whether the code may change the variables the commands it runs inherit (_environment_put)."""
        return self._environment_put != frozenset()

    def _run_on(self, call: ast.Call) -> list[ast.AST]:
        """What a writing function handed to `call` may be run on: the other arguments and a method's receiver.
        Nothing for a call of a function of the code, which binds its parameters to the arguments."""
        if self._function(call.func) is not None or self._handed_functions(call.func):
            return []
        handed = [*call.args, *(k.value for k in call.keywords)]
        rest = [each for each in handed if not self._writes_when_run(each)]
        if len(rest) == len(handed):
            return []
        method = isinstance(call.func, ast.Attribute) and self._dotted(call.func) is None
        return [*([call.func.value] if method else []), *rest]

    def _writes_when_run(self, node: ast.AST) -> bool:
        """Whether `node` is a lambda or a function of the code that writes when it is run: written where it is
        handed, by a name, picked by a condition or wrapped by `functools.cmp_to_key` or `partial`, and a method of
        a class of the code, handed or named to `operator.methodcaller`. It writes when its body makes a call known
        to write (what `known_writes_only` counts, and a write method called off a path's class), itself or in a
        function or a class's member of the code it calls or hands on; a member is found by its name alone. A call
        this module does not know makes it no writer: a key or a replacement function calls many that write
        nothing. The parts are read with a stack of this function's own, each function once and each member's name
        once, so members that name one another end."""
        pending = [node]
        met: set[int] = set()
        asked: set[str] = set()
        while pending:
            part = pending.pop()
            if isinstance(part, ast.IfExp):
                pending.extend((part.body, part.orelse))
            elif isinstance(part, ast.BoolOp):
                pending.extend(part.values)
            elif isinstance(part, ast.Call) and self._dotted(part.func) in ("functools.cmp_to_key", "functools.partial"):
                pending.extend(part.args)
            elif self._calls_a_writer(value := self._value(part)):
                return True
            elif isinstance(value, ast.Call) and value.args and self._dotted(value.func) == "operator.methodcaller":
                pending.extend(self._members_named(
                    self._joined(self._value(value.args[0]), whole=True) or self._word(value.args[0]), asked))
            elif isinstance(part, ast.Attribute) and self._dotted(part) is None:
                pending.extend(self._members_named(part.attr, asked))
            elif (function := part if isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef))
                    else self._lambda(part) or self._function(part)) is not None and id(function) not in met:
                met.add(id(function))
                for inner in ast.walk(function):
                    if not isinstance(inner, ast.Call):
                        continue
                    owner, _, method = (self._dotted(inner.func) or "").rpartition(".")
                    if (self._own_targets(inner, known_writes_only=True)
                            or owner in PATH_CLASSES and method in _receiver_writes()):
                        return True
                    pending.extend(each for each in (inner.func, *inner.args) if self._function(each) is not None)
                    if isinstance(inner.func, ast.Attribute):
                        pending.append(inner.func)
        return False

    def _members_named(self, name: str, asked: set[str]) -> Iterator[ast.AST]:
        """The methods, and the values of a class's body, that a class of the code gives `name`; nothing for a name
        in `asked`, which it joins."""
        if name in asked:
            return
        asked.add(name)
        for cls in walked_of(self._tree, ast.ClassDef):
            yield from (node for node in cls.body
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name)
            yield from (value for given, value in run_values.class_gives(cls) if given == name)

    def _calls_a_writer(self, node: ast.AST | None) -> bool:
        """Whether `node` is `operator.methodcaller` of a method that writes what it is called on: a write method of a
        path's (`replace` with one argument, a string's takes two), or an `open` handed a writing mode."""
        if not (isinstance(node, ast.Call) and node.args and self._dotted(node.func) == "operator.methodcaller"):
            return False
        method = self._word(node.args[0])
        if method == "open":
            modes = [*node.args[1:2], *(keyword.value for keyword in node.keywords if keyword.arg == "mode")]
            return any(keyword.arg is None for keyword in node.keywords) \
                or any(mark in self._word(mode) for mode in modes for mark in "wax+")
        return method in _receiver_writes() and not (method == "replace" and len(node.args) != 2)

    def _asks_anywhere(self, line: ast.List | ast.Tuple) -> bool:
        """Whether `line` asks a word of ASKS_OF_ANY_ENVIRONMENT."""
        return self._held_word(line.elts[2]) in ASKS_OF_ANY_ENVIRONMENT

    def question_lists(self) -> tuple[list[tuple[ast.Call, ast.List | ast.Tuple]], frozenset[str]]:
        """(the call, the list it runs) for each question as written alone, and the variables the hooks of the words
        held to the call are read from."""
        found: list[tuple[ast.Call, ast.List | ast.Tuple]] = []
        reads: set[str] = set()
        for call in self._calls:
            if self._dotted(call.func) not in LIST_RUNNERS or len(call.args) != 1:
                continue
            first = call.args[0]
            if isinstance(first, ast.Name):
                first = self._given_alone(first.id)
            if not isinstance(first, (ast.List, ast.Tuple)) or (read := self._asks_the_hook(first)) is None:
                continue
            anywhere = self._asks_anywhere(first)
            if all(anywhere and keyword.arg == "env" or self._keeps_the_question(keyword) for keyword in call.keywords):
                found.append((call, first))
                if not anywhere:
                    reads |= read
        return found, frozenset(reads)

    def _keeps_the_question(self, keyword: ast.keyword) -> bool:
        """Whether an option of the run leaves its program, its words and what they are read by as the list says."""
        if keyword.arg == "env":
            names = self._handed_names(keyword.value)
            return names is not None and all(map(_words_only, names))
        return keyword.arg in PLAIN_RUN_KEYWORDS - {"cwd"}

    def environment_given(self, *, by_its_runs: bool = True) -> frozenset[str] | None:
        """See the module's environment_given."""
        names = self._environment_put
        if names is None or self._replaces_the_run():
            return None
        if not by_its_runs:
            return names
        unheld = [call for call, line in self.question_lists()[0] if self._asks_anywhere(line)]
        for call in self._calls:
            name = self._dotted(call.func) or ""
            if call in unheld or not (RUNS_COMMAND.fullmatch(name) or RUNS_COMMAND_TOO.fullmatch(name)):
                continue
            if name.startswith("os.") and name.endswith(("e", "spawn", "spawnp")):      # handed one by place
                return None
            for keyword in call.keywords:
                if keyword.arg not in (None, "env"):
                    continue
                handed = None if keyword.arg is None else self._handed_names(keyword.value)
                if handed is None:
                    return None
                names |= handed
        return names

    def _replaces_the_run(self) -> bool:
        """Whether any node of the code may replace what a run of it does (_may_replace), or an import brings in what
        replaces one without naming it in the tree: a patch of a dotted name (`unittest.mock`), or every name of a file
        that is none of the standard library's."""
        if any(name.split(".")[0] == "mock" or name.startswith("unittest.mock") for name in self._modules.values()) \
                or any(isinstance(node, ast.Import) and any(alias.name == "unittest.mock" for alias in node.names)
                       or isinstance(node, ast.ImportFrom) and any(alias.name == "*" for alias in node.names)
                       and (node.level or _outside_standard_library(node.module or "")) for node in self._nodes):
            return True
        roots = {id(node.value) for node in self._nodes if isinstance(node, ast.Attribute)}
        return any(self._may_replace(node, id(node) in roots) for node in self._nodes)

    def _may_replace(self, node: ast.AST, is_root: bool) -> bool:
        """Whether `node` may put another run or another path in the place of the one the code spells: it runs or
        reaches what the tree does not show, hands a module of a run on as a value, writes an attribute of one or
        of a class, or reads what such a module hides."""
        if isinstance(node, ast.Name):
            module = self._modules.get(node.id)
            return node.id in ("eval", "exec", "setattr", "globals", "__import__") \
                or module in RUN_MODULES and not is_root or module in GIVES_A_MODULE
        if not isinstance(node, ast.Attribute):
            return False
        name, hidden = self._dotted(node) or "", node.attr.startswith("__")
        if not isinstance(node.ctx, ast.Load):
            return hidden or name.startswith(REPLACED_MODULES)
        return name == "sys.modules" or name in GIVES_A_MODULE or hidden and name.partition(".")[0] in RUN_MODULES

    def _used_once(self, name: str) -> bool:
        """Whether `name` is bound once and read once in the code, so what it holds goes to one place."""
        reads = sum(isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)
                    for node in self._nodes)
        return reads == 1 and self._counts.get(name) == 1

    def _asks_the_hook(self, line: ast.List | ast.Tuple) -> frozenset[str] | None:
        """The variables the hook's path is read from, where a command line (a list of words) asks the guard's hook:
        Python, then the hook as the deployment placed it, then a word of ASKS_THE_HOOK. The words
        after that are what is asked about. None for any other command line: one that does more than ask (`child
        add`, no command, a hook that was changed by hand)."""
        if len(line.elts) < 3 or any(isinstance(word, ast.Starred) for word in line.elts[:3]):
            return None
        program, hook, command = line.elts[:3]
        if self._held_word(command) not in ASKS_THE_HOOK or self._dotted(program) != "sys.executable" \
                and not _is_an_interpreter(self._held_word(program)):
            return None
        return self._hook_path(hook)

    def _as_written(self, node: ast.AST, seen: set[int], names: list[str]) -> None:
        """Add to `names` each string `node` stands for as it is: a string constant, a path made of one
        string constant (`Path("a")`), such a path with strings joined on by `/`, or what a name is
        given of those.

        The parts are read with a stack of this function's own, so that how long a chain of names or
        of `/` runs does not reach the depth of the program's; each node, and each name's values
        (however often the name is written), are read once. `seen` holds the nodes read and the
        lists of values read whole."""
        stack: list[tuple[Iterator[ast.AST], list[str], str | None, list[str]]] = []
        unread: dict[int, Iterator[ast.AST]] = {}   # a name's values not yet read, shared by its places

        def enter(part: ast.AST, into: list[str]) -> tuple[Iterator[ast.AST], list[str], str | None, list[str]] | None:
            """What follows `part` as the parts to read, where they add to, the string a `/` puts on
            what they gave, and where that goes; None when `part` was read or has no parts."""
            if id(part) in seen:
                return None
            seen.add(id(part))
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                into.append(part.value)
            elif (isinstance(part, ast.Call) and len(part.args) == 1 and not part.keywords
                  and self._dotted(part.func) in PATH_MAKERS):
                return iter([part.args[0]]), into, None, into
            elif (isinstance(part, ast.BinOp) and isinstance(part.op, ast.Div)
                  and isinstance(part.right, ast.Constant) and isinstance(part.right.value, str)):
                return iter([part.left]), [], part.right.value, into
            elif isinstance(part, ast.Name) and (values := self._values_at(part, part.id)) and id(values) not in seen:
                return read_whole(values), into, None, into
            return None

        def read_whole(values: list[ast.AST]) -> Iterator[ast.AST]:
            yield from unread.setdefault(id(values), iter(values))
            seen.add(id(values))

        if (frame := enter(node, names)) is not None:
            stack.append(frame)
        while stack:
            parts, into, suffix, outer = stack[-1]
            for part in parts:
                if (inner := enter(part, into)) is not None:
                    stack.append(inner)
                    break
            else:
                stack.pop()
                if suffix is not None:
                    outer += [f"{base.rstrip('/')}/{suffix}" for base in into]

    def _runs_command(self, call: ast.Call) -> bool:
        """Whether `call` runs a command, or is made by name and may (`exec`, `getattr(...)(...)`)."""
        name = self._dotted(call.func)
        if name and (RUNS_COMMAND.fullmatch(name) or RUNS_COMMAND_TOO.fullmatch(name) or name in DYNAMIC):
            return True
        return any(isinstance(inner, ast.Call) and self._dotted(inner.func) in DYNAMIC | {"__import__"}
                   for inner in ast.walk(call.func))

    def _environment_settings(self) -> str | None:
        """A variable of GIT_SKIP the code sets for the whole program (`os.environ["GIT_CONFIG_COUNT"] = "1"`,
        `os.putenv`, `os.environ.update(...)` / `setdefault`), or None."""
        for node in self._nodes:
            keys: list[ast.AST] = []
            if isinstance(node, (ast.Assign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                keys += [t.slice for t in targets
                         if isinstance(t, ast.Subscript) and self._dotted(t.value) == "os.environ"]
            elif isinstance(node, ast.Call):
                name = self._dotted(node.func)
                if name == "os.putenv" and node.args:
                    keys.append(node.args[0])
                elif name in ("os.environ.update", "os.environ.setdefault"):
                    keys += [*node.args[:1], *(ast.Constant(k.arg) for k in node.keywords if k.arg)]
            strings: list[str] = []
            for key in keys:
                self._all_strings(key, set(), strings)
            if found := next((m.group(0) for text in strings if (m := GIT_SKIP.search(text))), None):
                return found
        return None

    def _all_strings(self, node: ast.AST, seen: set[int], strings: list[str]) -> None:
        """Every string constant `node` holds, and those written out in the values its names and the attributes a
        class gives were given (_written_out): a name given a call or a name is not followed, so a large module's
        other constants under the same name stay out."""
        if id(node) in seen:
            return
        seen.add(id(node))
        for inner in ast.walk(node):
            if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                strings.append(inner.value)
            elif isinstance(inner, (ast.Name, ast.Attribute)):
                values = self._values.get(inner.id, []) if isinstance(inner, ast.Name) else self._given_by_a_class(inner)
                for value in values:
                    for part in _written_out(value):
                        self._all_strings(part, seen, strings)

    def _lines_of_a_file(self, name: str, call: ast.Call) -> list[str]:
        """The command lines of a call that runs a file by its path, or the text it read from one: Python runs it."""
        if not call.args:
            return []
        files = [self._path(call.args[0])] if name == "runpy.run_path" else self._files_read_into(call.args[0])
        return [shlex.join(["python3", file]) for file in files if file]

    def _settings(self, call: ast.Call) -> list[str]:
        """The variables an `env=` mapping of `call` sets, as a shell line writes them before a command."""
        env = next((k.value for k in call.keywords if k.arg == "env"), None)
        pairs = zip(env.keys, env.values) if isinstance(env, ast.Dict) else ()
        return [shlex.quote(f"{self._word(key)}={self._word(value)}") for key, value in pairs if key is not None]

    @functools.cached_property
    def _given_pythonpath(self) -> list[str]:
        """`PYTHONPATH=…` for every value the code spells for it: under that key of a mapping, by a subscript or a
        keyword of that name, or by `os.putenv` or `setdefault`, also what is added to it (`+=`). Which child is handed
        which is not followed, so every line the code runs is read with all of them."""
        values: list[ast.AST] = []
        for node in self._nodes:
            if isinstance(node, ast.Dict):
                values += [value for key, value in zip(node.keys, node.values)
                           if key is not None and self._word(key) == "PYTHONPATH"]
            elif isinstance(node, (ast.Assign, ast.AugAssign)):
                values += [node.value for target in getattr(node, "targets", None) or [node.target]
                           if isinstance(target, ast.Subscript) and self._word(target.slice) == "PYTHONPATH"]
            elif isinstance(node, ast.Call):
                values += [keyword.value for keyword in node.keywords if keyword.arg == "PYTHONPATH"]
                sets = self._dotted(node.func) == "os.putenv" \
                    or isinstance(node.func, ast.Attribute) and node.func.attr == "setdefault"
                if sets and len(node.args) == 2 and self._word(node.args[0]) == "PYTHONPATH":
                    values.append(node.args[1])
        words = dict.fromkeys(map(self._path_list, values))
        return [shlex.quote(f"PYTHONPATH={word}") for word in words if word != "_"]

    def _path_list(self, node: ast.AST) -> str:
        """A list of folders as far as the code spells it: the parts that `+`, an f-string or `.join` of a written list
        (also through `filter`) put together, each one the code does not spell as `_`, so that the folders beside it are
        still read."""
        parts, found = [node], []
        while parts and len(parts) + len(found) <= JOINED_PIECES:
            part = self._value(parts.pop())
            if isinstance(part, ast.BinOp) and isinstance(part.op, ast.Add):
                parts += [part.right, part.left]
            elif isinstance(part, ast.JoinedStr):
                parts += reversed(part.values)
            elif isinstance(part, ast.FormattedValue):
                parts.append(part.value)
            elif (joined := self._joined_list(part)) is not None:
                parts += [piece for each in reversed(joined[1]) for piece in (each, joined[0])][:-1]
            else:
                spelled = os.pathsep if self._dotted(part) == "os.pathsep" else self._spelled_folder(part, whole=True)
                found.append("_" if spelled is None else spelled)
        return "".join(found)

    def _joined_list(self, node: ast.AST) -> tuple[ast.expr, list[ast.expr]] | None:
        """The separator and the elements of `<separator>.join(<a list the code writes out>)`, else None."""
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join"
                and len(node.args) == 1):
            return None
        listed = self._value(node.args[0])
        if isinstance(listed, ast.Call) and self._dotted(listed.func) == "filter" and len(listed.args) == 2:
            listed = self._value(listed.args[1])
        return (node.func.value, listed.elts) if isinstance(listed, (ast.List, ast.Tuple)) else None

    def _lines_run(self, name: str, call: ast.Call) -> list[str]:
        """The command lines a call that runs a command (RUNS_COMMAND) runs."""
        settings = self._settings(call)
        return [" ".join([*settings, words]) for each in self._taken_whole(call)
                if (words := self._command_words(name, each)) is not None]

    def _puts(self, name: str | None, call: ast.Call) -> list[tuple[tuple[str, ...], str | None, str | None]]:
        """(the command that does the same, the source, the destination) for what `call` puts under another name."""
        given = {keyword.arg: keyword.value for keyword in call.keywords}
        if name in _COPYING_CALLS:
            ends = [*call.args[:2], *(given[key] for key in ("src", "dst") if key in given)]
            if len(ends) < 2:
                return []
            source, target = self._path(ends[0]), self._path(ends[1])
            if name == "shutil.copytree" and source:
                source = posixpath.join(source, ".")        # what is in the folder, not the folder
            return [(_COPYING_CALLS[name], source, target)]
        if name == "shutil.copyfileobj" and len(call.args) >= 2:
            return [(("cp",), self._opened(call.args[0]), self._opened(call.args[1]))]
        if name is not None or not isinstance(call.func, ast.Attribute):
            return []
        method, receiver = call.func.attr, call.func.value
        if method in _PATH_WRITES and call.args:
            return [(("cp",), source, self._path(receiver)) for source in self._files_read_into(call.args[0])]
        if len(call.args) != 1:     # `text.replace(old, new)` takes two; a path's methods here take one
            return []
        other = call.args[0]
        if method in _FILE_WRITES:
            return [(("cp",), source, self._opened(receiver)) for source in self._files_read_into(other)]
        if method in ("rename", "replace"):
            return [(("mv",), self._path(receiver), self._path(other))]
        if method in ("symlink_to", "hardlink_to"):
            return [(("ln", "-s") if method == "symlink_to" else ("ln",), self._path(other), self._path(receiver))]
        return []

    def _opened(self, node: ast.expr) -> str | None:
        """The path of the file `node` is open on: an `open` call or a path's `.open()`, or a name given one."""
        node = self._value(node)
        if not isinstance(node, ast.Call):
            return None
        name = self._dotted(node.func)
        if name in _OPENERS and node.args:
            return self._path(node.args[0])
        if name is None and isinstance(node.func, ast.Attribute) and node.func.attr == "open":
            return self._path(node.func.value)
        return None

    def _files_read_into(self, node: ast.expr) -> list[str]:
        """The files whose content `node` may hold, through the values its names were given (_given_last)."""
        found: list[str | None] = []
        pending, seen = [node], set()
        while pending:
            for part in ast.walk(pending.pop()):
                if isinstance(part, ast.Name) and id(part) not in seen:
                    seen.add(id(part))
                    for value in self._given_last(part):
                        if id(value) not in seen:
                            seen.add(id(value))
                            pending.append(value)
                elif isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute):
                    if part.func.attr in _PATH_READS:
                        found.append(self._path(part.func.value))
                    elif part.func.attr in _FILE_READS:
                        found.append(self._opened(part.func.value))
        return [path for path in dict.fromkeys(found) if path]

    def _command_words(self, name: str, call: ast.Call) -> str | None:
        """The command line `call` runs, as a shell reads it, or None when it cannot be told."""
        method = name.rsplit(".", 1)[-1]
        args = list(call.args)
        given = next((k.value for k in call.keywords if k.arg == "args"), None)
        if name.startswith("subprocess."):
            line = args[0] if args else given
        elif method.startswith(("exec", "spawn", "posix_spawn")):
            skip = 2 if method.startswith("spawn") else 1
            if method.endswith(("v", "vp", "ve", "vpe")) or method.startswith("posix_spawn"):
                line = args[skip] if len(args) > skip else None
            else:
                line = ast.List(elts=args[skip:], ctx=ast.Load())
        else:
            line = args[0] if args else None
        line = self._split_string(self._value(line))
        if isinstance(line, (ast.List, ast.Tuple)):
            return " ".join(map(shlex.quote, self._list_words(line)))
        if isinstance(line, ast.Constant) and isinstance(line.value, str):
            return line.value
        return self._line_of_this_python(line)

    def _list_words(self, line: ast.List | ast.Tuple) -> list[str]:
        """The words of a command handed as a list, as a shell reads them: the program that is the interpreter the
        code runs under is `python3`, and the code of a shell stands with the words it is handed in place."""
        if not line.elts:
            return []
        words = ["python3" if self._is_this_python(line.elts[0]) else self._word(line.elts[0]),
                 *map(self._word, line.elts[1:])]
        if handed := self._words_handed_to_shell(line):
            words[2] = _with_handed(words[2], handed)
        return words

    def _is_this_python(self, node: ast.expr) -> bool:
        """Whether `node` names the interpreter the code runs under: `sys.executable`, or `shutil.which` of a Python."""
        node = self._value(node)
        if isinstance(node, ast.Call):
            return self._dotted(node.func) == "shutil.which" and len(node.args) == 1 and not node.keywords \
                and PYTHON_PROGRAM.fullmatch(self._word(node.args[0])) is not None
        return self._dotted(node) == "sys.executable"

    def _line_of_this_python(self, line: ast.AST | None) -> str | None:
        """`python3 …` for a command line written as `sys.executable + " …"` or `f"{sys.executable} …"` with the rest
        spelled there; else None."""
        if isinstance(line, ast.JoinedStr) and line.values and isinstance(line.values[0], ast.FormattedValue) \
                and line.values[0].conversion == -1 and line.values[0].format_spec is None:
            program, rest = line.values[0].value, line.values[1:]
        elif isinstance(line, ast.BinOp) and isinstance(line.op, ast.Add):
            program, rest = line.left, [line.right]
        else:
            return None
        spelled = [part.value for part in rest if isinstance(part, ast.Constant) and isinstance(part.value, str)]
        if len(spelled) != len(rest) or not self._is_this_python(program):
            return None
        arguments = "".join(spelled)
        return "python3" + arguments if arguments[:1].isspace() else None

    def _words_handed_to_shell(self, line: ast.List | ast.Tuple) -> list[str]:
        """The words a shell's code is handed as `$1` on (`["bash", "-c", code, name, word, …]`), where the code and
        every word are strings the program holds; else none."""
        if len(line.elts) < 5 or posixpath.basename(self._word(line.elts[0])) not in SHELL_PROGRAMS \
                or not SHELL_CODE_OPTION.fullmatch(self._word(line.elts[1])) or self._word(line.elts[2]) == "_":
            return []
        words = []
        for node in line.elts[4:]:
            value = self._value(node)
            if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
                return []
            words.append(value.value)
        return words
