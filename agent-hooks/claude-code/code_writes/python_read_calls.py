"""Whether a call of the code only reads: a part of code_writes.python's reader."""

from __future__ import annotations

import ast
import functools

from code_writes import table_calls
from syntax_trees import walked_of
from code_writes.python_tables import (
    APPLIERS, BUILT_OF, DATA_LISTING_CALLS, DATA_LISTING_METHODS, ENTRY_FIELDS, ENTRY_GIVERS, EXCEPTION_CLASS, GROWS,
    MEMBER_LISTINGS, MODULE_VALUES, PATH_MAKERS, PATH_TRANSFERS, PLAIN_BASES, PURE_METHODS, RUNS_ON_MAKING, SAME_ENTRIES,
    WRAPPING_DECORATORS, _NAME_REACHERS, _PLAIN_METHOD_DECORATORS, _VALUE_BUILTINS, _local_writes, _opens,
    _receiver_writes)
from code_writes.python_tree import (
    _asks_if_true, _data_attribute, _given_in, _is_new, _is_number, _joins_text, _member_names, _part_of_module_value,
    _plain_targets, _pure, _self_name)


class _ReadCalls:
    """Whether a call of the code only reads: a part of code_writes.python's reader."""

    def _known(self, call: ast.Call) -> bool:
        """Whether `call` is one this module knows: pure, or writing only the files it names."""
        name = self._dotted(call.func)
        if name is None and isinstance(call.func, ast.Attribute):
            method = call.func.attr
            return method in _receiver_writes() or method == "open" or self._pure_method(method)
        return self._defined_call(call) or (name is not None and (
            name in _opens() or name in _local_writes() or name in self._functions or _pure(name)))

    def _hands_on_unknown(self) -> ast.AST | None:
        """The first part of the code that names, other than as the function of a call, something of an
        imported module that is not pure, a known value or a constant (`key=os.system`, `o = os`), an
        `open` (`functools.reduce(open, [path, "w"])` opens for writing), or a method that is neither
        pure nor data (`key=p.write_text`); None when there is none. An attribute of a value that goes no further
        than where it stands (_used_up) is read as data, unless it is a method that writes."""
        called: set[int] = set()
        inner: set[int] = set()
        for node in walked_of(self._tree, ast.Call, ast.Attribute):
            if isinstance(node, ast.Call):
                function = node.func
                while isinstance(function, ast.Attribute):
                    called.add(id(function))
                    function = function.value
                called.add(id(function))
            elif isinstance(node, ast.Attribute):
                inner.add(id(node.value))
        handed_nowhere = self._never_handed()
        data = self._data_fields()
        for node in walked_of(self._tree, ast.Name, ast.Attribute):
            if id(node) in called or id(node) in inner or id(node) in handed_nowhere \
                    or not isinstance(getattr(node, "ctx", None), ast.Load):
                continue
            if (isinstance(node, ast.Name) and node.id not in self._rebound
                    and (node.id in self._modules or node.id in _opens())):
                name = self._dotted(node)
            elif isinstance(node, ast.Attribute):
                name = self._dotted(node)
                if name is None:
                    if node.attr in _receiver_writes() or node.attr == "open" or self._transfers_path(node) or not (
                            self._pure_method(node.attr) or node.attr in data or _data_attribute(node.attr) or self._is_entry_field(node)
                            or self._used_up(node)):
                        return node
                    continue
            else:
                continue
            last = name.rpartition(".")[2]
            if not (_pure(name) or name in MODULE_VALUES or _part_of_module_value(name) or last.isupper()
                    or EXCEPTION_CLASS.fullmatch(last)):
                return node
        return None

    def _is_entry_field(self, node: ast.Attribute) -> bool:
        """Whether `node` is a field of data of an archive's entry: read off a name every binding of which gives it
        entries (`for entry in archive.infolist()[:6]`, `entry = archive.getinfo(name)`)."""
        if node.attr not in ENTRY_FIELDS or not isinstance(node.value, ast.Name):
            return False
        given = self._values.get(node.value.id, [])
        if not given or len(given) != self._counts.get(node.value.id):
            return False
        for value in given:
            while (part := isinstance(value, ast.Subscript) and isinstance(value.slice, ast.Slice)) \
                    or isinstance(value, ast.Call) and self._dotted(value.func) in SAME_ENTRIES and value.args:
                value = value.value if part else value.args[0]
            if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
                    and value.func.attr in ENTRY_GIVERS):
                return False
        return True

    def _never_handed(self) -> set[int]:
        """The nodes that name something without handing it to anything that could call it: a type annotation,
        and a decorator that only wraps (WRAPPING_DECORATORS)."""
        found: list[ast.AST] = []
        for node in walked_of(self._tree, ast.arg, ast.AnnAssign, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef):
            if isinstance(node, (ast.arg, ast.AnnAssign)) and node.annotation is not None:
                found.append(node.annotation)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found += [node.returns] if node.returns is not None else []
                found += [each for each in node.decorator_list if self._dotted(each) in WRAPPING_DECORATORS]
            elif isinstance(node, ast.ClassDef):
                found += [each for each in node.decorator_list if self._dotted(each) in WRAPPING_DECORATORS]
        return {id(each) for part in found for each in ast.walk(part)}

    def _used_up(self, node: ast.AST) -> bool:
        """Whether the value of `node` goes no further than where it stands: it is compared, asked whether it is true
        (the test of an `if`, a `while` or a comprehension, a `not`), written into an f-string,
        used as a subscript or handed by position to a builtin that only makes text or a number of it, or joined into a
        text written out (`", ".join(…)`), alone or as the element of a comprehension, or it stands in a sum with a
        number written there (`entry.flag_bits & 0x800`), where a function or a method is an error. What is taken out
        of it (by a subscript, a loop's name, an attribute or a method call on it), what an `and` or an `or` may
        give of it, and what a `*` gives (a list may be
        repeated by it), is followed to where that goes, and has to end the same way: handed to a call, given a name,
        returned or put into a list, it may be a method that is called later. The loop names a value of the answer yes
        was followed through are kept (_used_up_names), as many loops of one file give the same name."""
        pending = [node]
        walked_names: set[str] = set()      # the loop names whose reads were taken up
        while pending:
            part = pending.pop()
            while True:
                above = self._parents[id(part)]
                if isinstance(above, (ast.Compare, ast.FormattedValue, ast.Expr)) or _asks_if_true(above, part) \
                        or isinstance(above, ast.Subscript) and part is above.slice \
                        or isinstance(above, ast.Call) and part in above.args \
                        and (self._makes_a_value(above.func) or _joins_text(above.func)):
                    break
                by_number = isinstance(above, ast.BinOp) \
                    and _is_number(above.right if part is above.left else above.left)
                if by_number and not isinstance(above.op, ast.Mult):
                    break
                if by_number or isinstance(above, (ast.Subscript, ast.BoolOp)) \
                        or isinstance(above, (ast.GeneratorExp, ast.ListComp)) and part is above.elt \
                        and isinstance(joined := self._parents[id(above)], ast.Call) and _joins_text(joined.func):
                    part = above
                elif isinstance(above, ast.Attribute):
                    call = self._parents[id(above)]
                    part = call if isinstance(call, ast.Call) and call.func is above else above
                elif isinstance(above, (ast.For, ast.AsyncFor, ast.comprehension)) and part is above.iter:
                    names = _plain_targets(above.target)
                    if names is None or self._reaches_names:
                        return False
                    for name in names - walked_names - self._used_up_names:
                        walked_names.add(name)
                        pending.extend(self._reads.get(name, ()))
                    break
                else:
                    return False
        self._used_up_names |= walked_names
        return True

    def _makes_a_value(self, function: ast.expr) -> bool:
        """Whether `function` is a builtin of _VALUE_BUILTINS under its own name: the code binds the name nowhere,
        takes no `import *` and reaches no names by their spelling (`globals()["print"] = run`), which could bind it
        unseen, and does not reach the module of the builtins to put another under it."""
        return (isinstance(function, ast.Name) and function.id in _VALUE_BUILTINS and function.id not in self._counts
                and "builtins" not in self._modules.values() and "__builtins__" not in self._reads
                and not self._takes_all_names and not self._reaches_names)

    @functools.cached_property
    def _takes_all_names(self) -> bool:
        """Whether the code has a `from x import *`, which binds names the tree does not show."""
        return any(alias.name == "*" for node in walked_of(self._tree, ast.ImportFrom) for alias in node.names)

    @functools.cached_property
    def _parents(self) -> dict[int, ast.AST]:
        return {id(child): node for node in self._nodes for child in ast.iter_child_nodes(node)}

    @functools.cached_property
    def _reads(self) -> dict[str, list[ast.Name]]:
        """Every place the code reads each name."""
        reads: dict[str, list[ast.Name]] = {}
        for node in self._nodes:
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                reads.setdefault(node.id, []).append(node)
        return reads

    @functools.cached_property
    def _reaches_names(self) -> bool:
        """Whether the code may read or bind a name by its spelling (`locals()["step"]`), where neither shows."""
        return not _NAME_REACHERS.isdisjoint(self._reads)

    def _data_fields(self) -> set[str]:
        """The names the code's own classes declare as fields and define no method of: an attribute of that name
        is data."""
        fields: set[str] = set()
        methods: set[str] = set()
        for node in walked_of(self._tree, ast.ClassDef):
            for each in node.body:
                if isinstance(each, ast.AnnAssign) and isinstance(each.target, ast.Name):
                    fields.add(each.target.id)
                elif isinstance(each, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.add(each.name)
        return fields - methods

    def _plain_class(self, node: ast.AST) -> bool:
        """Whether `node` is a class the code defines whose making runs no code of its own: no base but a
        plain one, no keyword (a metaclass), no decorator but `dataclass`, no method that runs when one
        is made (RUNS_ON_MAKING). Making one gives a value and writes nothing, as `dict(...)` does."""
        cls = self._classes.get(node.id) if isinstance(node, ast.Name) else None
        return (cls is not None and self._counts.get(cls.name) == 1 and not cls.keywords
                and all(self._dotted(base) in PLAIN_BASES for base in cls.bases)
                and all(self._dotted(item.func if isinstance(item, ast.Call) else item) == "dataclasses.dataclass"
                        for item in cls.decorator_list)
                and not any(isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name in RUNS_ON_MAKING
                            for item in cls.body))

    def _defined_call(self, call: ast.Call) -> bool:
        """Whether `call` makes the value of a plain class or of one whose methods only read, or calls a function the
        code defines that a parameter stands for: what it does is in code that was read, so what it is handed is not a
        target."""
        return (self._plain_class(call.func) or isinstance(call.func, ast.Name) and call.func.id in self._reading_classes
                or bool(self._handed_functions(call.func)))

    @functools.cached_property
    def _reading_classes(self) -> frozenset[str]:
        """The classes the code defines, once and with no parent, whose making and methods write nothing: every call in
        a method is one that only reads, a method keeps what it is handed nowhere but in its own value
        (_keeps_to_itself), the body holds nothing but methods and written-out values, and no function or lambda of
        the code that writes is handed on, which a method could be given to call. A method may call one of the same
        name as another class's, so they are judged again until no name of a class that does more is added."""
        self._judging_classes = True
        while True:
            reading = self._classes_that_read()
            writing = frozenset(name for cls in walked_of(self._tree, ast.ClassDef) if cls.name not in reading
                                for name in _member_names(cls))
            if writing <= self._writing_members:
                self._judging_classes = False
                return reading
            self._writing_members |= writing

    def _pure_method(self, method: str) -> bool:
        """Whether a method writes no file by its name: one of PURE_METHODS or GROWS, or `is_…`, unless a class of the
        code that does more than read gives a member that name, and then the name says nothing of what runs."""
        if not (method in PURE_METHODS or method in GROWS or method.startswith("is_")):
            return False
        if self._classes and not self._judging_classes:
            self._reading_classes   # noqa: B018 -- settles _writing_members
        return method not in self._writing_members

    def _classes_that_read(self) -> frozenset[str]:
        """_reading_classes, by what _writing_members holds so far."""
        if not self._classes or self._hands_on_a_writer():
            return frozenset()
        return frozenset(name for name, cls in self._classes.items()
                         if self._counts.get(name) == 1 and not cls.keywords
                         and all(self._dotted(base) == "object" for base in cls.bases)
                         and all(self._dotted(item.func if isinstance(item, ast.Call) else item) == "dataclasses.dataclass"
                                 for item in cls.decorator_list)
                         and all(map(self._reads_only_member, cls.body)) and self._keeps_to_itself(cls))

    def _reads_only_member(self, member: ast.stmt) -> bool:
        """Whether a statement of a class's body writes nothing when the class is made or used."""
        if isinstance(member, ast.Pass) or isinstance(member, ast.Expr) and isinstance(member.value, ast.Constant):
            return True
        if isinstance(member, (ast.Assign, ast.AnnAssign)):
            return member.value is None or all(isinstance(part, BUILT_OF) for part in ast.walk(member.value))
        return (isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                and all(self._dotted(each) in _PLAIN_METHOD_DECORATORS for each in member.decorator_list)
                and self._calls_only_read(member))

    def _keeps_to_itself(self, cls: ast.ClassDef) -> bool:
        """Whether the methods of `cls` put what they are handed only where a reader of its value finds it: in an
        attribute of `self`, a name of the method, or a list or the like that the method or `self` was given new
        (`self.rows = []`). A list of the module, of the class or of the caller, a `global` and an attribute of
        anything else carry it out, to be written by code that never names the value."""
        methods = [item for item in cls.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))]
        own = {id(method): _self_name(method) for method in methods}
        attributes: dict[str, bool] = {}        # an attribute of `self` -> whether all it is given is new
        for method in methods:
            for target, value in _given_in(method):
                if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) \
                        and target.value.id == own[id(method)]:
                    attributes[target.attr] = attributes.get(target.attr, True) and _is_new(value)
        return all(self._method_keeps_to_itself(method, own[id(method)], attributes) for method in methods)

    def _method_keeps_to_itself(self, method: ast.FunctionDef | ast.AsyncFunctionDef, own: str | None,
                                attributes: dict[str, bool]) -> bool:
        """_keeps_to_itself of one method, whose value is named `own` in it (None where it has none)."""
        names: dict[str, bool] = {}             # a name of the method -> whether all it is given is new
        for target, value in _given_in(method):
            if isinstance(target, ast.Name):
                names[target.id] = names.get(target.id, True) and _is_new(value)
        names.update({arg.arg: False for arg in ast.walk(method) if isinstance(arg, ast.arg)})

        def is_new(holder: ast.AST) -> bool:
            if isinstance(holder, ast.Name):
                return names.get(holder.id, False)
            return isinstance(holder, ast.Attribute) and isinstance(holder.value, ast.Name) \
                and holder.value.id == own and attributes.get(holder.attr, False)

        for node in ast.walk(method):
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                return False
            if isinstance(node, ast.AugAssign) and not is_new(node.target):
                return False
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in GROWS \
                    and not is_new(node.func.value):
                return False
            if not isinstance(getattr(node, "ctx", None), ast.Store):
                continue
            if isinstance(node, ast.Subscript) and not is_new(node.value) \
                    or isinstance(node, ast.Name) and node.id == own \
                    or isinstance(node, ast.Attribute) and not (isinstance(node.value, ast.Name) and node.value.id == own):
                return False
        return True

    def _calls_only_read(self, function: ast.AST) -> bool:
        """Whether every call written in `function` only reads (_only_reads), with no copy or move to somewhere: what
        a path's `copy` writes is named by its argument, whatever its receiver reads as."""
        return all(self._only_reads(node) and not (isinstance(node.func, ast.Attribute)
                                                   and node.func.attr in PATH_TRANSFERS and (node.args or node.keywords))
                   for node in ast.walk(function) if isinstance(node, ast.Call))

    def _hands_on_a_writer(self) -> bool:
        """Whether a function or a lambda of the code that does more than read is named other than to be called."""
        if any(isinstance(node, ast.Lambda) and not self._calls_only_read(node) for node in self._nodes):
            return True
        called = {id(node.func) for node in self._calls}
        return any(id(read) not in called and (function := self._function(read)) is not None
                   and not self._calls_only_read(function)
                   for reads in self._reads.values() for read in reads)

    def _runs_reading_lambda(self, call: ast.Call) -> bool:
        """Whether `call` runs a lambda whose body only reads, on values that are no function: the lambda
        itself (`(lambda d: d.get("a"))(x)`), the one name it is given, or APPLIERS handed either."""
        function, handed = call.func, [*call.args, *(k.value for k in call.keywords)]
        if self._dotted(function) in APPLIERS and handed:
            function, *handed = handed
        if (function := self._lambda(function)) is None:
            return False
        if any(self._lambda(each) is not None or self._function(each) is not None for each in handed):
            return False        # what the body does with a function it is handed is not in the body
        return not any(isinstance(node, ast.NamedExpr)      # a name it binds carries a value out unseen
                       or isinstance(node, ast.Call) and not self._only_reads(node)
                       for node in ast.walk(function.body))

    def _runs_reading_function(self, call: ast.Call) -> bool:
        """Whether `call` is APPLIERS handed a function of the code and data to run it on (_is_data), where the
        function, the only one of its name, is a `return`, after assignments to names of its own at the most, of calls
        that only read, keep nothing and are handed no function. A name it gives goes no further than where it is read
        (_goes_no_further). What it is run on is only read, and what is made of the result is traced to it as before. Run
        on anything but what an archive lists, its body also names nothing of the code that it could call
        (_names_what_it_could_call)."""
        if self._dotted(call.func) not in APPLIERS or len(call.args) != 2 or call.keywords:
            return False
        function, values = self._function(call.args[0]), call.args[1]
        if function is None or function.decorator_list or self._counts.get(function.name) != 1 \
                or not self._is_data(values, frozenset()):
            return False
        lists_members = isinstance(values, ast.Call) and isinstance(values.func, ast.Attribute) \
            and values.func.attr in MEMBER_LISTINGS
        if not lists_members and self._names_what_it_could_call(function):
            return False
        body = function.body
        if ast.get_docstring(function) is not None:
            body = body[1:]
        if not body or not isinstance(body[-1], ast.Return) or not all(
                isinstance(line, ast.Assign) and all(isinstance(to, ast.Name) for to in line.targets)
                for line in body[:-1]):
            return False
        nodes = [node for line in body for node in ast.walk(line)]
        own = {to.id for line in body[:-1] for to in line.targets}
        return not any(
            isinstance(node, (ast.NamedExpr, ast.Lambda)) or self._function(node) is not None
            or isinstance(node, ast.Call) and (
                not self._only_reads(node) or isinstance(node.func, ast.Attribute) and node.func.attr in GROWS)
            or isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in own
            and not self._goes_no_further(node)
            for node in nodes)

    def _goes_no_further(self, read: ast.Name) -> bool:
        """Whether what `read` names is used where it stands: a method is called on it, a builtin makes a text or a
        number of it, it is returned, compared, cut by a subscript or written into an f-string. Handed to anything else,
        it may be a method that is called later."""
        above = self._parents[id(read)]
        if isinstance(above, ast.Attribute):
            call = self._parents[id(above)]
            return isinstance(call, ast.Call) and call.func is above
        if isinstance(above, ast.Call):
            return read in above.args and self._makes_a_value(above.func)
        if isinstance(above, ast.Subscript):
            return above.value is read
        return isinstance(above, (ast.Return, ast.Compare, ast.FormattedValue))

    def _names_what_it_could_call(self, function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        """Whether `function` may hand a call a value made elsewhere that the call runs (`sorted(paths, key=k)`, where
        `k` came from `operator.methodcaller`): its body reads a name the code binds other than a parameter, a name of
        its own or an imported module (also as the object of an attribute, `ks.get("a")`), or a parameter has a
        default. Arguments it spreads (`open(*a)`) are such values too."""
        if function.args.defaults or any(function.args.kw_defaults):
            return True
        nodes = [node for statement in function.body for node in ast.walk(statement)]
        own = {each.arg for each in (*function.args.posonlyargs, *function.args.args)}
        own |= {node.id for node in nodes if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
        return any(isinstance(node, ast.Starred) or isinstance(node, ast.keyword) and node.arg is None
                   or isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                   and node.id not in own and node.id not in self._modules and self._counts.get(node.id)
                   for node in nodes)

    def _is_data(self, node: ast.AST, met: frozenset[str]) -> bool:
        """Whether `node` shows that it holds nothing that may be called, which a function run on it could call
        (`sorted(names, key=k)`): a text or a number written out, a list of such, a name one plain assignment alone
        gives one and nothing else reads, what an archive lists, or what a listing call gives, where the call is a
        builtin's or an imported module's and the code defines no class whose method it could be."""
        if isinstance(node, (ast.Constant, ast.JoinedStr)):
            return True
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return all(self._is_data(each, met) for each in node.elts)
        if isinstance(node, ast.Name):
            return node.id in self._given_once and node.id not in met \
                and not self._reaches_names and not self._takes_all_names \
                and (self._used_once(node.id) or self._only_grown_with_data(node, met | {node.id})) \
                and self._is_data(self._given_once[node.id], met | {node.id})
        if not isinstance(node, ast.Call):
            return False
        if isinstance(node.func, ast.Attribute) and node.func.attr in MEMBER_LISTINGS:
            return True
        root = node.func
        while isinstance(root, ast.Attribute):
            root = root.value
        name = self._dotted(node.func)
        if name is not None and isinstance(root, ast.Name) and self._counts.get(root.id) \
                and not (self._counts[root.id] == 1 and root.id in self._modules):
            return False        # a name the code itself gives (`def range(x)`) says nothing of what it returns
        if name in SAME_ENTRIES | PATH_MAKERS:
            return bool(node.args) and all(self._is_data(each, met) for each in node.args)
        return not self._classes and (name in DATA_LISTING_CALLS
                                      or isinstance(node.func, ast.Attribute) and name is None
                                      and node.func.attr in DATA_LISTING_METHODS)

    def _only_grown_with_data(self, handed: ast.Name, met: frozenset[str]) -> bool:
        """Whether the list or set the name `handed` is given is otherwise only read to have data put into it
        (`found.append(path)`, a statement of its own), so it holds nothing that may be called where it is handed."""
        if not isinstance(self._given_once[handed.id], (ast.List, ast.Set)):
            return False
        for read in self._reads.get(handed.id, ()):
            if read is handed:
                continue
            method = self._parents[id(read)]
            call = self._parents[id(method)] if isinstance(method, ast.Attribute) else None
            if not (isinstance(call, ast.Call) and call.func is method and method.attr in ("append", "add", "extend")
                    and isinstance(self._parents[id(call)], ast.Expr) and not call.keywords
                    and all(self._is_data(each, met) for each in call.args)):
                return False
        return True

    def _lambda(self, node: ast.AST) -> ast.Lambda | None:
        """The lambda `node` is, or the one a name stands for that is bound once and given only that."""
        if isinstance(node, ast.Name) and self._counts.get(node.id) == 1:
            given = self._values.get(node.id, [])
            node = given[0] if len(given) == 1 else node
        return node if isinstance(node, ast.Lambda) else None

    def _only_reads(self, call: ast.Call) -> bool:
        """Whether `call` is known to write no file and run nothing it is handed: a pure function, a pure
        method (`replace` only as a string's or a date's) or an `open` that reads."""
        name = self._dotted(call.func)
        if name is None:
            if not isinstance(call.func, ast.Attribute):
                return False
            method = call.func.attr
            if method == "open":
                return not table_calls.mode_writes(call, self._member_mode_place(call.func.value))
            if method == "replace" and not self._replaces_by_arguments(call):
                return False
            if method == "write" and self._may_be_tree(call.func.value):
                return False
            if (call.args or call.keywords) and self._transfers_path(call.func):
                return False
            return self._pure_method(method)
        if name in _opens():
            return not table_calls.opens_to_write(name, call)
        return name not in self._functions and _pure(name)
