"""What a name or an expression of the code holds: the part of code_writes.python's reader that follows values."""

from __future__ import annotations

import ast
import functools
import path_values
import posixpath
import shlex

from calls import run_values
from code_writes.file_text import READ_IN_METHODS
from collections.abc import Callable, Iterator
from syntax_trees import shape_number, walked, walked_of
from code_writes.python_tables import (
    GROWS, JOINED_PIECES, PATH_MAKERS, PURE_FUNCTIONS, PURE_METHODS, READ_IN_CALLS, READ_IN_VALUES, SHOWN_SOURCE_LENGTH,
    _LISTING_METHODS, _SAME_PATH, _SPELLING_CALLS, _TESTS)
from code_writes.python_tree import (
    PLAIN_IMPORTS, _aliases, _binding_counts, _canonical, _data_attribute, _given_once, _held_alone, _held_by_module,
    _lines_of, _path_source, _pure, _rebound_names, _string_annotations)


class _Values:
    """What a name or an expression of the code holds: the part of code_writes.python's reader that follows values."""

    def _given_to_parameters(self, call: ast.Call, target: ast.AST) -> Iterator[tuple[ast.expr, str]]:
        """(a value, the parameter's name) for each parameter `target` names that gets a value no call is bound to:
        its default where a call leaves it out or none is seen (`def drop(p=root / "state")` called as `drop()`), and
        what the calls of a lambda held by a name hand it (`drop = lambda p: shutil.rmtree(p)`). `call` is the
        removal, which tells the functions it stands in."""
        names = {inner.id for inner in walked(target) if isinstance(inner, ast.Name)}
        for function in walked_of(self._tree, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda):
            positional = [*function.args.posonlyargs, *function.args.args]
            if names.isdisjoint(each.arg for each in [*positional, *function.args.kwonlyargs]) \
                    or not any(inner is call for inner in walked(function)):
                continue
            if isinstance(function, ast.Lambda):
                held = {each.id for node in walked_of(self._tree, ast.Assign) if node.value is function
                        for each in node.targets if isinstance(each, ast.Name)}
            else:
                held = {function.name}
            made = [each for each in self._calls if isinstance(each.func, ast.Name) and each.func.id in held]
            defaulted = [*zip(reversed(positional), reversed(function.args.defaults)),
                         *zip(function.args.kwonlyargs, function.args.kw_defaults)]
            for parameter, value in defaulted:
                at = positional.index(parameter) if parameter in positional else None
                bound = made and all(any(k.arg == parameter.arg for k in each.keywords)
                                     or at is not None and len(each.args) > at for each in made)
                if value is not None and parameter.arg in names and not bound:
                    yield value, parameter.arg
            if not isinstance(function, ast.Lambda):
                continue
            for each in made:
                yield from ((value, parameter.arg) for parameter, value in zip(positional, each.args)
                            if parameter.arg in names)
                yield from ((keyword.value, keyword.arg) for keyword in each.keywords if keyword.arg in names)

    def _reads_in(self, node: ast.AST, active: frozenset[str]) -> bool:
        """Whether `node`, or a value one of its names was given, takes in a value as the program runs
        (`input`, a read of the environment, of standard input, of a file). A name being read (one of
        `active`, or one met before) is not read again: what it is given is read once, where it is
        first met, so a name that is given itself, or a long chain of names, ends. The parts are read
        with a stack of this function's own, so that how long a chain of names runs does not reach the
        depth of the program's."""
        pending: list[ast.AST] = [node]
        read: set[int] = set()              # the nodes whose parts were read
        names_read = set(active)            # the names whose values were taken up
        while pending:
            root = pending.pop()
            if id(root) in read:
                continue
            read.add(id(root))
            for part in walked(root):
                if isinstance(part, ast.Name):
                    if part.id == "input":
                        return True
                    if part.id not in names_read:
                        names_read.add(part.id)
                        pending.extend(self._values.get(part.id, ()))
                elif isinstance(part, ast.Attribute) and (part.attr in READ_IN_METHODS
                                                          or self._dotted(part) in READ_IN_VALUES | READ_IN_CALLS):
                    return True
        return False

    def _held(self, node: ast.AST, active: frozenset[str]) -> bool:
        """Whether `node` is made of what the code holds: constants, names it gives a held value,
        and calls it knows. `sys.argv`, a call it does not know and a name nothing gives are not.

        It holds when every part `node` is made of, through the values of its names, is held; a name an
        import binds too holds only when what the import gives does (`from sys import argv` does not). A name
        being read (one of `active`, or one met before) holds as it stands: what it is given is read
        once, where it is first met, so a name that is given itself, or a long chain of names, ends.
        The parts are read with a stack of this function's own, so that how long an expression or a
        chain of names runs does not reach the depth of the program's; each node is read once. Where `node` is held,
        so is every sum and call read on the way (what they are made of was read too), and _is_held is told, so that
        a sum of thousands of terms asked level by level is not read as many times over."""
        put_together: list[ast.AST] = []    # the sums and calls read
        pending: list[ast.AST] = [node]
        read: set[int] = set()              # the nodes read
        names_read = set(active)            # the names whose values were taken up
        while pending:
            part = pending.pop()
            if id(part) in read:
                continue
            read.add(id(part))
            if isinstance(part, (ast.BinOp, ast.Call)):
                put_together.append(part)
            if isinstance(part, ast.Constant):
                continue
            if isinstance(part, ast.Name):
                if part.id in names_read:
                    continue
                names_read.add(part.id)
                if values := self._values.get(part.id):
                    if part.id in self._modules and not _held_by_module(_canonical(self._modules[part.id])):
                        return False
                    pending.extend(values)
                elif not (part.id in self._functions or (self._dotted(part) or "") in PURE_FUNCTIONS):
                    return False
            elif isinstance(part, ast.Attribute):
                name = self._dotted(part)
                if name is not None:
                    if not _held_by_module(name):
                        return False
                elif _data_attribute(part.attr):
                    pending.append(part.value)
                else:
                    return False
            elif isinstance(part, ast.Call):
                if not self._known(part):
                    return False
                receiver = part.func.value if isinstance(part.func, ast.Attribute) \
                    and self._dotted(part.func) is None else None
                pending.extend([*part.args, *(k.value for k in part.keywords),
                                *([receiver] if receiver is not None else [])])
            else:
                pending.extend(child.value if isinstance(child, ast.keyword) else child
                               for child in ast.iter_child_nodes(part)
                               if isinstance(child, (ast.expr, ast.keyword, ast.comprehension)))
        if not active:
            self._held_nodes.update(dict.fromkeys(put_together, True))
        return True

    def _source(self, node: ast.AST) -> str:
        """The node's source on one line, cut to a length a refusal line can show."""
        text = " ".join((ast.get_source_segment(self._code, node) or ast.dump(node)).split())
        return text if len(text) <= SHOWN_SOURCE_LENGTH else text[:SHOWN_SOURCE_LENGTH - 3] + "..."

    def _read_bindings(self) -> None:
        bound = walked_of(self._tree, ast.Name, ast.arg, ast.Global, ast.Nonlocal, ast.ExceptHandler, ast.MatchAs, ast.MatchStar,
                        ast.MatchMapping, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Import, ast.ImportFrom)
        self._rebound = _rebound_names(bound)
        self._counts = _binding_counts(bound)
        self._aliases = _aliases(walked_of(self._tree, ast.Assign), self._counts)
        self._given_once = _given_once(walked_of(self._tree, ast.Assign, ast.AnnAssign), self._counts)
        for node in walked_of(self._tree, ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
                              ast.Assign, ast.AugAssign, ast.AnnAssign, ast.NamedExpr, ast.For, ast.AsyncFor,
                              ast.comprehension, ast.With, ast.AsyncWith, ast.Match):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    bound = alias.asname or alias.name.split(".")[0]
                    self._modules[bound] = alias.name if alias.asname else bound
            elif isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    self._modules[alias.asname or alias.name] = f"{node.module}.{alias.name}"
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._functions[node.name] = node
            elif isinstance(node, ast.ClassDef):
                self._classes[node.name] = node
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    self._bind(target, node.value)
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)) and node.value is not None:
                self._bind(node.target, node.value)
            elif isinstance(node, ast.NamedExpr):
                self._bind(node.target, node.value)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                self._bind(node.target, node.iter)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    if item.optional_vars is not None:
                        self._bind(item.optional_vars, item.context_expr)
            elif isinstance(node, ast.Match):
                # `case str() as path`, `[*rest]`, `{**rest}` bind a part of what is matched: the whole of it is
                # read as their value, as a loop's target is read as what it walks
                for case in node.cases:
                    for pattern in walked(case.pattern):
                        name = pattern.name if isinstance(pattern, (ast.MatchAs, ast.MatchStar)) \
                            else pattern.rest if isinstance(pattern, ast.MatchMapping) else None
                        if name:
                            self._bind(ast.copy_location(ast.Name(id=name, ctx=ast.Store()), pattern), node.subject)
        calls = self._calls
        for node in calls:
            if (function := self._function(node.func)) is not None:
                self._bind_parameters(function, node)
            elif isinstance(node.func, ast.Attribute) and node.func.attr in GROWS:
                for arg in [*node.args, *(k.value for k in node.keywords)]:
                    self._bind(node.func.value, arg)
        self._splatted = any(isinstance(arg, ast.Starred) for node in calls for arg in node.args) \
            or any(keyword.arg is None for node in calls for keyword in node.keywords)
        # A function a call hands to another may call it in turn, so each call of a name that stands for
        # functions binds their parameters; the arguments of one call can give another name its functions.
        bound: set[tuple[int, int]] = set()
        while True:
            grown = False
            for node in calls:
                for function in self._handed_functions(node.func):
                    if (id(node), id(function)) not in bound:
                        bound.add((id(node), id(function)))
                        self._bind_parameters(function, node)
                        grown = True
            if not grown:
                break
        self._bound = True

    def _bind(self, target: ast.AST, value: ast.AST) -> None:
        if isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                self._bind(element, value)
        elif isinstance(target, ast.Starred):
            self._bind(target.value, value)
        elif isinstance(target, ast.Subscript):
            self._bind(target.value, value)
        elif (key := self._key(target)) is not None:
            self._values.setdefault(key, []).append(value)
            self._assigned.setdefault(key, []).append((target, value))

    def _bind_parameters(self, function: ast.FunctionDef | ast.AsyncFunctionDef, call: ast.Call) -> None:
        parameters = [*function.args.posonlyargs, *function.args.args]
        for parameter, arg in zip(parameters, call.args):
            self._values.setdefault(parameter.arg, []).append(arg)
        names = {p.arg for p in [*parameters, *function.args.kwonlyargs]}
        for keyword in call.keywords:
            if keyword.arg in names:
                self._values.setdefault(keyword.arg, []).append(keyword.value)
        rest = [*([function.args.vararg] if function.args.vararg else []),
                *([function.args.kwarg] if function.args.kwarg else [])]
        for parameter in rest:
            for arg in [*call.args[len(parameters):], *(k.value for k in call.keywords if k.arg not in names)]:
                self._values.setdefault(parameter.arg, []).append(arg)

    def _function_at(self, node: ast.AST) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
        """The innermost function in whose body `node` stands, told by where it is written; None outside one."""
        line = getattr(node, "lineno", None)
        if line is None:
            return None
        if self._bodies is None:
            self._bodies = sorted((((each.body[0].lineno, each.body[0].col_offset), (each.end_lineno, each.end_col_offset),
                                    each) for each in walked_of(self._tree, ast.FunctionDef, ast.AsyncFunctionDef)),
                                  key=lambda b: b[0])
        at = (line, node.col_offset)
        if at not in self._standing:        # asked for each read of a name: each place is looked up once
            self._standing[at] = next((function for first, last, function in reversed(self._bodies)
                                       if first <= at < last), None)
        return self._standing[at]

    def _values_at(self, node: ast.AST, key: str) -> list[ast.AST] | None:
        """The values the name `key`, read at `node`, may hold: in a function that alone holds it, those given
        there, as Python finds the name; for a parameter whose every call is in sight, those _values_handed gives;
        elsewhere every value the code gives a name of that spelling."""
        values = self._values.get(key)
        if values is None or len(values) < 2 or (function := self._function_at(node)) is None:
            return values
        if (names := self._own_names.get(id(function))) is None:
            names = self._own_names[id(function)] = _held_alone(function)
        if key not in names:
            return self._values_handed(function, key) or values
        if (own := self._own_values.get((id(function), key))) is None:
            own = self._own_values[id(function), key] = [
                value for target, value in self._assigned.get(key, ()) if self._function_at(target) is function]
        return own or values

    def _values_handed(self, function: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> list[ast.AST]:
        """The values of the parameter `name` of `function`: what its calls hand it, and every value the code gives a
        name of that spelling other than by a call (an `append` in another function may be to the list handed here).
        What is left out is what calls hand to a parameter of that name of another function. None at all where
        `name` is no parameter of it, a lambda in it takes the same name, or a call of it may be out of sight (a
        default, or code that may reach the function other than by its name: _shows_every_call)."""
        if (own := self._own_values.get((id(function), name))) is None:
            takers = [function, *(each for each in walked(function) if isinstance(each, ast.Lambda))]
            taking = [each for each in takers if any(isinstance(arg, ast.arg) and arg.arg == name
                                                     for arg in walked(each.args))]
            handed = None
            if taking == [function] and self._shows_every_call:
                handed = self._handed_values.handed_to(function, name)
            own = self._own_values[id(function), name] = \
                [] if handed is None else [*handed, *(value for _, value in self._assigned.get(name, ()))]
        return own

    def _key(self, node: ast.AST) -> str | None:
        """`name` or `name.attr...` for a name and the attributes read off it, else None."""
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute) and (base := self._key(node.value)) is not None:
            return f"{base}.{node.attr}"
        return None

    def _handed_functions(self, node: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
        """The functions the code defines that a name stands for when it is a parameter every call hands one
        of them to (`def apply(function, argument): function(argument)` and `apply(put, x)`), directly or
        through another parameter, else none. With a call handed `*arguments` or `**options` the parameter
        may be given what no call shows."""
        if not isinstance(node, ast.Name) or self._splatted or node.id not in self._rebound \
                or node.id in self._functions or node.id in self._classes or self._dotted(node) is not None:
            return []
        if self._bound and node.id in self._handed:
            return self._handed[node.id]
        found = self._functions_given(node.id)
        if self._bound:
            self._handed[node.id] = found
        return found

    def _functions_given(self, name: str) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
        """The functions the values of `name` are, or none when one of them is not a function the code defines
        or a name that stands for such functions. The names are followed with a stack of this function's own,
        and a name met again adds none."""
        found: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
        met = {name}
        pending = [name]
        while pending:
            values = self._values.get(pending.pop(), [])
            if not values:
                return []
            for value in values:
                if not isinstance(value, ast.Name):
                    return []
                if (function := self._function(value)) is not None:
                    found.append(function)
                elif value.id not in met:
                    met.add(value.id)
                    pending.append(value.id)
        return list(dict.fromkeys(found))

    def _is_own_container(self, node: ast.expr) -> bool:
        """Whether `node` is a name the code gives only sets and lists it makes (`set(…)`, `{…}`, `[…]`, `list(…)`), so
        that what is taken out of it is an item and no file."""
        if not isinstance(node, ast.Name) or self._reaches_names or self._takes_all_names \
                or "builtins" in self._modules.values() or "__builtins__" in self._reads:
            return False
        made = 0
        for target, value in self._assigned.get(node.id, ()):
            above = self._parents[id(target)]
            if isinstance(above, ast.AugAssign) and above.target is target:
                made += 1       # `-=`, `|=`: the same container
            elif isinstance(above, (ast.Assign, ast.AnnAssign)):
                if not self._makes_a_container(value):
                    return False
                made += 1
        return made > 0 and made == self._counts.get(node.id)

    def _makes_a_container(self, node: ast.AST) -> bool:
        if isinstance(node, (ast.Set, ast.List, ast.SetComp, ast.ListComp)):
            return True
        return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("set", "list") \
            and node.func.id not in self._counts

    def _held_word(self, node: ast.expr) -> str:
        """The string `node` is: written there, or given alone to a name nothing else binds; else `_`."""
        if isinstance(node, ast.Name) and self._counts.get(node.id) == 1:
            node = next((given.value for given in self._nodes if isinstance(given, ast.Assign)
                         and any(isinstance(to, ast.Name) and to.id == node.id for to in given.targets)), node)
        return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else "_"

    @functools.cached_property
    def _plain(self) -> bool:
        """Whether nothing in the code can make a run of a list do other than the list spells: it reaches nothing
        it does not name (_names_all_it_reaches) and leaves the environment as it found it."""
        return self._names_all_it_reaches(PLAIN_IMPORTS) and not self._changes_environment

    def _handed_names(self, env: ast.expr) -> frozenset[str] | None:
        """The names an `env=` sets over `os.environ`; None where it is not that with names written beside it."""
        if self._dotted(env) == "os.environ":
            return frozenset()
        if not isinstance(env, ast.Dict) or None not in env.keys \
                or any(key is None and self._dotted(value) != "os.environ" for key, value in zip(env.keys, env.values)):
            return None
        names = frozenset(self._held_word(key) for key in env.keys if key is not None)
        return None if "_" in names else names

    def _given_by_a_class(self, node: ast.Attribute) -> list[ast.AST]:
        """What a class of the code gives the attribute `node` reads, in its body or to `self.<name>`; none where it
        reads an imported module's."""
        root = node.value
        while isinstance(root, ast.Attribute):
            root = root.value
        if not self._classes or isinstance(root, ast.Name) and root.id in self._modules:
            return []
        if self._class_gives is None:
            self._class_gives = {}
            for each in walked_of(self._tree, ast.ClassDef):
                for name, value in run_values.class_gives(each):
                    self._class_gives.setdefault(name, []).append(value)
        return [*self._class_gives.get(node.attr, ()), *self._values.get(f"self.{node.attr}", ())]

    def _given_last(self, name: ast.Name) -> list[ast.AST]:
        """The values `name` may hold where it stands, as far as the order of the text tells: the last one given
        before it, and those before that while each only adds to what was there (`s = s.replace(a, b)`, `s += t`).
        A name used again for another file holds the other file from there on. All its values where none is given
        before it."""
        values = ((key := self._key(name)) and self._values_at(name, key)) or []

        def place(node: ast.AST) -> tuple[int, int]:
            return getattr(node, "lineno", 0), getattr(node, "col_offset", 0)

        before = sorted((value for value in values if place(value) < place(name)), key=place)
        if not before:
            return values
        added = {id(node.value) for node in walked_of(self._tree, ast.AugAssign)}
        given: list[ast.AST] = []
        for value in reversed(before):
            given.append(value)
            if id(value) not in added \
                    and not any(isinstance(part, ast.Name) and part.id == name.id for part in walked(value)):
                break
        return given

    def _split_string(self, node: ast.AST | None) -> ast.AST | None:
        """The list `"a b".split()`, `"a b".split(" ")` or `shlex.split("a b")` makes of a string the program holds,
        else `node`."""
        if not isinstance(node, ast.Call):
            return node
        by_shell = self._dotted(node.func) == "shlex.split" and len(node.args) == 1 and not node.keywords
        at = None       # what `str.split` cuts at
        if by_shell:
            text = self._value(node.args[0])
        elif isinstance(node.func, ast.Attribute) and node.func.attr == "split" and len(node.args) <= 1 \
                and [keyword.arg for keyword in node.keywords] in ([], ["sep"]):
            text = self._value(node.func.value)
            for given in [*node.args, *(keyword.value for keyword in node.keywords)]:
                at = self._value(given)
                if not (isinstance(at, ast.Constant) and (at.value is None or isinstance(at.value, str))):
                    return node
                at = at.value
        else:
            return node
        if not (isinstance(text, ast.Constant) and isinstance(text.value, str)):
            return node
        try:
            words = shlex.split(text.value) if by_shell else text.value.split(at)
        except ValueError:
            return node
        return ast.List(elts=[ast.Constant(word) for word in words], ctx=ast.Load())

    def _value(self, node: ast.AST | None) -> ast.AST | None:
        """`node`, or the one value a name standing for it was given."""
        seen: set[str] = set()
        while isinstance(node, ast.Name) and node.id not in seen and len(self._values.get(node.id, [])) == 1:
            seen.add(node.id)
            node = self._values[node.id][0]
        return node

    def _word(self, node: ast.AST) -> str:
        """The word `node` stands for when it is a string the code holds, else `_`."""
        node = self._value(node)
        return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else "_"

    def _known_strings(self, node: ast.AST, seen: set[int], names: list[str]) -> None:
        """Add to `names` every string constant `node` is made of, through the values its names were
        given, containers, operators and the calls known to only turn values into others. A call this
        module does not know places what it is handed itself, so its arguments are left out. A value
        put together (`a / "b"`, `os.path.join(a, "b")`) from something the code does not hold
        (`Path(__file__).parent`) is a path under that something: its strings are pieces, not names.

        The parts are read with a stack of its own, so that how deep the code nests, or how long a
        chain of names runs, does not reach the depth of the program's; each node, each value of a name
        (however often the name is written) and each shape of a put-together value (_is_held) is read once.
        `seen` holds the nodes read and the lists of values read whole."""
        stack: list[Iterator[ast.AST]] = []
        unread: dict[int, Iterator[ast.AST]] = {}   # a name's values not yet read, shared by its places
        def enter(part: ast.AST) -> Iterator[ast.AST] | None:
            """The parts `part` is made of that are read next, or None when it has none or was read."""
            if id(part) in seen:
                return None
            seen.add(id(part))
            if isinstance(part, (ast.BinOp, ast.Call)) and not self._is_held(part):
                return None
            if (path := self._joined(part)) is not None:
                names.append(path)
                return None
            if isinstance(part, ast.Constant):
                if isinstance(part.value, str):
                    names.append(part.value)
                return None
            if isinstance(part, ast.Name):
                return given(part)
            if isinstance(part, ast.Call):
                name = self._dotted(part.func)
                if name is None and isinstance(part.func, ast.Attribute) and part.func.attr in PURE_METHODS \
                        and self._pure_method(part.func.attr):
                    if part.args and part.args[0] in self._tested_for:
                        return iter([part.func.value])
                    # what `with_suffix` is handed is the end of a name, never a file of its own
                    return iter([part.func.value]) if part.func.attr == "with_suffix" else handed(part, part.func.value)
                if name is None or name in self._functions or not (name in PATH_MAKERS or _pure(name)):
                    return None
                return handed(part)
            return iter(list(ast.iter_child_nodes(part)))

        def given(name: ast.Name) -> Iterator[ast.AST] | None:
            values = self._values_at(name, name.id)
            if not values or id(values) in seen:
                return None
            return read_whole(values)

        def read_whole(values: list[ast.AST]) -> Iterator[ast.AST]:
            yield from unread.setdefault(id(values), iter(values))
            seen.add(id(values))

        def handed(call: ast.Call, receiver: ast.AST | None = None) -> Iterator[ast.AST]:
            if receiver is not None:
                yield receiver
            yield from (*call.args, *(k.value for k in call.keywords))

        if (parts := enter(node)) is not None:
            stack.append(parts)
        while stack:
            for part in stack[-1]:
                if (inner := enter(part)) is not None:
                    stack.append(inner)
                    break
            else:
                stack.pop()

    def _is_held(self, node: ast.AST) -> bool:
        """_held, asked once for each node and each shape however many targets reach it."""
        if (answer := self._held_nodes.get(node)) is None:
            shape = shape_number(node, self._shape_numbers, self._shapes)
            if (answer := self._held_shapes.get(shape)) is None:
                answer = self._held_shapes[shape] = self._held(node, frozenset())
            self._held_nodes[node] = answer
        return answer

    @functools.cached_property
    def _tested_for(self) -> frozenset[ast.AST]:
        """The first arguments of `startswith` and `endswith` that are a string, or a tuple of strings, written out: the
        value is asked whether it begins or ends so, and no path is made of them. None where the code gives either
        name a meaning of its own: a function, a name of a class's body or an attribute put on a value."""
        put_on = (node.attr for node in walked_of(self._tree, ast.Attribute) if isinstance(node.ctx, ast.Store))
        if not _TESTS.isdisjoint(self._counts) or not _TESTS.isdisjoint(put_on):
            return frozenset()
        found: list[ast.AST] = []
        for call in self._calls:
            if isinstance(call.func, ast.Attribute) and call.func.attr in _TESTS and call.args \
                    and self._dotted(call.func) is None:
                tested = call.args[0]
                words = tested.elts if isinstance(tested, ast.Tuple) else [tested]
                if all(isinstance(word, ast.Constant) and isinstance(word.value, (str, bytes)) for word in words):
                    found.append(tested)
        return frozenset(found)

    @functools.cached_property
    def _code_without_tests(self) -> str:
        """The code with each string of _tested_for written as an empty one, padded to the length it had, so that every
        node stands where the tree says. A string over more than one line stays as it is."""
        words = [word for tested in self._tested_for
                 for word in (tested.elts if isinstance(tested, ast.Tuple) else [tested])
                 if word.lineno == word.end_lineno]
        if not words:
            return self._code
        lines = _lines_of(self._code)
        for word in words:
            line = lines[word.lineno - 1].encode()
            blank = b'""'.ljust(word.end_col_offset - word.col_offset)
            lines[word.lineno - 1] = (line[:word.col_offset] + blank + line[word.end_col_offset:]).decode()
        return "".join(lines)

    def _joined(self, node: ast.AST, *, whole: bool = False) -> str | None:
        """The one path `node` puts together of names and strings where the code leaves no doubt of it
        (`ROOT / "config/x"` with `ROOT = Path.home() / "platform"` is `~/platform/config/x`): each name in it is
        given once, by a plain assignment, and each call only joins or spells a path. What such a path goes through on
        the way (`ROOT`) is then nothing the code writes. None for anything else (a name given twice, a parameter, a
        loop's name, a choice between two values, a value the program takes in), and for a node that puts no name
        together."""
        if not isinstance(node, (ast.BinOp, ast.JoinedStr, ast.Call)):
            return None
        pieces = 0
        named = False

        def text(part: ast.AST) -> str | None:
            nonlocal pieces, named
            pieces += 1
            if pieces > JOINED_PIECES:
                return None
            if isinstance(part, ast.Constant):
                return part.value if isinstance(part.value, str) else None
            if isinstance(part, ast.Name):
                named = True
                given = self._given_once.get(part.id)
                return None if given is None else text(given)
            if isinstance(part, ast.BinOp) and isinstance(part.op, (ast.Add, ast.Div)):
                if (left := text(part.left)) is None or (right := text(part.right)) is None:
                    return None
                return left + right if isinstance(part.op, ast.Add) else posixpath.join(left, right)
            if isinstance(part, ast.JoinedStr):
                return together(part.values, "".join)
            if isinstance(part, ast.FormattedValue):
                return text(part.value) if part.conversion == -1 and part.format_spec is None else None
            if not isinstance(part, ast.Call) or part.keywords:
                return None
            name = self._dotted(part.func)
            if name is None:
                if not isinstance(part.func, ast.Attribute):
                    return None
                if part.func.attr == "joinpath":
                    return together([part.func.value, *part.args], lambda found: posixpath.join(*found))
                return text(part.func.value) if part.func.attr in _SAME_PATH and not part.args else None
            if name in self._functions:      # a function the code defines under the name may give anything
                return None
            if name == "pathlib.Path.home" and not part.args:
                return "~"
            if name in _SPELLING_CALLS and len(part.args) == 1:
                return text(part.args[0])
            if (name in PATH_MAKERS or name == "posixpath.join") and part.args:
                return together(part.args, lambda found: posixpath.join(*found))
            return None

        def together(parts: list[ast.expr], join: Callable[[list[str]], str]) -> str | None:
            found: list[str] = []
            for each in parts:
                if (piece := text(each)) is None:
                    return None
                found.append(piece)
            return join(found)

        path = text(node)
        return path if named or whole else None

    @functools.cached_property
    def _handed_on_names(self) -> set[str]:
        """The names of functions and methods the code names other than to call them (`map(wipe, places)`)."""
        return {node.id if isinstance(node, ast.Name) else node.attr
                for node in walked_of(self._tree, ast.Name, ast.Attribute)
                if isinstance(node.ctx, ast.Load) and id(node) not in self._called}

    def _values_in_sight(self, node: ast.expr) -> list[ast.AST] | None:
        """The values of the name or attribute `node` where the code shows them all: none for a parameter of a
        function the code also hands on, which whoever takes it may call with anything."""
        if (key := self._key(node)) is None:
            return None
        function = self._function_at(node)
        if function is not None and function.name in self._handed_on_names \
                and any(isinstance(each, ast.arg) and each.arg == key for each in walked(function.args)):
            return None
        return self._values_at(node, key)

    def _is_listing(self, node: ast.AST, met: frozenset[int] = frozenset()) -> bool:
        """Whether `node` is a list of what is in a folder (`d.glob(p)`, sorted or sliced), so a part of it is still
        paths in the folder, where a part of a path's own text may be a folder above it."""
        if isinstance(node, (ast.Name, ast.Attribute)):
            values = (key := self._key(node)) and self._values_at(node, key)
            return bool(values) and id(values) not in met \
                and all(self._is_listing(value, met | {id(values)}) for value in values)
        if isinstance(node, ast.Subscript):
            return isinstance(node.slice, ast.Slice) and self._is_listing(node.value, met)
        if not isinstance(node, ast.Call):
            return False
        if isinstance(node.func, ast.Attribute) and node.func.attr in _LISTING_METHODS:
            return True
        return self._dotted(node.func) in path_values.SAME_ELEMENTS and bool(node.args) \
            and self._is_listing(node.args[0], met)

    def _sources(self, node: ast.AST, seen: set[int], parts: list[str], name: str | None = None, *,
                 joined: bool = False, folders: set[str] | None = None) -> None:
        """Add the source of `node`, and of every value its names were given, to `parts`. A value is
        given as `name = value`, so a reader of the parts still sees which name stands for it (`h =
        Path.home()` and `h / "a"`). A function the code defines, handed on without being called, adds
        its whole definition: what it is handed to may read its annotations and defaults or run its body
        (`typing.get_type_hints(f)`). With `joined`, for the targets of calls, a path put together that the code settles
        (_joined) is given as that one path, and what it was put together from is not followed; and a string that is
        only tested for (_tested_for) is left out of the source. With `folders`, `node` is itself what is removed or
        moved away: where it stays in folders the code holds, those folders are given and the names on the way are not,
        so removing what is under `root / "state" / "x"` is not removing `root`, and `folders` gets them.

        The parts are read with a stack of its own, so that how long a chain of names runs does not
        reach the depth of the program's; each node, each value of a name (however often the name is
        written) and each returned value of a function is read once. `seen` holds the nodes read, the
        lists of values read whole, the arguments of a function whose annotations were added and the
        body of one whose returned values were read."""
        # each entry is a node, the name it was given to, and for a target whether the folder holding it is taken
        # (None: the node is read as written)
        stack: list[Iterator[tuple[ast.AST, str | None, bool | None]]] = []
        read_as_target: set[tuple[int, bool]] = set()
        unread: dict[int, Iterator[tuple[ast.AST, str | None]]] = {}   # values not yet read, shared by the places
        lines: list[str] = []                                          # the code's lines, split on the first use

        def source_of(part: ast.AST) -> str | None:
            """`ast.get_source_segment` for the code split into lines once (it splits the whole code at
            each call)."""
            end_line, end_column = getattr(part, "end_lineno", None), getattr(part, "end_col_offset", None)
            if end_line is None or end_column is None:      # a folder the table gives, written nowhere in the code
                return repr(part.value) if isinstance(part, ast.Constant) else None
            if not lines:
                lines.extend(_lines_of(self._code_without_tests if joined else self._code))
            first, last = part.lineno - 1, end_line - 1
            if first == last:
                return lines[first].encode()[part.col_offset:end_column].decode()
            return (lines[first].encode()[part.col_offset:].decode() + "".join(lines[first + 1:last])
                    + lines[last].encode()[:end_column].decode())

        def add(source: str | None, label: str | None) -> None:
            if source:
                parts.append(f"{label} = {source}" if label else source)

        def enter(part: ast.AST, label: str | None, beside: bool | None,
                  ) -> Iterator[tuple[ast.AST, str | None, bool | None]] | None:
            """The parts that follow `part`, or None when `part` was read or is a path the code settles."""
            if id(part) in seen or (id(part), beside) in read_as_target:
                return None
            path = self._joined(part) if joined else None
            if beside is not None and not isinstance(part, ast.Constant):
                read_as_target.add((id(part), beside))
                if path is not None:
                    found = frozenset({path})
                elif (composed := self._folders()).goes_up:
                    return enter(part, label, None)
                else:
                    found = composed.of(part)
                if found is not None:
                    stays = sorted({posixpath.dirname(folder) or folder if beside else folder for folder in found})
                    folders.update(stays)
                    for folder in stays:
                        add(_path_source(folder), label)
                    return iter(())
                if (onward := self._stays_in(part, beside)) is not None:
                    add(source_of(part), label)
                    return iter(onward)
            seen.add(id(part))
            add(source_of(part) if path is None else _path_source(path), label)
            return ((inner, key, None) for inner, key in follow(part)) if path is None else None

        def follow(part: ast.AST) -> Iterator[tuple[ast.AST, str | None]]:
            for inner in walked(part):
                key = self._key(inner) if isinstance(inner, (ast.Name, ast.Attribute)) else None
                if key and (values := self._values_at(inner, key)) and id(values) not in seen:
                    if id(values) not in unread:
                        unread[id(values)] = iter([(value, key) for value in values])
                    yield from unread[id(values)]
                    seen.add(id(values))
                if id(inner) not in self._called and (function := self._function(inner)) is not None:
                    yield function, None
                    if id(function.args) not in seen:
                        seen.add(id(function.args))
                        parts.extend(_string_annotations(function))
                if (isinstance(inner, ast.Call) and (function := self._function(inner.func)) is not None
                        and id(function.body) not in seen):
                    if id(function.body) not in unread:
                        unread[id(function.body)] = iter([(sub.value, None) for sub in walked(function)
                                                          if isinstance(sub, ast.Return) and sub.value is not None])
                    yield from unread[id(function.body)]
                    seen.add(id(function.body))

        if (follows := enter(node, name, None if folders is None else False)) is not None:
            stack.append(follows)
        while stack:
            for part, label, beside in stack[-1]:
                if (follows := enter(part, label, beside)) is not None:
                    stack.append(follows)
                    break
            else:
                stack.pop()
